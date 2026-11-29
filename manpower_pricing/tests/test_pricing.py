from decimal import Decimal
import json
from datetime import timedelta

from odoo import Command, fields
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError, ValidationError
from ..engine import calculate, money
from ..models.pricing import RATE_DEFAULTS


@tagged('post_install', '-at_install', 'manpower_pricing_phase1')
class TestPricing(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sar = cls.env.ref('base.SAR')
        cls.company = cls.env['res.company'].create({'name': 'Pricing Test SAR', 'currency_id': cls.sar.id,
            'country_id': cls.env.ref('base.sa').id, 'account_fiscal_country_id': cls.env.ref('base.sa').id})
        cls.company2 = cls.env['res.company'].create({'name': 'Pricing Other SAR', 'currency_id': cls.sar.id,
            'country_id': cls.env.ref('base.sa').id, 'account_fiscal_country_id': cls.env.ref('base.sa').id})
        cls.manager = cls.env['res.users'].create({'name': 'Pricing Manager', 'login': 'pricing_phase1_manager',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set(cls.env.ref('manpower_pricing.group_manager').ids)]})
        cls.tester = cls.env['res.users'].create({'name': 'Pricing Tester', 'login': 'pricing_phase1_tester',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set(cls.env.ref('manpower_pricing.group_tester').ids)]})
        cls.outsider = cls.env['res.users'].create({'name': 'Unrelated User', 'login': 'pricing_phase1_outsider',
            'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
            'group_ids': [Command.set(cls.env.ref('base.group_user').ids)]})
        tax_group = cls.env['account.tax.group'].create({'name': 'Test VAT', 'company_id': cls.company.id})
        cls.tax = cls.env['account.tax'].create({'name': 'Test VAT 15', 'amount': 15, 'amount_type': 'percent',
            'tax_group_id': tax_group.id, 'country_id': cls.env.ref('base.sa').id,
            'type_tax_use': 'sale', 'company_id': cls.company.id})
        cls.india = cls.env.ref('base.in')
        cls.ph = cls.env.ref('base.ph')
        cls.profession = cls.env['manpower.pricing.profession'].create({'name': 'Technician', 'company_id': cls.company.id})
        cls.labor = cls.env['manpower.pricing.profession'].create({'name': 'General Laborer', 'general_labor': True, 'company_id': cls.company.id})
        cls.rate = cls.env['manpower.pricing.rate'].with_user(cls.manager).create({'company_id': cls.company.id})
        cls.rate.action_load_reference_countries()
        cls.rate.action_freeze()

    def sheet(self, **vals):
        return self.env['manpower.pricing.worksheet'].with_user(self.tester).create(dict(
            company_id=self.company.id, rate_id=self.rate.id, tax_id=self.tax.id,
            profession_id=self.profession.id, country_id=self.india.id, **vals))

    def engine(self, **updates):
        inputs=dict(request_type='normal',quantity=1,months=24,gross=1000,basic=800,housing=0,
                    profit=10,discount=0,leave_days=21,ticket_total=2500,recruitment_total=0,manual_unit=0)
        inputs.update(updates)
        return calculate(inputs, RATE_DEFAULTS)

    def test_base_rounding(self):
        result=self.engine()
        self.assertEqual(result['exempt'], Decimal('1149.50'))
        self.assertEqual(result['operating'], Decimal('227.00'))
        self.assertEqual(result['profit_base'], Decimal('2376.50'))
        self.assertEqual(result['markup'], Decimal('237.65'))
        self.assertEqual(result['raw_unit'], Decimal('2614.15'))
        self.assertEqual(result['unit'], Decimal('2615.00'))
        self.assertEqual(money('1.005'),Decimal('1.01'))

    def test_om(self):
        sheet=self.sheet(gross_input=1500,request_type='om',quantity=5,saudization=True)
        sheet.action_calculate()
        self.assertEqual(sheet.unit_price,4631)
        self.assertEqual(sheet.monthly_inclusive,26628.25)
        self.assertNotIn('saudization',sheet.last_run_id.component_ids.mapped('code'))

    def test_transfer(self):
        result=self.engine(request_type='transfer',gross=1200,basic=1000,recruitment_total=4500)
        self.assertEqual(result['unit'],Decimal('2746'))
        self.assertEqual([r['effective'] for r in result['components'] if r['code'] in ('ticket','recruitment')],[0,0])

    def test_lump_exact_price_and_tax(self):
        sheet=self.sheet(request_type='lump',gross_input=1800,manual_unit=3500,quantity=2)
        sheet.action_calculate()
        self.assertEqual(sheet.monthly_total,7000)
        self.assertEqual(sheet.monthly_inclusive,8050)
        sheet.manual_unit=3500.25
        sheet.action_calculate()
        self.assertEqual(sheet.unit_price,3500.25)
        self.assertEqual(sheet.last_run_id.ceiling_adjustment,0)
        sheet.quantity=1
        sheet.action_calculate()
        self.assertEqual(sheet.last_run_id.contract_inclusive,96606.90)

    def test_fixed_divisors(self):
        first,second=self.engine(months=12),self.engine(months=24)
        self.assertEqual(first['components'],second['components'])
        self.assertEqual(first['contract']*2,second['contract'])

    def test_responsibility_exclusions(self):
        for code in ('eos','vacation','ticket','recruitment'):
            result=self.engine(recruitment_total=4500,**{'client_'+code:True})
            row=next(r for r in result['components'] if r['code']==code)
            self.assertEqual(row['effective'],0)
            self.assertGreater(row['system'],0)
            self.assertEqual(row['exclusion'],'client')

    def test_driving_boundary(self):
        for salary,expected in [(1200,'339.58'),(1200.01,'54.20')]:
            result=self.engine(gross=salary,basic=salary-200,driving=True)
            self.assertEqual(next(r['effective'] for r in result['components'] if r['code']=='driving'),Decimal(expected))

    def test_salary_food_manual_and_reset(self):
        sheet=self.sheet()
        self.assertEqual((sheet.gross,sheet.food,sheet.basic),(1000,200,800))
        sheet.country_id=self.ph
        self.assertEqual((sheet.food,sheet.basic),(300,700))
        sheet.write({'salary_mode':'manual','basic_input':1400,'food_input':300,'housing':300})
        sheet.country_id=self.india
        self.assertEqual((sheet.gross,sheet.basic,sheet.food),(2000,1400,300))
        sheet.gross_input=9999
        self.assertEqual(sheet.gross,2000)
        sheet.action_reset_salary()
        self.assertEqual((sheet.gross,sheet.food,sheet.basic),(2000,200,1500))

    def test_salary_cap_and_exception(self):
        sheet=self.sheet()
        sheet.profession_id=self.labor
        with self.assertRaises(UserError):sheet.action_calculate()
        sheet.gross_input=800
        sheet.action_calculate()
        self.assertEqual(sheet.last_run_id.effective_salary,1000)
        self.assertEqual(sheet.gross,800)
        sheet.gross_input=1000
        self.tester.group_ids |= self.env.ref('manpower_pricing.group_adjustment')
        sheet.action_calculate()

    def test_invalid_inputs(self):
        for values in ({'quantity':0},{'months':0},{'gross_input':100},{'housing':-1},{'leave_days':366}):
            sheet=self.sheet(**values)
            with self.assertRaises(UserError):sheet.action_calculate()
        with self.assertRaises(ValueError):self.engine(quantity=1.5)
        with self.assertRaises(ValueError):self.engine(discount=101)

    def test_missing_fee_and_tier_information(self):
        sheet=self.sheet()
        sheet.action_calculate()
        self.assertIn('0.00 SAR',sheet.warnings)
        price=sheet.unit_price
        sheet.insurance_tier='vip'
        sheet.action_calculate()
        self.assertEqual(sheet.unit_price,price)
        sheet.client_recruitment=True
        sheet.action_calculate()
        self.assertNotIn('Missing Country',sheet.warnings)

    def test_saved_snapshot_and_invalidation(self):
        sheet=self.sheet()
        sheet.action_calculate()
        old=sheet.last_run_id
        payload=old.snapshot
        sheet.gross_input=1500
        self.assertEqual(sheet.state,'draft')
        self.assertFalse(sheet.last_run_id)
        self.assertEqual(sheet.unit_price,0)
        sheet.action_calculate()
        self.assertEqual(len(sheet.run_ids),2)
        self.assertEqual(old.snapshot,payload)
        self.assertEqual(json.loads(payload)['inputs']['gross'],1000)
        with self.assertRaises(AccessError):old.write({'unit_price':1})
        with self.assertRaises(AccessError):old.component_ids[:1].write({'effective_amount':1})
        with self.assertRaises(AccessError):old.unlink()
        with self.assertRaises(UserError):sheet.unlink()

    def test_frozen_rates_and_country_guard(self):
        with self.assertRaises(UserError):self.rate.write({'overhead':0})
        with self.assertRaises(UserError):self.rate.unlink()
        with self.assertRaises(UserError):self.rate.country_ids[:1].write({'recruitment_total':1})
        with self.assertRaises(UserError):self.rate.country_ids[:1].unlink()
        with self.assertRaises(UserError):self.env['manpower.pricing.country'].with_user(self.manager).create({
            'rate_id':self.rate.id,'country_id':self.india.id})

    def test_tester_cannot_change_commercial_values(self):
        sheet=self.sheet()
        with self.assertRaises(AccessError):sheet.profit=20
        with self.assertRaises(AccessError):sheet.discount=2
        with self.assertRaises(AccessError):self.sheet(profit=20)
        with self.assertRaises(AccessError):self.env['manpower.pricing.worksheet'].with_user(self.tester).with_context(default_profit=50).create({
            'name':'bad defaults','company_id':self.company.id,'rate_id':self.rate.id,
            'tax_id':self.tax.id,'profession_id':self.profession.id,'country_id':self.india.id})
        with self.assertRaises(AccessError):self.rate.with_user(self.tester).write({'name':'forged'})

    def test_result_forgery(self):
        sheet=self.sheet()
        with self.assertRaises(AccessError):sheet.write({'state':'calculated'})
        with self.assertRaises(AccessError):self.env['manpower.pricing.run'].with_user(self.tester).create({'name':'forged'})
        with self.assertRaises(AccessError):self.env['manpower.pricing.component'].with_user(self.tester).with_context(_pricing_token='fake').create({'code':'salary'})

    def test_negative_markup_warning_no_approval_action(self):
        sheet=self.sheet().with_user(self.manager)
        sheet.discount=20
        sheet.action_calculate()
        self.assertTrue(sheet.last_run_id.requires_approval)
        self.assertIn('cannot approve',sheet.warnings)

    def test_date_and_tax_validation(self):
        sheet=self.sheet(calculation_date=fields.Date.today()-timedelta(days=1))
        with self.assertRaises(UserError):sheet.action_calculate()
        sheet.calculation_date=fields.Date.today()
        self.tax.amount=5
        with self.assertRaises(UserError):sheet.action_calculate()

    def test_company_and_unrelated_user(self):
        sheet=self.sheet()
        with self.assertRaises(AccessError):sheet.with_user(self.outsider).read(['name'])
        other=self.env['manpower.pricing.rate'].sudo().create({'company_id':self.company2.id})
        with self.assertRaises(AccessError):other.with_user(self.tester).read(['name'])
        with self.assertRaises(UserError):
            sheet.rate_id=other

    def test_arabic_labels_and_messages(self):
        labels=self.env['manpower.pricing.worksheet'].with_context(lang='ar_001').fields_get(['quantity','gross_input'])
        self.assertEqual(labels['quantity']['string'],'عدد العمال')
        sheet=self.sheet().with_context(lang='ar_001')
        sheet.action_calculate()
        self.assertIn('للاختبار الداخلي',sheet.warnings)

    def test_no_forged_salary_or_linked_company(self):
        sheet=self.sheet()
        with self.assertRaises(AccessError):sheet.write({'gross':1})
        with self.assertRaises(AccessError):self.sheet(gross=1)
        with self.assertRaises(AccessError):self.rate.country_ids[:1].write({'company_id':self.company2.id})

    def test_pakistan_not_capped(self):
        sheet=self.sheet()
        sheet.write({'profession_id':self.labor.id,'country_id':self.env.ref('base.pk').id})
        sheet.action_calculate()
        self.assertEqual(sheet.gross,1000)

    def test_reference_loader_idempotent(self):
        rate=self.env['manpower.pricing.rate'].with_user(self.manager).create({'company_id':self.company.id})
        rate.action_load_reference_countries();rate.action_load_reference_countries()
        self.assertEqual(len(rate.country_ids),11)

    def test_all_14_approved_workbook_cases(self):
        from pathlib import Path
        cases = json.loads(Path(__file__).with_name('approved_cases.json').read_text())
        for case in cases:
            with self.subTest(case=case['name']):
                vals = dict(case['values'], company_id=self.company.id, rate_id=self.rate.id,
                            tax_id=self.tax.id, profession_id=self.profession.id,
                            country_id=self.env.ref('base.'+case['country']).id)
                sheet = self.env['manpower.pricing.worksheet'].with_user(self.manager).create(vals)
                sheet.action_calculate()
                for key, expected in case['expected'].items():
                    self.assertAlmostEqual(sheet.last_run_id[key], expected, places=2, msg=case['name']+' '+key)

    def test_fee_adjustment_security_and_history(self):
        sheet = self.sheet()
        with self.assertRaises(AccessError):sheet.write({'fee_adjustment':150, 'adjustment_reason':'test'})
        with self.assertRaises(AccessError):self.sheet(fee_adjustment=150, adjustment_reason='test')
        with self.assertRaises(AccessError):sheet.write({'adjustment_user_id':self.manager.id})
        manager_sheet = sheet.with_user(self.manager)
        with self.assertRaises(UserError):manager_sheet.fee_adjustment=150
        manager_sheet.write({'fee_adjustment':150,'adjustment_reason':'Approved adjustment'})
        manager_sheet.action_calculate()
        old = manager_sheet.last_run_id
        self.assertEqual(manager_sheet.adjustment_user_id, self.manager)
        self.assertEqual(json.loads(old.snapshot)['fee_adjustment_audit']['amount'],150)
        manager_sheet.write({'fee_adjustment':0,'adjustment_reason':'Removed adjustment'})
        manager_sheet.action_calculate()
        self.assertEqual(json.loads(old.snapshot)['fee_adjustment_audit']['amount'],150)
        self.assertLess(manager_sheet.unit_price,old.unit_price)

    def test_automatic_manual_salary(self):
        sheet=self.sheet()
        sheet.housing=100
        self.assertEqual(sheet.salary_mode,'manual')
        self.assertEqual((sheet.basic,sheet.food,sheet.gross),(800,200,1100))
        sheet.country_id=self.ph
        self.assertEqual(sheet.food,200)
        sheet.action_reset_salary()
        self.assertEqual(sheet.salary_mode,'gross')
        self.assertEqual((sheet.gross,sheet.food,sheet.basic),(1100,300,700))

    def test_salary_form_onchanges(self):
        from odoo.tests import Form
        sheet=self.sheet()
        with Form(sheet) as form:
            form.gross_input=1500
            self.assertEqual(form.salary_mode,'gross')
            self.assertEqual(form.basic_input,1300)
        self.assertEqual(sheet.salary_mode,'gross')
        with Form(sheet) as form:
            form.basic_input=1400
            self.assertEqual(form.salary_mode,'manual')
            self.assertEqual(form.gross,1600)
        self.assertEqual(sheet.salary_mode,'manual')
        with Form(self.env['manpower.pricing.worksheet'].with_user(self.tester)) as form:
            form.company_id=self.company
            form.rate_id=self.rate
            form.profession_id=self.profession
            form.country_id=self.india
            form.tax_id=self.tax
            form.gross_input=1500
            self.assertEqual(form.salary_mode,'gross')
        self.assertEqual(form.record.salary_mode,'gross')

    def test_user_views(self):
        for model,key in [('worksheet','worksheet_form'),('run','run_form'),('rate','rate_form')]:
            view=self.env.ref('manpower_pricing.'+key)
            arch=self.env['manpower.pricing.'+model].with_user(self.tester).get_view(view.id,'form')['arch']
            self.assertIn('<form',arch)
