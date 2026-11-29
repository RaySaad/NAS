import base64
import io
import re

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from .mofa_import import ModernPdfReader
from .main_visa_pdf_parser import parse_main_visa_pdf
from .mofa_allocation import ALIASES
from .muqeem_parser import arabic_key
from .visa_dates import hijri_to_gregorian

_INTERNAL = object()


class MainVisaPdfImport(models.Model):
    _name = 'manpower.main.visa.pdf.import'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Main Visa PDF Import'
    _rec_name = 'file_name'
    _order = 'id desc'

    file_data = fields.Binary(string='Main Visa PDF', required=True, attachment=True)
    file_name = fields.Char(string='File Name', required=True, tracking=True)
    state = fields.Selection([('draft', 'Draft'), ('review', 'Review'), ('done', 'Created')], default='draft', required=True, readonly=True, tracking=True)
    visa_number = fields.Char(string='Main Visa Number', tracking=True)
    establishment_number = fields.Char(string='Establishment Number (700)', tracking=True)
    issue_date_hijri = fields.Char(string='Visa Issue Date (Hijri)', tracking=True)
    issue_date = fields.Date(string='Visa Issue Date (Gregorian)', compute='_compute_issue_date')
    line_ids = fields.One2many('manpower.main.visa.pdf.line', 'import_id', string='Visa Allocations')
    reviewed = fields.Boolean(string='Extracted Details Reviewed', tracking=True)
    full_allocation = fields.Boolean(string='All Missions Included', tracking=True)
    main_visa_id = fields.Many2one('manpower.main.visa', string='Created Main Visa', readonly=True, copy=False, tracking=True)
    existing_visa_id = fields.Many2one('manpower.main.visa', string='Existing Main Visa', compute='_compute_existing')
    created_at = fields.Datetime(string='Creation Time', readonly=True, copy=False, tracking=True)
    created_by_id = fields.Many2one('res.users', string='Created By', readonly=True, copy=False, tracking=True)

    @api.depends('issue_date_hijri')
    def _compute_issue_date(self):
        for batch in self:
            try:
                batch.issue_date = hijri_to_gregorian(batch.issue_date_hijri) if batch.issue_date_hijri else False
            except (ValueError, OverflowError):
                batch.issue_date = False

    @api.depends('visa_number')
    def _compute_existing(self):
        for batch in self:
            batch.existing_visa_id = self.env['manpower.main.visa'].with_context(active_test=False).search([('visa_number','=',batch.visa_number)],limit=1) if batch.visa_number else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if set(vals) & {'state','main_visa_id','created_at','created_by_id'}:
                raise UserError(self.env._('Use the import actions to create the Main Visa.'))
        return super().create(vals_list)

    def _lock(self):
        self.check_access('write')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM manpower_main_visa_pdf_import WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        self.invalidate_recordset()

    def write(self, vals):
        self._lock()
        chatter_fields = {'message_follower_ids', 'message_partner_ids', 'message_main_attachment_id', 'activity_ids'}
        if any(b.state == 'done' for b in self) and set(vals) - chatter_fields:
            raise UserError(self.env._('Completed imports cannot be changed.'))
        if self.env.context.get('_main_pdf') is not _INTERNAL:
            if set(vals) & {'state','main_visa_id','created_at','created_by_id'}:
                raise UserError(self.env._('Use the import actions to create the Main Visa.'))
            if set(vals) & {'file_data','file_name'} and any(b.state != 'draft' for b in self):
                raise UserError(self.env._('Create a new import to use a different source PDF.'))
            if set(vals) & {'visa_number','establishment_number','issue_date_hijri','line_ids','full_allocation'}:
                if 'reviewed' not in vals:
                    vals = dict(vals, reviewed=False)
        explicitly_reviewed = bool(vals.get('reviewed'))
        result = super().write(vals)
        # Nested line commands invalidate review while saving. A deliberate
        # checkbox confirmation in this same save approves the resulting values.
        if explicitly_reviewed:
            super().write({'reviewed': True})
        return result

    @api.onchange('visa_number', 'establishment_number', 'issue_date_hijri', 'line_ids', 'full_allocation')
    def _onchange_review_details(self):
        self.reviewed = False

    def unlink(self):
        if any(b.state == 'done' for b in self):
            raise UserError(self.env._('Completed imports cannot be changed.'))
        return super().unlink()

    def action_analyze(self):
        self.ensure_one()
        self._lock()
        if self.state != 'draft':
            raise UserError(self.env._('Only draft imports can be analyzed.'))
        try:
            content = base64.b64decode(self.file_data, validate=True)
            if len(content)>10*1024*1024 or not content.startswith(b'%PDF-'):
                raise ValueError('invalid PDF')
            data = parse_main_visa_pdf(ModernPdfReader(io.BytesIO(content)))
            hijri_to_gregorian(data['issue_date_hijri'])
        except Exception as exc:
            raise UserError(self.env._('The authorization PDF could not be read safely. Upload the original text PDF printed from MOFA, not a screenshot or scanned PDF.')) from exc
        lines=[]
        for row in data.pop('lines'):
            code=ALIASES.get(arabic_key(row['nationality_text']))
            country=self.env['res.country'].search([('code','=',code)],limit=1) if code else self.env['res.country']
            row['nationality_id']=country.id
            lines.append((0,0,row))
        self.with_context(_main_pdf=_INTERNAL).write(dict(data, line_ids=[(5,0,0)]+lines,state='review',reviewed=False,full_allocation=False))
        return True

    def action_create_main_visa(self):
        self.ensure_one()
        self._lock()
        if self.state == 'done':
            return self.action_open_main_visa()
        if self.state != 'review' or not self.reviewed:
            raise UserError(self.env._('Review the extracted details and mark them reviewed before creating the Main Visa.'))
        if not re.fullmatch(r'\d{10}',self.visa_number or '') or not re.fullmatch(r'7\d{9}',self.establishment_number or '') or not self.issue_date:
            raise ValidationError(self.env._('Enter a valid Main Visa number, establishment number and Hijri issue date.'))
        if self.env['manpower.main.visa'].with_context(active_test=False).search_count([('visa_number','=',self.visa_number)]):
            raise UserError(self.env._('This Main Visa already exists. Open the existing record; this import will not overwrite it.'))
        if not self.line_ids or any(not l.nationality_id or not l.job_title or not l.origin or l.worker_count<=0 for l in self.line_ids):
            raise ValidationError(self.env._('Every allocation needs nationality, profession, issuing mission and a positive quantity.'))
        for line in self.line_ids:
            code=ALIASES.get(arabic_key(line.nationality_text))
            if code and line.nationality_id.code != code:
                raise ValidationError(self.env._('The selected nationality conflicts with the nationality printed in the PDF.'))
        visa=self.env['manpower.main.visa'].create({
            'visa_number':self.visa_number,'establishment_number':self.establishment_number,
            'issue_date_hijri':self.issue_date_hijri,
            'allocation_ids':[(0,0,{'nationality_id':l.nationality_id.id,'job_title':l.job_title,
                                   'origin':l.origin,'worker_count':l.worker_count}) for l in self.line_ids],
        })
        if self.full_allocation:
            visa.action_confirm_allocations()
        self.env['ir.attachment'].create({'name':self.file_name,'datas':self.file_data,
            'res_model':visa._name,'res_id':visa.id,'mimetype':'application/pdf'})
        visa.message_post(body=self.env._('Main Visa created from a reviewed authorization PDF. Check all missions before importing workers.'))
        self.with_context(_main_pdf=_INTERNAL).write({'state':'done','main_visa_id':visa.id,
            'created_at':fields.Datetime.now(),'created_by_id':self.env.uid})
        return self.action_open_main_visa()

    def action_open_main_visa(self):
        self.ensure_one()
        return {'type':'ir.actions.act_window','res_model':'manpower.main.visa','res_id':self.main_visa_id.id,
                'view_mode':'form','target':'current'}


