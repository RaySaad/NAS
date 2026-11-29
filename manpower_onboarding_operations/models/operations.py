from odoo import api, fields, models, Command, SUPERUSER_ID
from odoo.exceptions import AccessError, UserError
from odoo.addons.base_iban.models.res_partner_bank import validate_iban, normalize_iban
from odoo.addons.manpower_recruitment.models.onboarding import _TOKEN as BASE_TOKEN, KINDS

TOKEN = object()
MANAGER = 'hr.group_hr_manager'
RESULTS = [('passed', 'Passed'), ('recheck', 'Recheck Required'), ('failed', 'Failed')]


def allowed(env, kind):
    return env.su or env.user.has_group(MANAGER) or env.user.has_group(
        'manpower_onboarding_operations.group_' + kind)


class Employee(models.Model):
    _inherit = 'hr.employee'

    manpower_iqama_expiry = fields.Date(string='Onboarding Iqama Expiry Date', groups='hr.group_hr_user', tracking=True)

    def action_bulk_onboarding(self):
        if not self.env.user.has_group('hr.group_hr_user'):
            raise AccessError(self.env._('HR access is required to select employees for onboarding.'))
        self.check_access('read')
        action = self.env['ir.actions.actions']._for_xml_id('manpower_onboarding_operations.activities_action')
        action['domain'] = [('employee_id', 'in', self.ids)]
        return action


