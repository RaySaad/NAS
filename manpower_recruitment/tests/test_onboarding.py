from datetime import timedelta
from odoo import fields
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError


@tagged('post_install', '-at_install')
class TestOnboarding(TransactionCase):
    def employees(self, count=1):
        return self.env['hr.employee'].create([{'name': 'Onboarding %s' % i,
            'manpower_recruitment_status': 'new'} for i in range(count)])

    def batch(self, employees, **vals):
        return self.env['manpower.onboarding.batch'].create({'employee_ids': [(6, 0, employees.ids)],
            'kind': 'medical', **vals})

    def test_initialize_seven_once(self):
        employees = self.employees(2)
        self.assertEqual(len(employees.onboarding_ids), 14)
        employees.action_start_onboarding()
        self.assertEqual(len(employees.onboarding_ids), 14)

    def test_bulk_ten_completion_and_repeat(self):
        employees = self.employees(10)
        batch = self.batch(employees, notes='Clinic batch', evidence='dGVzdA==', evidence_name='proof.txt')
        batch.action_apply()
        tasks = employees.onboarding_ids.filtered(lambda a: a.kind == 'medical')
        self.assertEqual(len(tasks.filtered(lambda a: a.state == 'done')), 10)
        self.assertTrue(all(e.onboarding_done == 1 for e in employees))
        self.assertEqual(tasks.batch_id, batch)
        self.assertTrue(all(e.manpower_recruitment_status == 'new' for e in employees))
        batch.action_apply()
        second = self.batch(employees, notes='Do not overwrite')
        second.action_apply()
        self.assertEqual(tasks.batch_id, batch)
        self.assertEqual(set(tasks.mapped('notes')), {'Clinic batch'})
        self.assertIn('10', second.result)
        with self.assertRaises(UserError): batch.notes='Changed'
        batch.message_post(body='Additional follow-up is allowed')

    def test_override_keeps_pending_and_audit(self):
        employee = self.employees()
        batch = self.batch(employee, operation='ready', notes='Completed offline; paperwork pending')
        batch.action_apply()
        self.assertEqual(employee.manpower_recruitment_status, 'ready')
        self.assertEqual(employee.onboarding_ready_by, self.env.user)
        self.assertEqual(employee.onboarding_done, 0)
        self.assertIn('Medical Checkup', batch.result)
        self.batch(employee).action_apply()
        self.assertEqual(employee.onboarding_done, 1)
        self.assertEqual(employee.manpower_recruitment_status, 'ready')

    def test_reason_required_before_override(self):
        employee = self.employees()
        with self.assertRaises(UserError): self.batch(employee, operation='ready', notes='  ').action_apply()
        self.assertEqual(employee.manpower_recruitment_status, 'new')

    def test_all_done_still_needs_hr_approval(self):
        employee = self.employees()
        for task in employee.onboarding_ids:
            self.batch(employee, kind=task.kind).action_apply()
        self.assertEqual(employee.onboarding_done, 7)
        self.assertEqual(employee.manpower_recruitment_status, 'new')
        self.batch(employee, operation='ready').action_apply()
        self.assertEqual(employee.manpower_recruitment_status, 'ready')

    def test_audit_and_status_cannot_be_forged(self):
        employee = self.employees()
        with self.assertRaises(AccessError): employee.manpower_recruitment_status='ready'
        with self.assertRaises(AccessError): employee.onboarding_ids[0].state='done'
        with self.assertRaises(AccessError): self.batch(employee, state='applied')
        with self.assertRaises(AccessError): employee.onboarding_ready_reason='Forged'

    def test_future_date_and_archived_rejected(self):
        employee = self.employees()
        with self.assertRaises(UserError): self.batch(employee, completion_date=fields.Date.today()+timedelta(days=1)).action_apply()
        employee.active=False
        with self.assertRaises(UserError): self.batch(employee).action_apply()

    def test_non_hr_access_denied(self):
        user=self.env['res.users'].create({'name':'Non HR','login':'non_hr_onboarding',
            'group_ids':[(6,0,[self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError): self.employees().with_user(user).action_bulk_onboarding()
        with self.assertRaises(AccessError): self.env['manpower.onboarding.batch'].with_user(user).create({'name':'Forbidden'})

    def test_hr_officer_can_apply(self):
        user=self.env['res.users'].create({'name':'HR Onboarding','login':'hr_onboarding',
            'group_ids':[(6,0,[self.env.ref('hr.group_hr_user').id])]})
        employee=self.employees()
        batch=self.batch(employee).with_user(user)
        batch.action_apply()
        self.assertEqual(employee.onboarding_ids.filtered(lambda a:a.kind=='medical').completed_by,user)

    def test_cross_company_batch_rejected(self):
        employee=self.employees()
        company=self.env['res.company'].create({'name':'Other onboarding company'})
        with self.assertRaises(UserError): self.batch(employee,company_id=company.id).action_apply()
