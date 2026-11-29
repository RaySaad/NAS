from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError
from .operations import TOKEN, MANAGER, allowed

EXAMS = [('iqama', 'Iqama'), ('driving', 'Driving Licence'), ('baladiya', 'Municipality / Baladiya'),
         ('fitness', 'Medical Fitness')]


class ClinicSettings(models.Model):
    _name = 'manpower.clinic.settings'
    _description = 'Clinic Letter Settings'
    _rec_name = 'company_id'

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    stamp = fields.Image(string='Approved Company Stamp', required=True, max_width=1200, max_height=1200)
    _unique_company = models.Constraint('UNIQUE(company_id)', 'One clinic letter configuration per company.')

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(self.env._('Only an HR Manager can configure the clinic letter stamp.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.user.has_group(MANAGER):
            raise AccessError(self.env._('Only an HR Manager can configure the clinic letter stamp.'))
        return super().write(vals)


class Referral(models.Model):
    _name = 'manpower.medical.referral'
    _description = 'Medical Referral Letter'
    _order = 'id desc'

    name = fields.Char(default='New', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company, required=True)
    clinic_name = fields.Char(required=True)
    examination_type = fields.Selection(EXAMS, default='iqama', required=True)
    referral_date = fields.Date(default=fields.Date.context_today, required=True)
    activity_ids = fields.Many2many('manpower.onboarding.activity', string='Workers for Examination')
    line_ids = fields.One2many('manpower.medical.referral.line', 'referral_id', readonly=True)
    state = fields.Selection([('draft', 'Draft'), ('issued', 'Issued')], default='draft', readonly=True, required=True)
    issued_by = fields.Many2one('res.users', readonly=True)
    issued_at = fields.Datetime(readonly=True)
    stamp = fields.Image(readonly=True, copy=False)
    company_name = fields.Char(readonly=True)

    def _check_medical(self):
        if not allowed(self.env, 'medical'):
            raise AccessError(self.env._('Medical activity permission is required.'))
        self.check_access('read')
        if any(r.company_id not in self.env.companies for r in self):
            raise AccessError(self.env._('Select an active allowed company.'))

    @api.model_create_multi
    def create(self, vals_list):
        if not allowed(self.env, 'medical'):
            raise AccessError(self.env._('Medical activity permission is required.'))
        clean = []
        for vals in vals_list:
            if set(vals) - {'company_id', 'clinic_name', 'examination_type', 'referral_date', 'activity_ids'}:
                raise AccessError(self.env._('Use Issue Letter to prepare the referral.'))
            clean.append({**vals, 'state': 'draft', 'line_ids': [], 'stamp': False,
                          'issued_by': False, 'issued_at': False, 'company_name': False, 'name': 'New'})
        return super().create(clean)

    def write(self, vals):
        self._check_medical()
        if self:
            self.env.cr.execute('SELECT id FROM manpower_medical_referral WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.invalidate_recordset()
        if self.env.context.get('_operations_token') is not TOKEN:
            if any(r.state != 'draft' for r in self) or set(vals) - {
                    'company_id', 'clinic_name', 'examination_type', 'referral_date', 'activity_ids'}:
                raise UserError(self.env._('Issued clinic letters cannot be changed. Create a new referral for a recheck.'))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._('Clinic letters are retained for history.'))

    def action_issue(self):
        self.ensure_one()
        self._check_medical()
        self.check_access('write')
        self.env.cr.execute('SELECT id FROM manpower_medical_referral WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.state == 'issued':
            return self.action_print()
        if not self.activity_ids or any(a.kind != 'medical' or a.company_id != self.company_id for a in self.activity_ids):
            raise UserError(self.env._('Select medical activities from the referral company.'))
        self.activity_ids._check_operator()
        settings = self.env['manpower.clinic.settings'].search([('company_id', '=', self.company_id.id)], limit=1)
        if not settings.stamp:
            raise UserError(self.env._('Ask an HR Manager to upload the approved company stamp in Clinic Letter Settings.'))
        lines = []
        for activity in self.activity_ids:
            employee = activity.sudo().employee_id
            lines.append(Command.create({
                'worker_name': employee.name, 'worker_reference': 'EMP-%s' % employee.id,
                'border_number': employee.manpower_border_number, 'iqama_number': employee.identification_id,
                'gender': dict(employee._fields['sex'].selection).get(employee.sex, '') if 'sex' in employee._fields and isinstance(employee._fields['sex'].selection, list) else '',
            }))
        self.with_context(_operations_token=TOKEN).write({
            'name': 'MED-%06d' % self.id, 'state': 'issued', 'issued_by': self.env.uid,
            'issued_at': fields.Datetime.now(), 'company_name': self.company_id.name,
            'stamp': settings.stamp, 'line_ids': lines,
        })
        return self.action_print()

    def action_print(self):
        self._check_medical()
        if any(r.state != 'issued' for r in self):
            raise UserError(self.env._('Issue the clinic letter before printing.'))
        return self.env.ref('manpower_onboarding_operations.report_medical_referral').report_action(self)


class ReferralLine(models.Model):
    _name = 'manpower.medical.referral.line'
    _description = 'Clinic Letter Worker Snapshot'
    _order = 'id'

    referral_id = fields.Many2one('manpower.medical.referral', required=True, ondelete='restrict')
    company_id = fields.Many2one(related='referral_id.company_id', store=True)
    worker_name = fields.Char(required=True)
    worker_reference = fields.Char()
    border_number = fields.Char()
    iqama_number = fields.Char()
    gender = fields.Char()

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_operations_token') is not TOKEN:
            raise AccessError(self.env._('Use Issue Letter to create the worker snapshots.'))
        return super().create(vals_list)

    def write(self, vals):
        raise UserError(self.env._('Recorded history cannot be changed.'))

    def unlink(self):
        raise UserError(self.env._('Recorded history cannot be deleted.'))


class Report(models.AbstractModel):
    _name = 'report.manpower_onboarding_operations.medical_letter'
    _description = 'Medical Referral Report'

    def _get_report_values(self, docids, data=None):
        docs = self.env['manpower.medical.referral'].browse(docids)
        docs._check_medical()
        if any(d.state != 'issued' for d in docs):
            raise UserError(self.env._('Issue the clinic letter before printing.'))
        return {'doc_ids': docs.ids, 'doc_model': docs._name, 'docs': docs}