class Activity(models.Model):
    _inherit = 'manpower.onboarding.activity'
    _rec_name = 'worker_name'
    _order = 'worker_name, id'

    # Operators use a limited activity record, never a private employee form.
    employee_id = fields.Many2one(groups='hr.group_hr_user')
    worker_name = fields.Char(related='employee_id.name', store=True, groups='', string='Worker', readonly=True)
    medical_result = fields.Selection(RESULTS, readonly=True, copy=False)
    medical_source = fields.Selection([('clinic', 'Clinic Result'), ('iqama', 'Inferred from Iqama Issuance'),
                                      ('override', 'HR Manager Override')], readonly=True, copy=False)
    medical_overridden = fields.Boolean(readonly=True, copy=False)
    event_ids = fields.One2many('manpower.onboarding.event', 'activity_id', string='Update History', readonly=True)
    can_update = fields.Boolean(compute='_compute_can_update')
    insurance_number = fields.Char(readonly=True, copy=False)
    insurance_provider = fields.Char(readonly=True, copy=False)
    iqama_number = fields.Char(readonly=True, copy=False)
    iqama_expiry = fields.Date(readonly=True, copy=False)
    mobile_number = fields.Char(readonly=True, copy=False)
    iban = fields.Char(string='IBAN', readonly=True, copy=False)
    bank_id = fields.Many2one('res.bank', readonly=True, copy=False)

    @api.depends_context('uid')
    def _compute_can_update(self):
        for activity in self:
            activity.can_update = allowed(self.env, activity.kind)

    def write(self, vals):
        if self.env.context.get('_operations_token') is not TOKEN:
            if set(vals) & {'medical_result', 'medical_source', 'medical_overridden', 'event_ids',
                            'insurance_number', 'insurance_provider', 'iqama_number', 'iqama_expiry',
                            'mobile_number', 'iban', 'bank_id', 'worker_name', 'company_id'}:
                raise AccessError(self.env._('Use Record Activity Result to update onboarding details.'))
            if 'responsible_id' in vals and not (self.env.su or self.env.user.has_group(MANAGER)):
                raise AccessError(self.env._('Only an HR Manager can assign the responsible person.'))
        return super().write(vals)

    def _check_operator(self):
        self.check_access('read')
        for activity in self:
            if activity.company_id not in self.env.companies or not allowed(self.env, activity.kind):
                raise AccessError(self.env._('You do not have permission to update this activity in this company.'))
            employee = activity.sudo().employee_id
            if not employee.active or not employee.manpower_recruitment_status:
                raise UserError(self.env._('Select active recruitment employees only.'))

    def _lock_employee(self):
        employees = self.sudo().employee_id.sorted('id')
        if employees:
            employees.flush_recordset()
            self.env.cr.execute('SELECT id FROM hr_employee WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(employees.ids)])
            employees.invalidate_recordset()
            self.invalidate_recordset()

    def action_complete(self):
        self._check_operator()
        if not self or len(set(self.mapped('kind'))) != 1 or len(self.company_id) != 1:
            raise UserError(self.env._('Select one activity type and one company per update.'))
        wizard = self.env['manpower.activity.result'].create({
            'kind': self[0].kind,
            'line_ids': [Command.create({'activity_id': a.id}) for a in self],
        })
        return {'type': 'ir.actions.act_window', 'name': self.env._('Record Activity Result'),
                'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}

    def _event(self, values):
        self.ensure_one()
        self.env['manpower.onboarding.event'].sudo().with_context(_operations_token=TOKEN).create({
            'activity_id': self.id, 'actor_id': self.env.uid, **values})

    def _apply_result(self, data, completion_date, reason='', batch_id=False):
        self.ensure_one()
        self._check_operator()
        self._lock_employee()
        self._check_operator()
        if not completion_date or completion_date > fields.Date.context_today(self):
            raise UserError(self.env._('Enter a completion date that is not in the future.'))
        if self.state == 'done' and self.kind != 'medical':
            raise UserError(self.env._('This activity is already completed. Its recorded result cannot be overwritten.'))
        employee = self.sudo().employee_id
        task = self.with_user(SUPERUSER_ID).sudo().with_context(_operations_token=TOKEN, _onboarding_token=BASE_TOKEN)
        values = {'state': 'done', 'completion_date': completion_date, 'completed_by': self.env.uid,
                  'notes': reason or False, 'batch_id': batch_id}
        event = {'result_date': completion_date, 'notes': reason or False,
                 'evidence': data.get('evidence'), 'evidence_name': data.get('evidence_name')}
        if self.kind == 'medical':
            result = data.get('medical_result')
            if result not in dict(RESULTS):
                raise UserError(self.env._('Select Passed, Recheck Required or Failed for every worker.'))
            if self.state == 'done':
                raise UserError(self.env._('Completed medical results are retained. An HR Manager must review later medical changes separately.'))
            if result != 'failed' and self.medical_result == 'failed':
                if not self.env.user.has_group(MANAGER) or not reason.strip():
                    raise UserError(self.env._('An HR Manager and a recorded reason are required after a failed medical result.'))
            values.update(medical_result=result, medical_source='clinic', medical_overridden=False)
            if result != 'passed':
                values.update(state='pending', completion_date=False, completed_by=False)
            event.update(medical_result=result, source='clinic')
        elif self.kind == 'insurance':
            values.update(insurance_number=data.get('insurance_number'), insurance_provider=data.get('insurance_provider'))
            event.update(insurance_number=data.get('insurance_number'), insurance_provider=data.get('insurance_provider'))
        elif self.kind == 'iqama':
            number = (data.get('iqama_number') or '').strip()
            expiry = data.get('iqama_expiry')
            if len(number) != 10 or not number.isascii() or not number.isdigit() or not expiry or expiry <= completion_date:
                raise UserError(self.env._('Enter a 10-digit Iqama number and an expiry date after the completion date.'))
            # Both the Iqama and medical changes share this employee lock and transaction.
            medical = employee.onboarding_ids.filtered(lambda a: a.kind == 'medical')
            if len(medical) != 1:
                raise UserError(self.env._('Initialize the medical activity before issuing Iqama.'))
            failed = medical.medical_result == 'failed'
            if failed and (not self.env.user.has_group(MANAGER) or not reason.strip()):
                raise UserError(self.env._('An HR Manager and a recorded reason are required after a failed medical result.'))
            if employee.identification_id and employee.identification_id != number:
                raise UserError(self.env._('The employee already has a different Iqama number. Ask HR to resolve it first.'))
            self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ['onboarding-iqama:' + number])
            duplicates = self.env['hr.employee'].sudo().with_context(active_test=False).search_count([
                ('identification_id', '=', number), ('id', '!=', employee.id)])
            if duplicates:
                raise UserError(self.env._('This Iqama number is already assigned to another employee.'))
            employee_values = {'identification_id': number, 'manpower_iqama_expiry': expiry}
            # Saddad's current and legacy employee expiry fields, when installed.
            for field in ('saddad_iqama_expiry', 'identification_expiry_date'):
                if field in employee._fields:
                    employee_values[field] = expiry
            employee.write(employee_values)
            values.update(iqama_number=number, iqama_expiry=expiry)
            event.update(iqama_number=number, iqama_expiry=expiry)
            if medical.state != 'done' or not medical.medical_result or failed:
                source = 'override' if failed else 'iqama'
                medical_values = {
                    'state': 'done', 'medical_result': 'failed' if failed else 'passed',
                    'medical_source': source, 'medical_overridden': failed,
                }
                if medical.state != 'done':
                    medical_values.update(completion_date=completion_date, completed_by=self.env.uid,
                        notes=reason if failed else self.env._('Medical pass inferred from successful Iqama issuance.'))
                medical.with_user(SUPERUSER_ID).sudo().with_context(_operations_token=TOKEN, _onboarding_token=BASE_TOKEN).write(medical_values)
                self.env['manpower.onboarding.event'].sudo().with_context(_operations_token=TOKEN).create({
                    'activity_id': medical.id, 'actor_id': self.env.uid, 'result_date': completion_date,
                    'source': source, 'medical_result': 'failed' if failed else 'passed',
                    'notes': reason if failed else self.env._('Medical pass inferred from successful Iqama issuance.'),
                    'iqama_number': number,
                    'evidence': data.get('evidence'), 'evidence_name': data.get('evidence_name'),
                })
        elif self.kind == 'sim':
            mobile = (data.get('mobile_number') or '').strip()
            if not mobile or sum(c.isdigit() for c in mobile) < 7:
                raise UserError(self.env._('Enter a valid mobile number for every worker.'))
            employee.write({'mobile_phone': mobile})
            values['mobile_number'] = event['mobile_number'] = mobile
        elif self.kind == 'bank':
            iban = normalize_iban(data.get('iban') or '').upper()
            validate_iban(iban)
            bank = self.env['res.bank'].browse(data.get('bank_id')).exists()
            if not bank:
                raise UserError(self.env._('Select a bank for every worker.'))
            bank.check_access('read')
            partner = employee.work_contact_id
            if not partner:
                raise UserError(self.env._('Ask HR to create the employee work contact before linking a bank account.'))
            self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ['onboarding-iban:' + iban])
            accounts = self.env['res.partner.bank'].sudo().search([('sanitized_acc_number', '=', iban)])
            if any(a.partner_id != partner or (a.company_id and a.company_id != employee.company_id) or a.bank_id != bank for a in accounts):
                raise UserError(self.env._('This IBAN is linked to a different owner, company or bank. Ask HR to resolve it.'))
            account = accounts[:1] or self.env['res.partner.bank'].sudo().create({
                'acc_number': iban, 'partner_id': partner.id, 'bank_id': bank.id,
                'company_id': employee.company_id.id,
            })
            # Do not replace existing payroll allocation or mark a bank account trusted.
            employee.write({'bank_account_ids': [Command.link(account.id)]})
            values.update(iban=iban, bank_id=bank.id)
            event.update(iban=iban, bank_id=bank.id)
        task.write(values)
        self._event(event)
        task.message_post(author_id=self.env.user.partner_id.id, body=self.env._('Activity result recorded by %(user)s on %(date)s.',
                                         user=self.env.user.name, date=completion_date))


