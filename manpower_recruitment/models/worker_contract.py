from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


ALLOWANCES = ('basic_salary', 'food_allowance', 'housing_allowance',
              'transportation_allowance', 'project_allowance', 'incentive_allowance', 'other_allowance')
TERMS = set(ALLOWANCES) | {'contract_duration_years'}
_CONFIRM = object()


class IncomingWorker(models.Model):
    _inherit = 'manpower.incoming.worker'

    contract_duration_years = fields.Integer(string='Contract Duration (Years)', tracking=True, groups='hr.group_hr_user')
    contract_start_date = fields.Date(string='Contract Start Date', related='arrival_date', groups='hr.group_hr_user')
    contract_end_date = fields.Date(string='Contract End Date', compute='_compute_contract_end', groups='hr.group_hr_user')
    contract_currency_id = fields.Many2one('res.currency', string='Contract Currency',
                                          compute='_compute_contract_currency', groups='hr.group_hr_user')
    basic_salary = fields.Monetary(string='Basic Salary', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    food_allowance = fields.Monetary(string='Food Allowance', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    housing_allowance = fields.Monetary(string='Housing Allowance', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    transportation_allowance = fields.Monetary(string='Transportation Allowance', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    project_allowance = fields.Monetary(string='Project Allowance', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    incentive_allowance = fields.Monetary(string='Incentive Allowance', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    other_allowance = fields.Monetary(string='Others', currency_field='contract_currency_id', tracking=True, groups='hr.group_hr_user')
    total_monthly_package = fields.Monetary(string='Total Monthly Package', currency_field='contract_currency_id',
                                          compute='_compute_package', groups='hr.group_hr_user')
    contract_confirmed = fields.Boolean(string='Contract Confirmed', readonly=True, copy=False, tracking=True)
    contract_confirmed_by_id = fields.Many2one('res.users', string='Contract Confirmed By', readonly=True, copy=False)
    contract_confirmed_at = fields.Datetime(string='Contract Confirmation Time', readonly=True, copy=False)

    def _compute_contract_currency(self):
        for worker in self:
            worker.contract_currency_id = self.env.ref('base.SAR')

    @api.depends('arrival_date', 'contract_duration_years')
    def _compute_contract_end(self):
        for worker in self:
            worker.contract_end_date = (worker.arrival_date + relativedelta(years=worker.contract_duration_years, days=-1)
                                        if worker.arrival_date and worker.contract_duration_years > 0 else False)

    @api.depends(*ALLOWANCES)
    def _compute_package(self):
        for worker in self:
            worker.total_monthly_package = sum(worker[name] for name in ALLOWANCES)

    @api.constrains('contract_duration_years', *ALLOWANCES)
    def _check_contract_amounts(self):
        for worker in self:
            if worker.contract_duration_years < 0 or any(worker[name] < 0 for name in ALLOWANCES):
                raise ValidationError(self.env._('Contract duration and salary amounts cannot be negative.'))

    def _guard_contract_audit(self, vals):
        if set(vals) & {'contract_confirmed', 'contract_confirmed_by_id', 'contract_confirmed_at'}:
            if self.env.context.get('_contract_confirm') is not _CONFIRM:
                raise AccessError(self.env._('Use Confirm Contract to record contract approval.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._guard_contract_audit(vals)
            if vals.get('employee_id'):
                raise UserError(self.env._('Create the employee through Confirm Contract after arrival.'))
        return super().create(vals_list)

    def write(self, vals):
        self._guard_contract_audit(vals)
        if 'employee_id' in vals and self.env.context.get('_contract_confirm') is not _CONFIRM:
            if any(vals['employee_id'] != worker.employee_id.id for worker in self):
                raise UserError(self.env._('Create the employee through Confirm Contract after arrival.'))
        # Serialize edits with confirmation so terms cannot change during approval.
        if set(vals) & (TERMS | {'arrival_date'}):
            self._lock_arrival()
            if set(vals) & TERMS and any(worker.contract_confirmed for worker in self):
                raise UserError(self.env._('Confirmed contract terms cannot be changed here.'))
        return super().write(vals)

    def action_confirm_contract(self):
        if not self.env.user.has_group('hr.group_hr_user'):
            raise AccessError(self.env._('Only an HR Officer can confirm contract details.'))
        self._lock_arrival()
        for worker in self:
            if worker.contract_confirmed:
                continue
            if not worker.active or worker.status != 'arrived' or not worker.arrival_date:
                raise UserError(self.env._('Confirm worker arrival before confirming the contract.'))
            if worker.contract_duration_years <= 0 or worker.basic_salary <= 0:
                raise UserError(self.env._('Enter a positive contract duration in years and a positive basic salary.'))
            employee = worker.employee_id
            if not employee:
                existing = self.env['hr.employee'].with_context(active_test=False).search([
                    ('passport_id', '=', worker.passport_number)], limit=1)
                if existing:
                    raise UserError(self.env._('An employee already has this passport. Resolve the employee link before confirming arrival.'))
                employee = self.env['hr.employee'].create({
                    'name': worker.name, 'job_title': worker.job_title,
                    'employee_type': 'worker',
                    'country_id': worker.nationality_id.id, 'passport_id': worker.passport_number,
                    'manpower_recruitment_status': 'new',
                })
            worker.with_context(_contract_confirm=_CONFIRM).write({
                'employee_id': employee.id, 'contract_confirmed': True,
                'contract_confirmed_by_id': self.env.user.id, 'contract_confirmed_at': fields.Datetime.now(),
            })
            worker._sync_muqeem_employee()
        return True
