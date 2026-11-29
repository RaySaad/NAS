from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from .worker_contract import _CONFIRM

COMPONENTS = ('manpower_food_allowance', 'manpower_project_allowance',
              'manpower_incentive_allowance', 'manpower_other_allowance')
PAYROLL = 'hr_payroll.group_hr_payroll_user'
NATIVE_OTHER = 'l10n_sa_hr_payroll.ksa_saudi_other_allowances_salary_rule'
SA_TYPE = 'l10n_sa_hr_payroll.ksa_employee_payroll_structure_type'
SA_STRUCTURE = 'l10n_sa_hr_payroll.ksa_saudi_employee_payroll_structure'


class ContractVersion(models.Model):
    _inherit = 'hr.version'

    manpower_breakdown_enabled = fields.Boolean(string='Recruitment Allowance Breakdown', default=False, copy=True, groups=PAYROLL, tracking=True)
    manpower_food_allowance = fields.Monetary(string='Food Allowance', groups=PAYROLL, tracking=True)
    manpower_project_allowance = fields.Monetary(string='Project Allowance', groups=PAYROLL, tracking=True)
    manpower_incentive_allowance = fields.Monetary(string='Incentive Allowance', groups=PAYROLL, tracking=True)
    manpower_other_allowance = fields.Monetary(string='Others', groups=PAYROLL, tracking=True)
    manpower_duration_years = fields.Integer(string='Recruitment Contract Duration (Years)', groups=PAYROLL, tracking=True)
    manpower_source_worker_id = fields.Many2one('manpower.incoming.worker', string='Recruitment Source', readonly=True, copy=False, ondelete='restrict', groups=PAYROLL)
    manpower_total_package = fields.Monetary(string='Total Monthly Package', compute='_compute_manpower_package', groups=PAYROLL)

    @api.depends('wage', 'l10n_sa_housing_allowance', 'l10n_sa_transportation_allowance', 'l10n_sa_other_allowances')
    def _compute_manpower_package(self):
        for version in self:
            version.manpower_total_package = (version.wage + version.l10n_sa_housing_allowance +
                version.l10n_sa_transportation_allowance + version.l10n_sa_other_allowances)

    @api.model_create_multi
    def create(self, vals_list):
        prepared=[]
        for vals in vals_list:
            vals=dict(vals)
            if vals.get('manpower_breakdown_enabled'):
                vals['l10n_sa_other_allowances']=sum(vals.get(k,0) for k in COMPONENTS)
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        if not (set(vals) & (set(COMPONENTS) | {'l10n_sa_other_allowances','manpower_breakdown_enabled'})):
            return super().write(vals)
        for version in self:
            data=dict(vals)
            if version.manpower_breakdown_enabled and data.get('manpower_breakdown_enabled') is False:
                raise UserError(self.env._('Keep the allowance breakdown enabled; edit its individual components.'))
            if data.get('manpower_breakdown_enabled',version.manpower_breakdown_enabled):
                total=sum(data.get(k,version[k]) for k in COMPONENTS)
                if 'l10n_sa_other_allowances' in data and version.currency_id.compare_amounts(data['l10n_sa_other_allowances'],total):
                    raise UserError(self.env._('Edit Food, Project, Incentive and Others; their payroll total is calculated automatically.'))
                data['l10n_sa_other_allowances']=total
            super(ContractVersion,version).write(data)
        return True

    @api.constrains(*COMPONENTS)
    def _check_manpower_amounts(self):
        for version in self:
            if any(version[k]<0 for k in COMPONENTS):
                raise ValidationError(self.env._('Allowance amounts cannot be negative.'))