class Event(models.Model):
    _name = 'manpower.onboarding.event'
    _description = 'Onboarding Result History'
    _order = 'id desc'
    _rec_name = 'worker_name'

    activity_id = fields.Many2one('manpower.onboarding.activity', required=True, ondelete='restrict')
    worker_name = fields.Char(related='activity_id.worker_name', store=True)
    kind = fields.Selection(related='activity_id.kind', store=True)
    company_id = fields.Many2one(related='activity_id.company_id', store=True)
    actor_id = fields.Many2one('res.users', required=True)
    recorded_at = fields.Datetime(default=fields.Datetime.now, required=True)
    result_date = fields.Date(required=True)
    medical_result = fields.Selection(RESULTS)
    source = fields.Selection([('clinic', 'Clinic Result'), ('iqama', 'Inferred from Iqama Issuance'),
                               ('override', 'HR Manager Override'), ('readiness', 'Readiness Override')])
    notes = fields.Text()
    evidence = fields.Binary(string='Supporting Document', attachment=True)
    evidence_name = fields.Char(string='Document Name')
    insurance_number = fields.Char()
    insurance_provider = fields.Char()
    iqama_number = fields.Char()
    iqama_expiry = fields.Date()
    mobile_number = fields.Char()
    iban = fields.Char(string='IBAN')
    bank_id = fields.Many2one('res.bank')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_operations_token') is not TOKEN:
            raise AccessError(self.env._('History is created only by an onboarding action.'))
        clean = self.with_context({k: v for k, v in self.env.context.items() if not k.startswith('default_')})
        return super(Event, clean).create([{**vals, 'recorded_at': fields.Datetime.now()} for vals in vals_list])

    def write(self, vals):
        raise UserError(self.env._('Recorded history cannot be changed.'))

    def unlink(self):
        raise UserError(self.env._('Recorded history cannot be deleted.'))


