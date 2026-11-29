from datetime import date
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import ValidationError
from odoo.tests import Form


@tagged('post_install', '-at_install')
class TestAllocations(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.visa = cls.env['manpower.main.visa'].create({'visa_number': 'ALLOCATION-TEST'})
        cls.india = cls.env.ref('base.in')
        cls.nepal = cls.env.ref('base.np')
        cls.a = cls.env['manpower.visa.allocation'].create({
            'main_visa_id': cls.visa.id, 'nationality_id': cls.india.id,
            'job_title': 'عامل', 'origin': 'مومباي', 'worker_count': 1,
        })
        cls.b = cls.env['manpower.visa.allocation'].create({
            'main_visa_id': cls.visa.id, 'nationality_id': cls.nepal.id,
            'job_title': 'عامل', 'origin': 'كتمندو', 'worker_count': 2,
        })

    def worker(self, passport, country=None, allocation=None):
        return self.env['manpower.incoming.worker'].create({
            'name': 'Allocation worker', 'passport_number': passport,
            'nationality_id': (country or self.india).id, 'main_visa_id': self.visa.id,
            'allocation_id': (allocation or self.a).id,
        })

    def test_totals(self):
        self.assertEqual(self.visa.allocated_worker_count, 3)
        self.worker('00123456')
        self.assertEqual(self.a.remaining_count, 0)
        self.assertEqual(self.b.remaining_count, 2)
        self.assertEqual(self.visa.remaining_worker_count, 2)

    def test_country_guard(self):
        with self.assertRaises(ValidationError):
            self.worker('00123456', country=self.nepal)

    def test_new_worker_requires_allocation(self):
        with self.assertRaises(ValidationError):
            self.env['manpower.incoming.worker'].create({
                'name': 'Missing allocation', 'passport_number': 'NOALLOC100',
                'nationality_id': self.india.id, 'main_visa_id': self.visa.id,
            })

    def test_capacity_guard(self):
        self.worker('00123456')
        with self.assertRaises(ValidationError):
            self.worker('00123457')

    def test_review_invalidated(self):
        self.visa.action_confirm_allocations()
        self.assertTrue(self.visa.allocations_reviewed)
        self.b.worker_count = 3
        self.assertFalse(self.visa.allocations_reviewed)

    def test_hijri_input(self):
        self.visa.write({'issue_date_hijri': '١٤٤٥/١٠/٠١'})
        self.assertEqual(self.visa.issue_date, date(2024, 4, 10))
        self.assertEqual(self.visa.issue_date_hijri, '1445/10/01')

    def test_gregorian_input(self):
        self.visa.issue_date = date(2024, 4, 10)
        self.assertEqual(self.visa.issue_date_hijri, '1445/10/01')

    def test_conflicting_dates_rejected(self):
        with self.assertRaises(ValidationError):
            self.visa.write({'issue_date_hijri': '1445/10/01', 'issue_date': '2024-04-11'})

    def test_invalid_hijri(self):
        with self.assertRaises(ValidationError):
            self.visa.write({'issue_date_hijri': '1445/13/01'})

    def test_form_date_roundtrip(self):
        with Form(self.visa) as form:
            form.issue_date_hijri = '1445/10/01'
        self.assertEqual(self.visa.issue_date, date(2024, 4, 10))
        with Form(self.visa) as form:
            form.issue_date = date(2024, 4, 11)
        self.assertEqual(self.visa.issue_date_hijri, '1445/10/02')

    def test_arabic_form(self):
        self.env['res.lang']._activate_lang('ar_001')
        module = self.env['ir.module.module'].search([('name', '=', 'manpower_recruitment')])
        module._update_translations(filter_lang='ar_001', overwrite=True)
        from lxml import etree
        result = self.visa.with_context(lang='ar_001').get_view(
            view_id=self.env.ref('manpower_recruitment.manpower_main_visa_view_form').id, view_type='form')
        arch = etree.fromstring(result['arch'])
        self.assertFalse(arch.xpath('//sheet/group//field[@name="agency_id"]'))
        self.assertEqual(arch.xpath('//button[@name="action_confirm_allocations"]')[0].get('string'), 'تأكيد بنود التأشيرة')
        label = self.visa.with_context(lang='ar_001').fields_get(['issue_date_hijri'])['issue_date_hijri']['string']
        self.assertEqual(label, 'تاريخ إصدار التأشيرة (هجري)')

    def test_mofa_country_allocation(self):
        batch = self.env['manpower.mofa.import'].create({'pdf_file': 'dGVzdA==', 'main_visa_id': self.visa.id, 'state': 'parsed'})
        line = self.env['manpower.mofa.import.line'].create({
            'import_id': batch.id, 'worker_name': 'TEST', 'passport_number': '00123456',
            'individual_visa_number': '2520001234', 'visa_date': '2024-04-10',
            'nationality_text': 'نيبال', 'source_job_title': 'عامل', 'source_origin': 'كتمندو',
        })
        batch.action_match_allocations()
        self.assertEqual(line.nationality_id, self.nepal)
        self.assertEqual(line.allocation_id, self.b)
        self.assertEqual(line._validated_allocation(), self.b)

    def test_legacy_migration(self):
        import runpy
        from pathlib import Path
        legacy = self.env['manpower.main.visa'].create({
            'visa_number': 'LEGACY-TEST', 'nationality_id': self.india.id,
            'job_title': 'Cleaner', 'destination': 'Mumbai', 'gender': 'male',
            'worker_count': 5,
        })
        worker = self.env['manpower.incoming.worker'].create({
            'name': 'Legacy worker', 'passport_number': 'LEGACY100', 'main_visa_id': legacy.id,
            'nationality_id': self.india.id, 'job_title': 'Cleaner', 'status': 'no_show',
        })
        migrate = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'migrations/19.0.3.1.0/post-migrate.py'))['migrate']
        migrate(self.env.cr, '19.0.3.0.1')
        self.assertEqual(legacy.allocated_worker_count, 5)
        self.assertEqual(worker.allocation_id, legacy.allocation_ids)
        self.assertEqual(worker.status, 'no_show')
        self.assertFalse(legacy.allocations_reviewed)
        migrate(self.env.cr, '19.0.3.0.1')
        self.assertEqual(len(legacy.allocation_ids), 1)