class Employee(models.Model):
    _inherit = 'hr.employee'

    manpower_breakdown_enabled = fields.Boolean(string='Recruitment Allowance Breakdown', related='version_id.manpower_breakdown_enabled', readonly=False, inherited=True, groups=PAYROLL)
    manpower_food_allowance = fields.Monetary(string='Food Allowance', related='version_id.manpower_food_allowance', readonly=False, inherited=True, groups=PAYROLL)
    manpower_project_allowance = fields.Monetary(string='Project Allowance', related='version_id.manpower_project_allowance', readonly=False, inherited=True, groups=PAYROLL)
    manpower_incentive_allowance = fields.Monetary(string='Incentive Allowance', related='version_id.manpower_incentive_allowance', readonly=False, inherited=True, groups=PAYROLL)
    manpower_other_allowance = fields.Monetary(string='Others', related='version_id.manpower_other_allowance', readonly=False, inherited=True, groups=PAYROLL)
    manpower_duration_years = fields.Integer(string='Recruitment Contract Duration (Years)', related='version_id.manpower_duration_years', readonly=True, inherited=True, groups=PAYROLL)
    manpower_source_worker_id = fields.Many2one(string='Recruitment Source', related='version_id.manpower_source_worker_id', readonly=True, inherited=True, groups=PAYROLL)
    manpower_total_package = fields.Monetary(string='Total Monthly Package', related='version_id.manpower_total_package', readonly=True, inherited=True, groups=PAYROLL)


class IncomingWorker(models.Model):
    _inherit = 'manpower.incoming.worker'

    payroll_version_id = fields.Many2one('hr.version', string='Transferred Odoo Contract', readonly=True, copy=False, ondelete='restrict', groups=PAYROLL, tracking=True)
    payroll_transferred_at = fields.Datetime(string='Payroll Transfer Time', readonly=True, copy=False, groups=PAYROLL)
    payroll_transferred_by_id = fields.Many2one('res.users', string='Payroll Transferred By', readonly=True, copy=False, groups=PAYROLL)

    def _guard_contract_audit(self, vals):
        super()._guard_contract_audit(vals)
        if set(vals) & {'payroll_version_id','payroll_transferred_at','payroll_transferred_by_id'} and self.env.context.get('_contract_confirm') is not _CONFIRM:
            raise AccessError(self.env._('Use the contract transfer action to record payroll integration.'))

    def _payroll_values(self):
        self.ensure_one()
        if not self.env.user.has_group(PAYROLL):
            raise AccessError(self.env._('Payroll Officer access is required to transfer contract details.'))
        company=self.employee_id.company_id or self.env.company
        if company not in self.env.companies:
            raise AccessError(self.env._('Select the employee company before transferring the contract.'))
        if company.country_id.code != 'SA' or company.currency_id.name != 'SAR':
            raise UserError(self.env._('Contract transfer requires a Saudi company with SAR currency.'))
        if not self.arrival_date or self.contract_duration_years<=0 or self.basic_salary<=0:
            raise UserError(self.env._('Enter arrival date, positive contract duration and basic salary before payroll transfer.'))
        return {
            'date_version':self.arrival_date,'contract_date_start':self.arrival_date,
            'contract_date_end':self.contract_end_date,'wage':self.basic_salary,
            'structure_type_id':self.env.ref(SA_TYPE).id,'wage_type':'monthly','schedule_pay':'monthly',
            'manpower_breakdown_enabled':True,'manpower_duration_years':self.contract_duration_years,
            'manpower_source_worker_id':self.id,
            'l10n_sa_housing_allowance':self.housing_allowance,
            'l10n_sa_transportation_allowance':self.transportation_allowance,
            'manpower_food_allowance':self.food_allowance,'manpower_project_allowance':self.project_allowance,
            'manpower_incentive_allowance':self.incentive_allowance,'manpower_other_allowance':self.other_allowance,
        }

    def _transfer_payroll_contract(self):
        self.ensure_one()
        if self.payroll_version_id:
            return
        vals=self._payroll_values()
        employee=self.employee_id
        employee.check_access('write')
        employee.flush_recordset()
        self.env.cr.execute('SELECT id FROM hr_employee WHERE id=%s FOR UPDATE',[employee.id])
        employee.invalidate_recordset()
        versions=employee.with_context(active_test=False).version_ids
        versions.check_access('write')
        if len(versions)!=1:
            raise UserError(self.env._('This employee already has contract history. Review the existing contract instead of overwriting it.'))
        version=versions
        version.flush_recordset()
        self.env.cr.execute('SELECT id FROM hr_version WHERE id=%s FOR UPDATE',[version.id])
        version.invalidate_recordset()
        if (version.contract_date_start or version.contract_date_end or version.wage or
            version.l10n_sa_housing_allowance or version.l10n_sa_transportation_allowance or
            version.l10n_sa_other_allowances or any(version[k] for k in COMPONENTS) or
            version.manpower_source_worker_id or
            self.env['hr.payslip'].search_count([('employee_id','=',employee.id)]) or
            self.env['hr.work.entry'].search_count([('employee_id','=',employee.id)])):
            raise UserError(self.env._('This employee has existing contract values or payroll history. Nothing was overwritten; review the existing contract.'))
        version.write(vals)
        self.with_context(_contract_confirm=_CONFIRM).write({
            'payroll_version_id':version.id,'payroll_transferred_at':fields.Datetime.now(),
            'payroll_transferred_by_id':self.env.uid,
        })
        self.message_post(body=self.env._('Approved recruitment terms transferred to the Odoo contract. Future salary changes are managed on the employee contract.'))
        employee.message_post(body=self.env._('Contract dates, salary and allowances transferred from the approved recruitment record.'))

    def action_confirm_contract(self):
        if not self.env.user.has_group(PAYROLL):
            raise AccessError(self.env._('Payroll Officer access is required to transfer contract details.'))
        self._lock_arrival()
        for worker in self:
            worker._payroll_values()
        result=super().action_confirm_contract()
        for worker in self:
            if worker.contract_confirmed:
                worker._transfer_payroll_contract()
        return result

    def action_transfer_payroll_contract(self):
        if not self.env.user.has_group(PAYROLL):
            raise AccessError(self.env._('Payroll Officer access is required to transfer contract details.'))
        self._lock_arrival()
        for worker in self:
            if not worker.contract_confirmed or not worker.employee_id:
                raise UserError(self.env._('Confirm the recruitment contract and employee before transferring to payroll.'))
            worker._transfer_payroll_contract()
        return True

    def action_open_payroll_contract(self):
        self.ensure_one()
        if not self.payroll_version_id:
            raise UserError(self.env._('No payroll contract has been transferred yet.'))
        return self.payroll_version_id.get_formview_action()


