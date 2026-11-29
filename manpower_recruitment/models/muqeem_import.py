import base64
import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .muqeem_parser import parse_workbook, arabic_key, identity

_INTERNAL = object()


class MuqeemImport(models.Model):
    _name = 'manpower.muqeem.import'
    _description = 'Muqeem Import'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Import Reference', readonly=True, copy=False, default='New')
    file_data = fields.Binary(string='Muqeem Excel File', required=True, attachment=True, copy=False)
    file_name = fields.Char(string='File Name', required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, readonly=True)
    imported_by_id = fields.Many2one('res.users', string='Imported By', default=lambda self: self.env.user, readonly=True)
    import_date = fields.Datetime(string='Import Date', default=fields.Datetime.now, readonly=True)
    confirmed_by_id = fields.Many2one('res.users', string='Confirmed By', readonly=True)
    confirmed_at = fields.Datetime(string='Confirmed At', readonly=True)
    state = fields.Selection([('draft', 'Draft'), ('preview', 'Preview'), ('review', 'Needs Review'),
                              ('processed', 'Processed')], default='draft', readonly=True, tracking=True)
    line_ids = fields.One2many('manpower.muqeem.import.line', 'import_id', string='Import Lines', copy=False)
    total_rows = fields.Integer(string='Total Rows', compute='_compute_counts')
    matched_count = fields.Integer(string='Matched', compute='_compute_counts')
    updated_count = fields.Integer(string='Updated', compute='_compute_counts')
    arrived_count = fields.Integer(string='Already Arrived', compute='_compute_counts')
    unmatched_count = fields.Integer(string='Unmatched', compute='_compute_counts')
    conflict_count = fields.Integer(string='Conflicts', compute='_compute_counts')
    error_count = fields.Integer(string='Errors', compute='_compute_counts')

    @api.depends('line_ids.result')
    def _compute_counts(self):
        for batch in self:
            batch.total_rows = len(batch.line_ids)
            for field, result in [('matched_count', 'matched'), ('updated_count', 'updated'),
                                  ('arrived_count', 'arrived'), ('unmatched_count', 'unmatched'),
                                  ('conflict_count', 'conflict'), ('error_count', 'error')]:
                batch[field] = len(batch.line_ids.filtered(lambda line: line.result == result))

    def _check_hr(self):
        if not (self.env.user.has_group('hr.group_hr_user') and self.env.user.has_group(
                'manpower_recruitment.manpower_recruitment_group_user')):
            raise AccessError(self.env._('Muqeem imports require HR Officer and Recruitment User access.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_hr()
        for vals in vals_list:
            if set(vals) - {'file_data', 'file_name'}:
                raise UserError(self.env._('Import audit fields are managed automatically.'))
            vals.update(name=self.env['ir.sequence'].next_by_code('manpower.muqeem.import') or 'New',
                        company_id=self.env.company.id, imported_by_id=self.env.uid,
                        import_date=fields.Datetime.now(), state='draft')
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('_muqeem_internal') is not _INTERNAL:
            self._check_hr()
            if set(vals) - {'file_data', 'file_name'} or any(b.state != 'draft' for b in self):
                raise UserError(self.env._('Analyzed imports are immutable. Create a new batch for a corrected file.'))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._('Muqeem imports are retained for audit and cannot be deleted.'))

    def _lock(self):
        self.ensure_one()
        self._check_hr()
        self.check_access('write')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM manpower_muqeem_import WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.company_id != self.env.company:
            raise UserError(self.env._('Switch to the import company before processing this batch.'))

    def action_analyze(self):
        self._lock()
        if self.state != 'draft':
            raise UserError(self.env._('This file has already been analyzed.'))
        if not (self.file_name or '').lower().endswith('.xlsx'):
            raise UserError(self.env._('Upload the original Muqeem .xlsx report.'))
        try:
            rows = parse_workbook(base64.b64decode(self.file_data))
        except Exception as exc:
            raise UserError(self.env._('Cannot read the report. Check the 16 Muqeem headers, Excel format and file size (10 MB maximum).')) from exc
        Line = self.env['manpower.muqeem.import.line'].with_context(_muqeem_internal=_INTERNAL)
        for row in rows:
            line = Line.create({'import_id': self.id, 'row_number': row['row_number'],
                                'payload': json.dumps(row, ensure_ascii=False),
                                **{k: row[k] or False for k in Line._source_fields()}})
            line._classify()
        self.with_context(_muqeem_internal=_INTERNAL).write({'state': 'preview'})
        self.message_post(body=self.env._('Muqeem report analyzed. Review all rows before confirming the import.'))
        return True

    def action_refresh(self):
        self._lock()
        if self.state not in ('preview', 'review'):
            raise UserError(self.env._('Only open previews can be refreshed.'))
        for line in self.line_ids.filtered(lambda line: not line.applied):
            line._classify()
        self.with_context(_muqeem_internal=_INTERNAL).write({'state': 'preview'})
        return True

    def action_confirm(self):
        self._lock()
        if self.state not in ('preview', 'review'):
            raise UserError(self.env._('Analyze and review the report before confirming.'))
        # Lock workers in stable order. Manual arrival uses the same row lock.
        workers = self.line_ids.worker_id.sorted('id')
        workers._lock_arrival()
        for line in self.line_ids.filtered(lambda line: not line.applied):
            old = (line.worker_id.id, line.result, line.warning, line.worker_snapshot)
            line._classify()
            if old != (line.worker_id.id, line.result, line.warning, line.worker_snapshot):
                self.with_context(_muqeem_internal=_INTERNAL).write({'state': 'preview'})
                self.message_post(body=self.env._('Worker data changed since preview. Review the refreshed results and confirm again.'))
                return True
        for line in self.line_ids.filtered(lambda line: not line.applied and line.result in ('matched', 'arrived')):
            row = json.loads(line.payload)
            worker = line.worker_id
            vals = {'border_number': row['border_number'], 'arrival_date': row['arrival_date']}
            for key in ('employer_number', 'gender', 'first_entry_date', 'entry_port',
                        'visa_expiry_date', 'exit_before_date', 'exit_before_hijri',
                        'visa_type', 'birth_date', 'muqeem_status'):
                if row.get(key):
                    vals['muqeem_' + key] = row[key]
            if row.get('job_title'):
                vals['job_title'] = row['job_title']
            was_arrived = worker.status == 'arrived'
            worker.write(vals)
            worker.action_confirm_arrival()
            worker._sync_muqeem_employee()
            line.with_context(_muqeem_internal=_INTERNAL).write({
                'result': 'arrived' if was_arrived else 'updated', 'applied': True,
                'employee_id': worker.employee_id.id,
            })
            worker.message_post(body=self.env._(
                'Muqeem information updated. Import: %(batch)s; Border: %(border)s; Arrival: %(arrival)s; Employee: %(employee)s. Existing employees are retained.',
                batch=self.name, border=worker.border_number, arrival=worker.arrival_date,
                employee=worker.employee_id.display_name or self.env._('Awaiting contract confirmation')))
        pending = self.line_ids.filtered(lambda line: not line.applied)
        self.with_context(_muqeem_internal=_INTERNAL).write({
            'state': 'review' if pending else 'processed',
            'confirmed_by_id': self.env.uid, 'confirmed_at': fields.Datetime.now(),
        })
        self.message_post(body=self.env._('Muqeem confirmation completed. Unresolved rows remain available for review.'))
        return True


class MuqeemImportLine(models.Model):
    _name = 'manpower.muqeem.import.line'
    _description = 'Muqeem Import Line'
    _order = 'import_id desc, row_number, id'
    _rec_name = 'passport_number'

    import_id = fields.Many2one('manpower.muqeem.import', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='import_id.company_id', store=True)
    row_number = fields.Integer(string='Excel Row', readonly=True)
    payload = fields.Text(readonly=True)
    worker_snapshot = fields.Text(readonly=True)
    passport_number = fields.Char(string='Passport Number', readonly=True)
    name = fields.Char(string='Muqeem Name', readonly=True)
    nationality = fields.Char(string='Muqeem Nationality', readonly=True)
    border_number = fields.Char(string='Border Number', readonly=True)
    arrival_date = fields.Date(string='Arrival Date', readonly=True)
    worker_id = fields.Many2one('manpower.incoming.worker', string='Incoming Worker', readonly=True, ondelete='restrict', index=True)
    worker_name = fields.Char(related='worker_id.name', string='MOFA Name')
    employee_id = fields.Many2one('hr.employee', string='Employee', readonly=True, ondelete='restrict')
    warning = fields.Text(string='Review Notes', readonly=True)
    warning_display = fields.Text(string='Review Notes', compute='_compute_warning_display')
    applied = fields.Boolean(string='Applied', readonly=True)
    result = fields.Selection([('matched', 'Matched'), ('updated', 'Updated'), ('arrived', 'Already Arrived'),
                               ('unmatched', 'Unmatched'), ('conflict', 'Conflict'), ('error', 'Error')], readonly=True)
    source_details = fields.Text(string='Original Muqeem Row', compute='_compute_source_details')

    @api.depends('warning')
    @api.depends_context('lang')
    def _compute_warning_display(self):
        """Translate known audit messages without rewriting the stored history."""
        from .muqeem_messages import WARNING_SOURCES
        # Existing previews may have been analyzed in English or Arabic.
        languages = self.env['res.lang'].search([('code', '=like', 'ar%')]).mapped('code')
        sources = {source: source for source in WARNING_SOURCES}
        for lang in languages:
            for source in WARNING_SOURCES:
                sources[self.with_context(lang=lang).env._(source)] = source
        for line in self:
            source = sources.get(line.warning)
            line.warning_display = line.env._(source) if source else line.warning

    @api.depends('payload')
    def _compute_source_details(self):
        from .muqeem_parser import HEADERS
        for line in self:
            raw = json.loads(line.payload or '{}').get('raw', {})
            # Isolate values so passports and dates retain their order in RTL.
            line.source_details = '\n'.join('%s: \u2068%s\u2069' % (label, raw.get(key, '')) for label, key in HEADERS.items())

    @api.model
    def _source_fields(self):
        return ('passport_number', 'name', 'nationality', 'border_number', 'arrival_date')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_muqeem_internal') is not _INTERNAL:
            raise AccessError(self.env._('Import lines are managed by the importer.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('_muqeem_internal') is not _INTERNAL:
            raise AccessError(self.env._('Import lines are managed by the importer.'))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._('Import lines are retained for audit.'))

    def _classify(self):
        self.ensure_one()
        row = json.loads(self.payload)
        Worker = self.env['manpower.incoming.worker'].with_context(active_test=False)
        worker = Worker.search([('passport_number', '=', row['passport_number'])], limit=2)
        result, warning = 'unmatched', self.env._('No Incoming Worker matches this passport.')
        if row['issues']:
            result, warning = 'error', self.env._('Invalid row: check required values, ISO dates, formulas and duplicate passports or border numbers in the file.')
        elif len(worker) != 1:
            if worker:
                result, warning = 'conflict', self.env._('More than one worker matches this passport.')
        else:
            country = worker.nationality_id
            languages = self.env['res.lang'].search([('code', 'in', ['en_US', 'ar_001', self.env.lang])]).mapped('code')
            names = {arabic_key(country.with_context(lang=lang).name) for lang in languages}
            # Muqeem uses a spelling different from the standard country translation.
            aliases = {'بنجلاديش': 'BD', 'بنغلاديش': 'BD', 'الهند': 'IN', 'باكستان': 'PK',
                       'الفلبين': 'PH', 'نيبال': 'NP', 'سريلانكا': 'LK', 'اثيوبيا': 'ET'}
            nationality_ok = arabic_key(row['nationality']) in names or aliases.get(arabic_key(row['nationality'])) == country.code
            gender = {'ذكر': 'male', 'انثي': 'female', 'male': 'male', 'female': 'female'}.get(arabic_key(row['gender']))
            collision = Worker.search_count([('id', '!=', worker.id), ('border_number', '=', row['border_number'])])
            if not worker.active or worker.status not in ('pending_arrival', 'arrived'):
                result, warning = 'conflict', self.env._('Worker is archived or is not Pending Arrival / Arrived.')
            elif not nationality_ok:
                result, warning = 'conflict', self.env._('Nationality differs or is not recognized. Correct the source or worker, then refresh.')
            elif row['gender'] and (not gender or ((worker.allocation_id.gender or worker.main_visa_id.gender) and gender != (worker.allocation_id.gender or worker.main_visa_id.gender))):
                result, warning = 'conflict', self.env._('Gender differs from the Main Visa or is not recognized.')
            elif collision or (worker.border_number and worker.border_number != row['border_number']):
                result, warning = 'conflict', self.env._('Border number conflicts with an existing worker record.')
            elif worker.employee_id and worker.employee_id.company_id != self.import_id.company_id:
                result, warning = 'conflict', self.env._('The linked employee belongs to a different company.')
            elif worker.employee_id and worker.employee_id.passport_id and identity(worker.employee_id.passport_id) != row['passport_number']:
                result, warning = 'conflict', self.env._('The linked employee has a different passport.')
            elif worker.employee_id and worker.employee_id.country_id and worker.employee_id.country_id != country:
                result, warning = 'conflict', self.env._('The linked employee has a different nationality.')
            elif not worker.employee_id and self.env['hr.employee'].with_context(active_test=False).search_count([('passport_id', '=', worker.passport_number)]):
                result, warning = 'conflict', self.env._('An employee already has this passport. Resolve the employee link before confirming arrival.')
            else:
                result, warning = ('arrived' if worker.status == 'arrived' else 'matched'), False
                if identity(row['name']) != identity(worker.name):
                    warning = self.env._('Name difference: review MOFA Name and Muqeem Name. The worker name will be preserved.')
        linked = worker if len(worker) == 1 else Worker.browse()
        snapshot = json.dumps([linked.id, str(linked.write_date), linked.employee_id.id,
                               str(linked.employee_id.write_date)] if linked else [])
        self.with_context(_muqeem_internal=_INTERNAL).write({
            'worker_id': linked.id or False, 'employee_id': linked.employee_id.id or False,
            'result': result, 'warning': warning, 'worker_snapshot': snapshot,
        })
