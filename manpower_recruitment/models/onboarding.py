from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

HR = 'hr.group_hr_user'
_TOKEN = object()
KINDS = [('medical', 'Medical Checkup'), ('insurance', 'Medical Insurance'),
         ('iqama', 'Issuing Iqama'), ('iqama_print', 'Printing Iqama'),
         ('sim', 'Mobile SIM Card'), ('bank', 'Bank Account'), ('training', 'Training')]


def require_hr(env):
    if not env.user.has_group(HR):
        raise AccessError(env._('HR Officer access is required for onboarding.'))


class Employee(models.Model):
    _inherit = 'hr.employee'

    manpower_recruitment_status = fields.Selection(string='Recruitment Status', selection_add=[('ready', 'Ready for Marketing')], ondelete={'ready': 'set null'})
    onboarding_ids = fields.One2many('manpower.onboarding.activity', 'employee_id', string='Onboarding Activities', groups=HR)
    onboarding_done = fields.Integer(string='Completed Activities', compute='_compute_onboarding', groups=HR)
    onboarding_ready_by = fields.Many2one('res.users', string='Readiness Approved By', readonly=True, copy=False, groups=HR)
    onboarding_ready_at = fields.Datetime(string='Readiness Approval Time', readonly=True, copy=False, groups=HR)
    onboarding_ready_reason = fields.Text(string='Readiness Approval Note', readonly=True, copy=False, groups=HR)

    @api.depends('onboarding_ids.state')
    def _compute_onboarding(self):
        for employee in self:
            employee.onboarding_done = len(employee.onboarding_ids.filtered(lambda a: a.state == 'done'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._guard_onboarding(vals)
        employees = super().create(vals_list)
        employees.filtered(lambda e: e.manpower_recruitment_status == 'new')._ensure_onboarding()
        return employees

    def _guard_onboarding(self, vals):
        if self.env.context.get('_onboarding_token') is _TOKEN:
            return
        if vals.get('manpower_recruitment_status') == 'ready' or set(vals) & {
                'onboarding_ids', 'onboarding_ready_by', 'onboarding_ready_at', 'onboarding_ready_reason'}:
            raise AccessError(self.env._('Use the onboarding approval action to record readiness.'))
        if 'manpower_recruitment_status' in vals and any(e.manpower_recruitment_status == 'ready' for e in self):
            raise UserError(self.env._('An approved readiness status cannot be changed directly.'))

    def write(self, vals):
        self._guard_onboarding(vals)
        result = super().write(vals)
        if vals.get('manpower_recruitment_status') == 'new':
            self._ensure_onboarding()
        return result

    def _lock_onboarding(self):
        require_hr(self.env)
        self.check_access('write')
        if self:
            self.flush_recordset()
            self.env.cr.execute('SELECT id FROM hr_employee WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.invalidate_recordset()

    def _ensure_onboarding(self):
        self._lock_onboarding()
        for employee in self:
            if not employee.manpower_recruitment_status:
                raise UserError(self.env._('Select recruitment employees only.'))
            existing = set(employee.onboarding_ids.mapped('kind'))
            self.env['manpower.onboarding.activity'].with_context(_onboarding_token=_TOKEN).create([
                {'employee_id': employee.id, 'kind': key} for key, label in KINDS if key not in existing])

    def action_start_onboarding(self):
        self._ensure_onboarding()
        return True

    def _onboarding_batch_action(self, operation):
        require_hr(self.env)
        if not self:
            raise UserError(self.env._('Select at least one employee.'))
        self.check_access('read')
        if len(self.company_id) != 1:
            raise UserError(self.env._('Select employees from one company per update.'))
        return {'type': 'ir.actions.act_window', 'name': self.env._('Onboarding Update'),
                'res_model': 'manpower.onboarding.batch', 'view_mode': 'form', 'target': 'current',
                'context': {'default_employee_ids': [(6, 0, self.ids)],
                            'default_company_id': self.company_id.id, 'default_operation': operation}}

    def action_bulk_onboarding(self):
        return self._onboarding_batch_action('complete')

    def action_approve_marketing(self):
        return self._onboarding_batch_action('ready')


class Activity(models.Model):
    _name = 'manpower.onboarding.activity'
    _description = 'Onboarding Activity'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_name = 'kind'
    _order = 'employee_id, id'

    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True, index=True)
    kind = fields.Selection(KINDS, string='Activity', required=True)
    state = fields.Selection([('pending', 'Pending'), ('done', 'Completed')], string='Status', default='pending', required=True, tracking=True)
    responsible_id = fields.Many2one('res.users', string='Responsible Person', tracking=True)
    completion_date = fields.Date(string='Completion Date', readonly=True, tracking=True)
    completed_by = fields.Many2one('res.users', string='Completed By', readonly=True)
    batch_id = fields.Many2one('manpower.onboarding.batch', string='Completion Update', readonly=True, ondelete='restrict')
    notes = fields.Text(string='Completion Notes', readonly=True)
    _unique_employee_activity = models.Constraint('UNIQUE(employee_id, kind)', 'Each employee can have only one of each onboarding activity.')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_onboarding_token') is not _TOKEN:
            raise AccessError(self.env._('Start onboarding from the employee record.'))
        return super().create(vals_list)

    def write(self, vals):
        require_hr(self.env)
        if set(vals) & {'employee_id', 'kind', 'state', 'completion_date', 'completed_by', 'batch_id', 'notes'} and self.env.context.get('_onboarding_token') is not _TOKEN:
            raise AccessError(self.env._('Use an onboarding update to complete activities.'))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._('Onboarding activities are retained for audit.'))

    def action_complete(self):
        self.ensure_one()
        action = self.employee_id.action_bulk_onboarding()
        action['context']['default_kind'] = self.kind
        return action


class Batch(models.Model):
    _name = 'manpower.onboarding.batch'
    _description = 'Onboarding Update'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Reference', default='Onboarding Update', required=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)
    employee_ids = fields.Many2many('hr.employee', string='Selected Employees', required=True)
    operation = fields.Selection([('complete', 'Complete Activity'), ('ready', 'Approve Ready for Marketing')], string='Operation', default='complete', required=True)
    kind = fields.Selection(KINDS, string='Activity')
    completion_date = fields.Date(string='Completion Date', default=fields.Date.context_today)
    notes = fields.Text(string='Notes / Override Reason')
    evidence = fields.Binary(string='Shared Supporting Document', attachment=True)
    evidence_name = fields.Char(string='Document Name')
    state = fields.Selection([('draft', 'Draft'), ('applied', 'Applied')], string='Status', default='draft', readonly=True, tracking=True)
    applied_by = fields.Many2one('res.users', string='Applied By', readonly=True)
    applied_at = fields.Datetime(string='Applied At', readonly=True)
    result = fields.Text(string='Result', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        require_hr(self.env)
        for vals in vals_list:
            if set(vals) & {'state', 'applied_by', 'applied_at', 'result'}:
                raise AccessError(self.env._('Use Apply Update to record results.'))
        return super().create(vals_list)

    def write(self, vals):
        require_hr(self.env)
        if self.env.context.get('_onboarding_token') is not _TOKEN:
            if set(vals) & {'state', 'applied_by', 'applied_at', 'result'}:
                raise AccessError(self.env._('Use Apply Update to record results.'))
            business = {'name', 'company_id', 'employee_ids', 'operation', 'kind', 'completion_date', 'notes', 'evidence', 'evidence_name'}
            if set(vals) & business and any(b.state == 'applied' for b in self):
                raise UserError(self.env._('Applied onboarding updates cannot be changed. Use chatter for additional notes and attachments.'))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._('Onboarding updates are retained for audit.'))

    def action_apply(self):
        self.ensure_one()
        require_hr(self.env)
        self.check_access('write')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM manpower_onboarding_batch WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.state == 'applied':
            return True
        employees = self.employee_ids
        if not employees or self.company_id not in self.env.companies or employees.company_id != self.company_id:
            raise UserError(self.env._('Select employees from the update company.'))
        employees._lock_onboarding()
        if any(not e.active or not e.manpower_recruitment_status for e in employees):
            raise UserError(self.env._('Select active recruitment employees only.'))
        if self.operation == 'complete' and (not self.kind or not self.completion_date or self.completion_date > fields.Date.context_today(self)):
            raise UserError(self.env._('Choose an activity and a completion date that is not in the future.'))
        employees._ensure_onboarding()
        # Check every selected employee before writing anything; RPC is atomic.
        if self.operation == 'ready' and not (self.notes or '').strip():
            if any(e.manpower_recruitment_status != 'ready' and any(a.state != 'done' for a in e.onboarding_ids) for e in employees):
                raise UserError(self.env._('An override reason is required when any activity is pending.'))
        changed = skipped = 0
        results = []
        for employee in employees:
            if self.operation == 'complete':
                activity = employee.onboarding_ids.filtered(lambda a: a.kind == self.kind)
                if activity.state == 'done':
                    skipped += 1
                    continue
                activity.with_context(_onboarding_token=_TOKEN).write({
                    'state': 'done', 'completion_date': self.completion_date,
                    'completed_by': self.env.uid, 'batch_id': self.id, 'notes': self.notes})
                message = self.env._('Onboarding completed: %(activity)s; date: %(date)s; update #%(update)s. Notes: %(notes)s',
                    activity=self.env._(dict(KINDS)[self.kind]), date=self.completion_date.strftime('%d/%m/%Y'), update=self.id, notes=self.notes or '')
                activity.message_post(body=message)
            else:
                if employee.manpower_recruitment_status == 'ready':
                    skipped += 1
                    continue
                pending = ', '.join(self.env._(dict(KINDS)[a.kind]) for a in employee.onboarding_ids if a.state != 'done')
                employee.with_context(_onboarding_token=_TOKEN).write({
                    'manpower_recruitment_status': 'ready', 'onboarding_ready_by': self.env.uid,
                    'onboarding_ready_at': fields.Datetime.now(), 'onboarding_ready_reason': self.notes})
                message = self.env._('Ready for Marketing approved. Pending activities: %(pending)s. Reason: %(reason)s. Update #%(update)s.',
                    pending=pending or self.env._('None'), reason=self.notes or '', update=self.id)
            employee.message_post(body=message)
            results.append(employee.name + ': ' + message)
            changed += 1
        summary = self.env._('Updated: %(changed)s. Already completed/approved and skipped: %(skipped)s.', changed=changed, skipped=skipped)
        self.with_context(_onboarding_token=_TOKEN).write({'state': 'applied', 'applied_by': self.env.uid,
            'applied_at': fields.Datetime.now(), 'result': summary + '\n' + '\n'.join(results)})
        self.message_post(body=summary)
        return True