class SalaryRule(models.Model):
    _inherit = 'hr.salary.rule'

    def _compute_rule(self, localdict):
        amount,quantity,rate=super()._compute_rule(localdict)
        version=localdict.get('version')
        if self == self.env.ref(NATIVE_OTHER) and version and version.manpower_breakdown_enabled:
            # Preserve the native rule's calendar/attendance proration. Split its
            # amount between Others and three following allowance rules once.
            localdict['manpower_other_amount']=amount
            localdict['manpower_other_quantity']=quantity
            localdict['manpower_other_rate']=rate
            total=version.l10n_sa_other_allowances
            amount=amount*version.manpower_other_allowance/total if total else 0
        return amount,quantity,rate


class Payslip(models.Model):
    _inherit = 'hr.payslip'

    def _get_payslip_lines(self):
        structure=self.env.ref(SA_STRUCTURE)
        required=self.env.ref(NATIVE_OTHER)
        extras=self.env['hr.salary.rule']
        for key in ('food','project','incentive'):
            extras |= self.env.ref('manpower_recruitment.salary_rule_manpower_'+key)
        for slip in self:
            if slip.version_id.manpower_breakdown_enabled and slip.struct_id == structure:
                if not required.active or any(not r.active for r in extras) or not (required|extras) <= slip.struct_id.rule_ids or any(r.sequence<=required.sequence for r in extras):
                    raise UserError(self.env._('Recruitment allowance rules are missing, disabled or out of order. Review the Saudi monthly payroll structure.'))
        return super()._get_payslip_lines()
