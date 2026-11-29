from datetime import date
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestLifecycle(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({'country_id': cls.env.ref('base.sa').id, 'currency_id': cls.env.ref('base.SAR').id})
        cls.env.user.group_ids |= cls.env.ref('hr_payroll.group_hr_payroll_manager')
        cls.env.user.group_ids |= cls.env.ref('hr.group_hr_user') | cls.env.ref('manpower_recruitment.manpower_recruitment_group_user')
        cls.visa = cls.env['manpower.main.visa'].create({
            'visa_number': 'LIFECYCLE', 'issue_date': '2024-02-29',
        })
        cls.allocation = cls.env['manpower.visa.allocation'].create({
            'main_visa_id': cls.visa.id, 'nationality_id': cls.env.ref('base.in').id,
            'job_title': 'Cleaner', 'origin': 'Mumbai', 'worker_count': 2,
        })

    def worker(self, passport='LIFE001', **vals):
        return self.env['manpower.incoming.worker'].create({
            'name': 'Lifecycle Worker', 'passport_number': passport,
            'nationality_id': self.env.ref('base.in').id, 'main_visa_id': self.visa.id,
            'allocation_id': self.allocation.id, **vals,
        })

    def test_gregorian_expiry_override_and_change(self):
        self.assertEqual(self.visa.expiry_date, date(2026, 2, 28))
        self.visa.expiry_date = date(2027, 3, 1)
        self.assertEqual(self.visa.expiry_date, date(2027, 3, 1))
        self.visa.issue_date = date(2025, 3, 1)
        self.assertEqual(self.visa.expiry_date, date(2027, 3, 1))
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.visa.expiry_date = date(2020, 1, 1)

    def test_form_expiry_onchange(self):
        with Form(self.visa) as form:
            form.issue_date = date(2026, 1, 1)
            self.assertEqual(form.expiry_date, date(2028, 1, 1))
            form.expiry_date = date(2029, 1, 1)
        self.assertEqual(self.visa.expiry_date, date(2029, 1, 1))

    def test_individual_ninety_days(self):
        worker = self.worker(visa_date='2026-01-01')
        self.assertEqual(worker.individual_visa_expiry_date, date(2026, 4, 1))
        worker.visa_date = False
        self.assertFalse(worker.individual_visa_expiry_date)

    def test_status_and_daily_expiry(self):
        with patch.object(fields.Date, 'context_today', return_value=date(2026, 2, 28)):
            self.visa._cron_refresh_visa_states()
            self.assertEqual(self.visa.visa_state, 'active')
        with patch.object(fields.Date, 'context_today', return_value=date(2026, 3, 1)):
            self.visa._cron_refresh_visa_states()
            self.assertEqual(self.visa.visa_state, 'expired')
        self.worker(individual_visa_number='LIFE-V1')
        second = self.worker('LIFE002')
        self.assertNotEqual(self.visa.visa_state, 'completed')
        second.individual_visa_number = 'LIFE-V2'
        self.assertEqual(self.visa.visa_state, 'completed')
        self.assertEqual(self.visa.issued_visa_count, 2)
        second.active = False
        self.visa._cron_refresh_visa_states()
        self.assertEqual(self.visa.visa_state, 'completed')
        self.visa.action_cancel_visa()
        self.assertEqual(self.visa.visa_state, 'cancelled')
        self.visa.action_restore_visa()
        self.assertEqual(self.visa.visa_state, 'completed')
        second.status = 'visa_cancelled'
        self.assertEqual(self.visa.visa_state, 'expired')

    def test_arrival_contract_employee_and_repeat(self):
        worker = self.worker(arrival_date='2026-09-06')
        worker.action_confirm_arrival()
        self.assertFalse(worker.employee_id)
        with self.assertRaises(UserError):
            worker.action_confirm_contract()
        worker.write({'contract_duration_years': 2, 'basic_salary': 1500,
                      'food_allowance': 300, 'housing_allowance': 400,
                      'transportation_allowance': 100, 'project_allowance': 50,
                      'incentive_allowance': 75, 'other_allowance': 25})
        self.assertEqual(worker.total_monthly_package, 2450)
        self.assertEqual(worker.contract_currency_id.name, 'SAR')
        self.assertEqual(worker.contract_start_date, date(2026, 9, 6))
        self.assertEqual(worker.contract_end_date, date(2028, 9, 5))
        worker.action_confirm_contract()
        employee = worker.employee_id
        self.assertTrue(employee)
        self.assertTrue(worker.contract_confirmed)
        worker.action_confirm_contract()
        self.assertEqual(worker.employee_id, employee)
        worker.action_confirm_arrival()
        self.assertEqual(worker.employee_id, employee)
        with self.assertRaises(UserError):
            worker.basic_salary = 2000

    def test_contract_guards(self):
        worker = self.worker(contract_duration_years=2, basic_salary=1500)
        with self.assertRaises(UserError):
            worker.action_confirm_contract()
        with self.assertRaises(AccessError):
            worker.contract_confirmed = True
        with self.assertRaises(ValidationError), self.cr.savepoint():
            worker.food_allowance = -1
        with self.assertRaises(UserError):
            worker.employee_id = self.env['hr.employee'].create({'name': 'Unapproved'})

    def test_existing_employee_preserved(self):
        worker = self.worker(arrival_date='2026-09-06')
        employee = self.env['hr.employee'].create({'name': worker.name, 'passport_id': worker.passport_number})
        # Simulate a pre-upgrade link; normal RPC cannot assign employees directly.
        self.env.cr.execute('UPDATE manpower_incoming_worker SET employee_id=%s WHERE id=%s', [employee.id, worker.id])
        worker.invalidate_recordset()
        worker.action_confirm_arrival()
        worker.write({'contract_duration_years': 1, 'basic_salary': 1000})
        worker.action_confirm_contract()
        self.assertEqual(worker.employee_id, employee)

    def test_duplicate_employee_guard(self):
        worker = self.worker(arrival_date='2026-09-06', contract_duration_years=1, basic_salary=1000)
        worker.action_confirm_arrival()
        self.env['hr.employee'].create({'name': worker.name, 'passport_id': worker.passport_number})
        with self.assertRaises(UserError):
            worker.action_confirm_contract()

    def test_recruitment_user_cannot_approve_contract(self):
        user = self.env['res.users'].create({
            'name': 'Recruitment Manager Without HR', 'login': 'recruitment_lifecycle_test',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('manpower_recruitment.manpower_recruitment_group_manager').id])],
        })
        worker = self.env['manpower.incoming.worker'].with_user(user).create({
            'name': 'Recruitment Worker', 'passport_number': 'LIFE-NOHR',
            'nationality_id': self.env.ref('base.in').id, 'main_visa_id': self.visa.id,
            'allocation_id': self.allocation.id,
        })
        with self.assertRaises(AccessError):
            worker.action_confirm_contract()
        with self.assertRaises(AccessError):
            worker.write({'basic_salary': 1000})

    def test_arabic_contract_fields(self):
        self.env['res.lang']._activate_lang('ar_001')
        self.env.ref('base.module_manpower_recruitment')._update_translations(filter_lang='ar_001', overwrite=True)
        labels = self.env['manpower.incoming.worker'].with_context(lang='ar_001').fields_get()
        self.assertEqual(labels['basic_salary']['string'], 'الراتب الأساسي')
        self.assertEqual(labels['contract_duration_years']['string'], 'مدة العقد (بالسنوات)')