class Result(models.TransientModel):
    _name = 'manpower.activity.result'
    _description = 'Record Activity Result'

    kind = fields.Selection(KINDS, required=True)
    completion_date = fields.Date(default=fields.Date.context_today, required=True)
    reason = fields.Text(string='Notes / Override Reason')
    evidence = fields.Binary(string='Shared Supporting Document')
    evidence_name = fields.Char(string='Document Name')
    line_ids = fields.One2many('manpower.activity.result.line', 'wizard_id')

    def action_apply(self):
        self.ensure_one()
        self.check_access('write')
        if not self.line_ids or len(self.line_ids.activity_id) != len(self.line_ids):
            raise UserError(self.env._('Select activities once each.'))
        activities = self.line_ids.activity_id
        activities._check_operator()
        if len(activities.company_id) != 1 or any(a.kind != self.kind for a in activities):
            raise UserError(self.env._('Select one activity type and one company per update.'))
        activities._lock_employee()
        for line in self.line_ids:
            line.activity_id._apply_result({
                'medical_result': line.medical_result, 'insurance_number': line.insurance_number,
                'insurance_provider': line.insurance_provider, 'iqama_number': line.iqama_number,
                'iqama_expiry': line.iqama_expiry, 'mobile_number': line.mobile_number,
                'iban': line.iban, 'bank_id': line.bank_id.id,
                'evidence': self.evidence, 'evidence_name': self.evidence_name,
            }, self.completion_date, line.reason or self.reason or '')
        return {'type': 'ir.actions.act_window_close'}


class ResultLine(models.TransientModel):
    _name = 'manpower.activity.result.line'
    _description = 'Worker Activity Result'

    wizard_id = fields.Many2one('manpower.activity.result', required=True, ondelete='cascade')
    activity_id = fields.Many2one('manpower.onboarding.activity', required=True)
    worker_name = fields.Char(related='activity_id.worker_name')
    medical_result = fields.Selection(RESULTS)
    insurance_number = fields.Char()
    insurance_provider = fields.Char()
    iqama_number = fields.Char()
    iqama_expiry = fields.Date()
    mobile_number = fields.Char()
    iban = fields.Char(string='IBAN')
    bank_id = fields.Many2one('res.bank')
    reason = fields.Text(string='Worker Notes / Override Reason')


class Batch(models.Model):
    _inherit = 'manpower.onboarding.batch'

    def action_apply(self):
        self.ensure_one()
        self.check_access('write')
        if self.operation == 'complete':
            # Retain legacy batch records, but do not permit their generic Done action
            # to bypass the new required identifiers/results or per-kind permissions.
            raise UserError(self.env._('Use Onboarding Activities and Record Activity Result. Enter the required details for each worker there.'))
        if not self.env.user.has_group('hr.group_hr_user'):
            raise AccessError(self.env._('HR access is required to approve readiness.'))
        self.employee_ids._lock_onboarding()
        medical = self.employee_ids.onboarding_ids.filtered(lambda a: a.kind == 'medical' and a.medical_result == 'failed')
        if medical and (not self.env.user.has_group(MANAGER) or not (self.notes or '').strip()):
            raise UserError(self.env._('An HR Manager and a recorded reason are required after a failed medical result.'))
        was_applied = self.state == 'applied'
        result = super().action_apply()
        if medical and not was_applied:
            for activity in medical:
                activity._event({'result_date': fields.Date.context_today(self), 'source': 'readiness',
                                 'medical_result': 'failed', 'notes': self.notes})
        return result
