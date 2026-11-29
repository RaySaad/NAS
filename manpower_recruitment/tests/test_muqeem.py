import base64
from io import BytesIO

from openpyxl import Workbook
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError

from ..models.muqeem_parser import HEADERS


@tagged('post_install', '-at_install')
class TestMuqeem(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({'country_id': cls.env.ref('base.sa').id, 'currency_id': cls.env.ref('base.SAR').id})
        cls.env.user.group_ids |= cls.env.ref('hr_payroll.group_hr_payroll_manager')
        cls.env.user.group_ids |= cls.env.ref('hr.group_hr_user') | cls.env.ref('manpower_recruitment.manpower_recruitment_group_user')
        cls.country = cls.env.ref('base.bd')
        cls.visa = cls.env['manpower.main.visa'].create({
            'visa_number': 'MUQEEM-TEST', 'nationality_id': cls.country.id,
            'job_title': 'Cleaner', 'worker_count': 10, 'gender': 'female',
            'destination': 'Riyadh',
        })

    def worker(self, **extra):
        return self.env['manpower.incoming.worker'].create({
            'name': 'TEST WORKER', 'passport_number': 'TEST100',
            'nationality_id': self.country.id, 'main_visa_id': self.visa.id,
            'job_title': 'Cleaner', **extra,
        })

    def batch(self, **extra):
        row = dict.fromkeys(HEADERS.values(), '')
        row.update(name='TEST WORKER', passport_number='TEST100', nationality='بنجلاديش',
                   gender='أنثى', border_number='3638700001', arrival_date='2026-09-06')
        row.update(extra)
        book = Workbook()
        book.active.append(list(HEADERS))
        book.active.append([row[key] for key in HEADERS.values()])
        output = BytesIO()
        book.save(output)
        batch = self.env['manpower.muqeem.import'].create({
            'file_name': 'test.xlsx', 'file_data': base64.b64encode(output.getvalue()),
        })
        batch.action_analyze()
        return batch

    def test_preview_does_not_change_worker(self):
        worker = self.worker()
        batch = self.batch()
        self.assertEqual(batch.line_ids.result, 'matched')
        self.assertEqual(worker.status, 'pending_arrival')
        self.assertFalse(worker.employee_id)

    def test_confirm_and_repeat(self):
        worker = self.worker()
        batch = self.batch()
        batch.action_confirm()
        self.assertFalse(worker.employee_id)
        worker.write({'contract_duration_years': 2, 'basic_salary': 1500})
        worker.action_confirm_contract()
        employee = worker.employee_id
        self.assertEqual(worker.status, 'arrived')
        self.assertEqual(employee.manpower_recruitment_status, 'new')
        self.assertEqual(worker.job_title, 'Cleaner')
        second = self.batch()
        second.action_confirm()
        self.assertEqual(worker.employee_id, employee)
        self.assertTrue(second.line_ids.applied)
        self.assertEqual(second.line_ids.result, 'arrived')

    def test_manual_arrival_then_import(self):
        worker = self.worker()
        worker.action_confirm_arrival()
        self.assertFalse(worker.employee_id)
        worker.write({'contract_duration_years': 2, 'basic_salary': 1500})
        worker.action_confirm_contract()
        employee = worker.employee_id
        user = worker.arrival_confirmed_by_id
        batch = self.batch()
        batch.action_confirm()
        self.assertEqual(worker.employee_id, employee)
        self.assertEqual(worker.arrival_confirmed_by_id, user)
        self.assertEqual(employee.manpower_border_number, '3638700001')

    def test_unmatched(self):
        batch = self.batch()
        batch.action_confirm()
        self.assertEqual(batch.state, 'review')
        self.assertEqual(batch.line_ids.result, 'unmatched')
        self.assertFalse(batch.line_ids.applied)

    def test_nationality_conflict(self):
        worker = self.worker()
        batch = self.batch(nationality='الهند')
        batch.action_confirm()
        self.assertEqual(batch.line_ids.result, 'conflict')
        self.assertFalse(worker.employee_id)

    def test_name_warning_preserves_name(self):
        worker = self.worker()
        batch = self.batch(name='OTHER NAME')
        self.assertTrue(batch.line_ids.warning)
        batch.action_confirm()
        self.assertEqual(worker.name, 'TEST WORKER')

    def test_stale_preview_requires_review(self):
        worker = self.worker()
        batch = self.batch()
        worker.action_confirm_arrival()
        batch.action_confirm()
        self.assertFalse(batch.line_ids.applied)
        self.assertEqual(batch.state, 'preview')
        batch.action_confirm()
        self.assertTrue(batch.line_ids.applied)

    def test_cancelled_worker(self):
        worker = self.worker(status='cancelled')
        batch = self.batch()
        self.assertEqual(batch.line_ids.result, 'conflict')
        with self.assertRaises(UserError):
            worker.action_confirm_arrival()

    def test_audit_tampering_blocked(self):
        self.worker()
        batch = self.batch()
        with self.assertRaises(UserError):
            batch.write({'state': 'processed'})
        with self.assertRaises(AccessError):
            batch.line_ids.write({'applied': True})
        with self.assertRaises(UserError):
            batch.write({'file_name': 'replacement.xlsx'})
