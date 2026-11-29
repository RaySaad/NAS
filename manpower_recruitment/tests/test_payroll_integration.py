from datetime import date
from types import SimpleNamespace
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import UserError, AccessError
from ..models.worker_contract import _CONFIRM


@tagged('post_install', '-at_install')
class TestPayrollIntegration(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({'country_id':cls.env.ref('base.sa').id,'currency_id':cls.env.ref('base.SAR').id})
        cls.env.user.group_ids |= cls.env.ref('hr_payroll.group_hr_payroll_manager') | cls.env.ref('manpower_recruitment.manpower_recruitment_group_manager')
        cls.visa=cls.env['manpower.main.visa'].create({'visa_number':'PAYROLL-QA'})

    def worker(self, **extra):
        worker=self.env['manpower.incoming.worker'].create({
            'name':'Payroll Worker','passport_number':'PAYROLL001','nationality_id':self.env.ref('base.in').id,
            'main_visa_id':self.visa.id,'arrival_date':'2026-09-01','contract_duration_years':2,
            'basic_salary':1500,'housing_allowance':400,'transportation_allowance':100,
            'food_allowance':300,'project_allowance':50,'incentive_allowance':75,'other_allowance':25,**extra})
        worker.action_confirm_arrival()
        return worker

    def payslip(self, worker, out_days=0):
        slip=self.env['hr.payslip'].create({'name':'Payroll integration QA','employee_id':worker.employee_id.id,'version_id':worker.payroll_version_id.id,
            'date_from':'2026-09-01','date_to':'2026-09-30',
            'struct_id':self.env.ref('l10n_sa_hr_payroll.ksa_saudi_employee_payroll_structure').id})
        days=[(5,0,0),(0,0,{'work_entry_type_id':self.env.ref('hr_work_entry.work_entry_type_attendance').id,
                          'number_of_days':30-out_days,'number_of_hours':8*(30-out_days)})]
        if out_days:
            days.append((0,0,{'work_entry_type_id':self.env.ref('hr_payroll.hr_work_entry_type_out_of_contract').id,
                             'number_of_days':out_days,'number_of_hours':out_days*8}))
        slip.worked_days_line_ids=days
        return slip

    def test_contract_mapping_and_idempotency(self):
        worker=self.worker();worker.action_confirm_contract()
        version=worker.payroll_version_id
        self.assertEqual(version.employee_id,worker.employee_id)
        self.assertEqual(version.date_version,date(2026,9,1))
        self.assertEqual(version.contract_date_start,date(2026,9,1))
        self.assertEqual(version.contract_date_end,date(2028,8,31))
        self.assertEqual(version.wage,1500)
        self.assertEqual(version.l10n_sa_housing_allowance,400)
        self.assertEqual(version.l10n_sa_transportation_allowance,100)
        self.assertEqual(version.l10n_sa_other_allowances,450)
        self.assertEqual(version.manpower_total_package,2450)
        self.assertEqual(worker.employee_id.manpower_food_allowance,300)
        worker.action_confirm_contract();worker.action_transfer_payroll_contract()
        self.assertEqual(worker.payroll_version_id,version)
        self.assertEqual(len(worker.employee_id.version_ids),1)

    def test_full_payslip_has_separate_lines_without_double_counting(self):
        worker=self.worker();worker.action_confirm_contract()
        slip=self.payslip(worker)
        lines=slip._get_payslip_lines()
        totals={line['code']:line['total'] for line in lines}
        for code,value in {'BASIC':1500,'HOUALLOW':400,'TRAALLOW':100,'OTALLOW':25,'MP_FOOD':300,'MP_PROJECT':50,'MP_INCENTIVE':75,'GROSS':2450}.items():
            self.assertAlmostEqual(totals[code],value,places=2)
        self.env['hr.payslip.line'].create(lines)
        self.assertEqual(len(slip.line_ids.filtered(lambda l:l.code=='MP_FOOD')),1)

    def test_native_other_unchanged_without_breakdown(self):
        worker=self.worker();worker.action_confirm_contract()
        slip=self.payslip(worker)
        local=slip._get_localdict()
        local['version']=SimpleNamespace(manpower_breakdown_enabled=False,work_entry_source='calendar',l10n_sa_other_allowances=450)
        self.assertEqual(self.env.ref('l10n_sa_hr_payroll.ksa_saudi_other_allowances_salary_rule')._compute_rule(local)[0],450)

    def test_native_proration_is_preserved(self):
        worker=self.worker();worker.action_confirm_contract()
        slip=self.payslip(worker)
        local=slip._get_localdict()
        local['version']=SimpleNamespace(manpower_breakdown_enabled=True,work_entry_source='attendance',
            l10n_sa_other_allowances=450,manpower_other_allowance=25,
            manpower_food_allowance=300,manpower_project_allowance=50,manpower_incentive_allowance=75)
        local['worked_days']={'WORK100':SimpleNamespace(number_of_days=10)}
        amount,_,_=self.env.ref('l10n_sa_hr_payroll.ksa_saudi_other_allowances_salary_rule')._compute_rule(local)
        self.assertAlmostEqual(amount,25/3)
        for key,value in [('food',300),('project',50),('incentive',75)]:
            result=self.env.ref('manpower_recruitment.salary_rule_manpower_'+key)._compute_rule(local)
            self.assertAlmostEqual(result[0],value/3)

    def test_salary_change_does_not_overwrite_recruitment_snapshot(self):
        worker=self.worker();worker.action_confirm_contract()
        worker.payroll_version_id.manpower_food_allowance=500
        self.assertEqual(worker.payroll_version_id.l10n_sa_other_allowances,650)
        self.assertEqual(worker.food_allowance,300)
        worker.action_transfer_payroll_contract()
        self.assertEqual(worker.payroll_version_id.manpower_food_allowance,500)
        with self.assertRaises(UserError):worker.payroll_version_id.l10n_sa_other_allowances=100

    def test_existing_populated_contract_blocked(self):
        worker=self.worker()
        employee=self.env['hr.employee'].create({'name':worker.name,'wage':900})
        worker.with_context(_contract_confirm=_CONFIRM).write({'employee_id':employee.id})
        with self.assertRaises(UserError),self.cr.savepoint():worker.action_confirm_contract()
        self.assertEqual(employee.wage,900)
        self.assertFalse(worker.payroll_version_id)

    def test_legacy_confirmed_worker_can_transfer_once(self):
        worker=self.worker()
        employee=self.env['hr.employee'].create({'name':worker.name})
        worker.with_context(_contract_confirm=_CONFIRM).write({'employee_id':employee.id,'contract_confirmed':True})
        worker.action_transfer_payroll_contract()
        self.assertEqual(worker.employee_id,employee)
        self.assertTrue(worker.payroll_version_id)

    def test_currency_guard_and_audit(self):
        worker=self.worker()
        self.env.company.currency_id=self.env.ref('base.USD')
        with self.assertRaises(UserError):worker.action_confirm_contract()
        self.assertFalse(worker.employee_id)
        with self.assertRaises(AccessError):worker.payroll_transferred_at='2026-09-01 00:00:00'

    def test_missing_salary_rule_blocks_incomplete_payroll(self):
        worker=self.worker();worker.action_confirm_contract()
        slip=self.payslip(worker)
        self.env.ref('manpower_recruitment.salary_rule_manpower_food').active=False
        with self.assertRaises(UserError):slip._get_payslip_lines()

    def test_payroll_officer_can_transfer_without_admin(self):
        user=self.env['res.users'].create({
            'name':'Recruitment Payroll Officer','login':'recruitment_payroll_qa',
            'company_id':self.env.company.id,'company_ids':[(6,0,self.env.company.ids)],
            'group_ids':[(6,0,[self.env.ref('base.group_user').id,
                self.env.ref('hr_payroll.group_hr_payroll_user').id,
                self.env.ref('manpower_recruitment.manpower_recruitment_group_manager').id])]})
        worker=self.worker().with_user(user)
        worker.action_confirm_contract()
        self.assertEqual(worker.payroll_version_id.manpower_food_allowance,300)

    def test_zero_extra_allowances(self):
        worker=self.worker(food_allowance=0,project_allowance=0,incentive_allowance=0,other_allowance=0)
        worker.action_confirm_contract()
        lines=self.payslip(worker)._get_payslip_lines()
        totals={line['code']:line['total'] for line in lines}
        self.assertAlmostEqual(totals['GROSS'],2000)
        self.assertFalse(any(totals.get(code,0) for code in ('MP_FOOD','MP_PROJECT','MP_INCENTIVE','OTALLOW')))

    def test_allowance_forms_keep_inner_layout_and_visible_components(self):
        # A nested group changes the whole Saudi section to Odoo OuterGroup,
        # separating labels from values and collapsing the narrow amount rows.
        for xmlid in ('employee_recruitment_payroll_form','version_recruitment_payroll_form'):
            arch=self.env.ref('manpower_recruitment.'+xmlid)._get_combined_arch()
            parent=arch.xpath("//div[@name='l10n_sa_other_allowances']/..")[0]
            self.assertFalse(parent.xpath('./group'))
            for name in ('manpower_food_allowance','manpower_project_allowance','manpower_incentive_allowance'):
                node=parent.xpath("./field[@name='%s']" % name)[0]
                self.assertIsNone(node.get('invisible'))
                self.assertEqual(node.get('readonly'),'not manpower_breakdown_enabled')
            row=parent.xpath("./div[@name='l10n_sa_other_allowances']")[0]
            self.assertIn('manpower_payroll_amount_row',row.get('class'))