class MainVisaPdfLine(models.Model):
    _name = 'manpower.main.visa.pdf.line'
    _description = 'Main Visa PDF Allocation'

    import_id = fields.Many2one('manpower.main.visa.pdf.import', required=True, ondelete='cascade')
    nationality_text = fields.Char(string='Nationality from PDF', readonly=True)
    nationality_id = fields.Many2one('res.country', string='Nationality')
    job_title = fields.Char(string='Profession')
    origin = fields.Char(string='Issuing Mission / Origin')
    worker_count = fields.Integer(string='Allocated Workers')

    def _check_parent(self):
        parents=self.import_id
        parents._lock()
        if any(b.state=='done' for b in parents):
            raise UserError(self.env._('Completed imports cannot be changed.'))
        parents.write({'reviewed':False})

    @api.model_create_multi
    def create(self, vals_list):
        parents=self.env['manpower.main.visa.pdf.import'].browse([v['import_id'] for v in vals_list])
        parents._lock()
        if any(b.state=='done' for b in parents):
            raise UserError(self.env._('Completed imports cannot be changed.'))
        parents.write({'reviewed':False})
        return super().create(vals_list)

    def write(self, vals):
        if 'import_id' in vals:
            raise UserError(self.env._('Allocation lines cannot be moved between imports.'))
        self._check_parent()
        return super().write(vals)

    def unlink(self):
        self._check_parent()
        return super().unlink()
