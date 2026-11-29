from datetime import timedelta
import base64
import os
from pathlib import Path
from odoo import fields, Command
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError, ValidationError


@tagged('post_install', '-at_install', 'manpower_build')
class TestOperations(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('hr.group_hr_manager')
        cls.employee = cls.env['hr.employee'].create({'name': 'Reception Test Worker', 'employee_type': 'worker',
                                                     'manpower_recruitment_status': 'new'})
        cls.today = fields.Date.today()
        cls.operators = {}
        for kind in ('medical', 'insurance', 'iqama', 'iqama_print', 'sim', 'bank', 'training'):
            cls.operators[kind] = cls.env['res.users'].create({'name': kind, 'login': 'test_ops_' + kind,
                'company_id': cls.env.company.id, 'company_ids': [Command.set(cls.env.company.ids)],
                'group_ids': [Command.set([cls.env.ref('manpower_onboarding_operations.group_' + kind).id])]})

    def task(self, kind):
        return self.employee.onboarding_ids.filtered(lambda a: a.kind == kind)

    def apply(self, kind, user=None, reason='', **data):
        task = self.task(kind).with_user(user or self.operators[kind])
        action = task.action_complete()
        wizard = self.env['manpower.activity.result'].with_user(user or self.operators[kind]).browse(action['res_id'])
        wizard.line_ids.write(data)
        wizard.reason = reason
        wizard.action_apply()

    def test_operator_permissions_and_assignment_independence(self):
        sim = self.task('sim')
        sim.responsible_id = self.operators['training']
        with self.assertRaises(AccessError):
            sim.with_user(self.operators['training']).action_complete()
        self.apply('sim', mobile_number='+966501234567')
        self.assertEqual(self.employee.mobile_phone, '+966501234567')
        self.assertEqual(sim.completed_by, self.operators['sim'])
        self.assertEqual(sim.state, 'done')
        with self.assertRaises(AccessError):
            self.employee.with_user(self.operators['sim']).read(['bank_account_ids'])
        with self.assertRaises(AccessError):
            self.task('bank').with_user(self.operators['sim']).read(['worker_name'])
        with self.assertRaises(AccessError):
            sim.with_user(self.operators['sim']).write({'state': 'pending'})
        with self.assertRaises(UserError):
            sim.event_ids.write({'notes': 'replace history'})

    def test_unassigned_activity_and_required_mobile(self):
        self.assertFalse(self.task('sim').responsible_id)
        with self.assertRaises(UserError):
            self.apply('sim', mobile_number='')
        self.assertEqual(self.task('sim').state, 'pending')
        self.apply('sim', mobile_number='0501234567')
        self.assertEqual(self.task('sim').state, 'done')

    def test_failed_cannot_be_cleared_through_recheck(self):
        self.apply('medical', medical_result='failed')
        with self.assertRaises(UserError):
            self.apply('medical', medical_result='recheck')
        self.assertEqual(self.task('medical').medical_result, 'failed')

    def test_bank_existing_account_retained(self):
        bank=self.env['res.bank'].create({'name':'Test Bank'})
        old=self.env['res.partner.bank'].create({'partner_id':self.employee.work_contact_id.id,
                'bank_id':bank.id,'acc_number':'1234567890'})
        self.employee.bank_account_ids=[Command.link(old.id)]
        distribution=dict(self.employee.salary_distribution)
        self.apply('bank',bank_id=bank.id,iban='SA0380000000608010167519')
        self.assertIn(old,self.employee.bank_account_ids)
        self.assertEqual(self.employee.salary_distribution[str(old.id)],distribution[str(old.id)])

    def test_forged_kind_and_foreign_activity_rejected(self):
        task=self.task('sim').with_user(self.operators['sim'])
        action=task.action_complete()
        wizard=self.env['manpower.activity.result'].with_user(self.operators['sim']).browse(action['res_id'])
        wizard.kind='bank'
        with self.assertRaises(UserError):wizard.action_apply()

    def test_arabic_labels(self):
        if not self.env['res.lang'].search([('code','=','ar_001'),('active','=',True)]):
            self.skipTest('Arabic not activated in this database')
        desc=self.env['manpower.activity.result'].with_context(lang='ar_001').fields_get(['reason'])
        self.assertEqual(desc['reason']['string'],'الملاحظات / سبب الاستثناء')

    def test_iqama_closes_medical_without_medical_permission(self):
        self.apply('iqama', iqama_number='2123456789', iqama_expiry=self.today+timedelta(days=365))
        self.assertEqual(self.employee.identification_id, '2123456789')
        self.assertEqual(self.employee.manpower_iqama_expiry, self.today+timedelta(days=365))
        self.assertEqual(self.task('medical').medical_result, 'passed')
        self.assertEqual(self.task('medical').medical_source, 'iqama')
        self.assertEqual(self.task('medical').state, 'done')
        self.assertEqual(self.employee.manpower_recruitment_status, 'new')
        self.assertEqual(self.task('medical').event_ids.actor_id, self.operators['iqama'])

    def test_failed_medical_requires_manager_reason(self):
        self.apply('medical', medical_result='failed', reason='Clinic result')
        self.assertEqual(self.task('medical').state, 'pending')
        with self.assertRaises(UserError):
            self.apply('iqama', iqama_number='2123456789', iqama_expiry=self.today+timedelta(days=365), reason='Officer override')
        with self.assertRaises(UserError):
            self.apply('iqama', user=self.env.user, iqama_number='2123456789', iqama_expiry=self.today+timedelta(days=365))
        self.assertFalse(self.employee.identification_id)
        self.apply('iqama', user=self.env.user, iqama_number='2123456789', iqama_expiry=self.today+timedelta(days=365), reason='Manager checked supporting evidence')
        medical = self.task('medical')
        self.assertEqual(medical.medical_result, 'failed')
        self.assertTrue(medical.medical_overridden)
        self.assertEqual(medical.state, 'done')
        self.assertEqual(len(medical.event_ids), 2)

    def test_medical_recheck_history(self):
        self.apply('medical', medical_result='recheck', reason='New specimen required')
        self.apply('medical', medical_result='passed', reason='Recheck passed')
        self.assertEqual(len(self.task('medical').event_ids), 2)
        self.assertEqual(self.task('medical').state, 'done')

    def test_legacy_completion_cannot_bypass_requirements(self):
        batch = self.env['manpower.onboarding.batch'].create({'employee_ids': [Command.set(self.employee.ids)], 'kind': 'iqama'})
        with self.assertRaises(UserError):
            batch.action_apply()
        self.assertFalse(self.employee.identification_id)

    def test_failed_readiness_override(self):
        self.apply('medical', medical_result='failed')
        batch = self.env['manpower.onboarding.batch'].create({'employee_ids': [Command.set(self.employee.ids)],
                'operation': 'ready', 'notes': 'Manager reviewed documents'})
        officer = self.env['res.users'].create({'name': 'HR Officer', 'login': 'test_hr_officer',
            'group_ids': [Command.set([self.env.ref('hr.group_hr_user').id])]})
        with self.assertRaises(UserError):
            batch.with_user(officer).action_apply()
        batch.action_apply()
        self.assertEqual(self.employee.manpower_recruitment_status, 'ready')
        self.assertEqual(self.task('medical').medical_result, 'failed')
        self.assertEqual(self.task('medical').state, 'pending')

    def test_generic_operator_has_no_activity_visibility(self):
        user=self.env['res.users'].create({'name':'Unassigned operator','login':'test_generic_operator',
            'group_ids':[Command.set([self.env.ref('manpower_onboarding_operations.group_operator').id])]})
        self.assertFalse(self.env['manpower.onboarding.activity'].with_user(user).search([]))
        self.assertFalse(self.env['manpower.onboarding.event'].with_user(user).search([]))

    def test_existing_medical_completion_preserved_on_iqama(self):
        from odoo.addons.manpower_recruitment.models.onboarding import _TOKEN
        medical=self.task('medical')
        old_date=self.today-timedelta(days=2)
        medical.with_context(_onboarding_token=_TOKEN).write({'state':'done','completion_date':old_date,
                                                           'completed_by':self.env.uid,'notes':'Legacy clinic evidence'})
        self.apply('iqama',iqama_number='2123456789',iqama_expiry=self.today+timedelta(days=365))
        self.assertEqual(medical.medical_result,'passed')
        self.assertEqual(medical.completion_date,old_date)
        self.assertEqual(medical.notes,'Legacy clinic evidence')

    def test_bank_native_link_and_existing_allocation(self):
        bank = self.env['res.bank'].create({'name': 'Test Bank'})
        self.apply('bank', bank_id=bank.id, iban='SA0380000000608010167519')
        account = self.employee.bank_account_ids
        self.assertEqual(len(account), 1)
        self.assertEqual(account.partner_id, self.employee.work_contact_id)
        self.assertEqual(account.bank_id, bank)
        self.assertFalse(account.allow_out_payment)

    def test_invalid_iban_no_completion(self):
        bank = self.env['res.bank'].create({'name': 'Test Bank'})
        with self.assertRaises(ValidationError):
            self.apply('bank', bank_id=bank.id, iban='SA123')
        self.assertFalse(self.employee.bank_account_ids)
        self.assertEqual(self.task('bank').state, 'pending')

    def test_insurance_and_unchanged_activities(self):
        self.apply('insurance', insurance_number='INS-100', insurance_provider='Test Provider')
        self.assertEqual(self.task('insurance').insurance_number, 'INS-100')
        self.apply('iqama_print')
        self.apply('training')
        self.assertEqual(len(self.employee.onboarding_ids.filtered(lambda a: a.state == 'done')), 3)

    def test_supporting_document_retained_in_history(self):
        user=self.operators['training']
        action=self.task('training').with_user(user).action_complete()
        wizard=self.env['manpower.activity.result'].with_user(user).browse(action['res_id'])
        wizard.write({'evidence':base64.b64encode(b'Training evidence'),'evidence_name':'training.txt'})
        wizard.action_apply()
        event=self.task('training').event_ids
        self.assertEqual(event.evidence_name,'training.txt')
        self.assertEqual(base64.b64decode(event.evidence),b'Training evidence')
        wizard.unlink()
        self.assertEqual(base64.b64decode(event.evidence),b'Training evidence')

    def test_cross_company_block(self):
        other = self.env['res.company'].create({'name': 'Other Test Company'})
        employee = self.env['hr.employee'].with_company(other).create({'name': 'Other worker', 'company_id': other.id,
                                                                     'manpower_recruitment_status': 'new'})
        with self.assertRaises(AccessError):
            employee.onboarding_ids.filtered(lambda a: a.kind == 'sim').with_user(self.operators['sim']).action_complete()

    def test_clinic_referral_snapshot_and_print(self):
        # Valid 1x1 PNG; production uses the company's uploaded approved stamp.
        stamp=base64.b64encode(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jOZkAAAAASUVORK5CYII='))
        self.env['manpower.clinic.settings'].create({'company_id': self.env.company.id,'stamp':stamp})
        referral=self.env['manpower.medical.referral'].with_user(self.operators['medical']).create({
            'clinic_name':'Test Clinic', 'activity_ids':[Command.set(self.task('medical').ids)]})
        referral.action_issue()
        self.assertEqual(referral.line_ids.worker_name,self.employee.name)
        with self.assertRaises(UserError):
            referral.clinic_name='Changed'
        html, _ = self.env['ir.actions.report'].with_user(self.operators['medical'])._render_qweb_html(
            'manpower_onboarding_operations.medical_letter', referral.ids)
        self.assertIn(b'Test Clinic', html)
        bodies, ids, *_ = self.env['ir.actions.report']._prepare_html(
            html, report_model='manpower.medical.referral')
        self.assertEqual(ids, referral.ids)
        self.assertIn('charset="utf-8"', str(bodies[0]))
        self.assertIn('طلب فحص طبي', str(bodies[0]))
        form = self.env['manpower.medical.referral'].with_user(
            self.operators['medical']).get_view(
                self.env.ref('manpower_onboarding_operations.referral_form').id, 'form')
        self.assertIn('Select workers with pending medical checkups...', form['arch'])

        with self.assertRaises(AccessError):
            referral.with_user(self.operators['sim']).action_print()

    def test_activity_views_for_limited_user(self):
        user=self.operators['medical']
        for xmlid in ('activity_list','activity_form'):
            view=self.env.ref('manpower_onboarding_operations.'+xmlid)
            result=self.env['manpower.onboarding.activity'].with_user(user).get_view(view.id,view.type)
            self.assertIn('worker_name',result['arch'])
        records=self.env['manpower.onboarding.activity'].with_user(user).search([])
        self.assertTrue(records)
        self.assertEqual(set(records.mapped('kind')),{'medical'})

    def test_referral_pdf_preview(self):
        folder=os.environ.get('MANPOWER_QA_OUTPUT')
        if not folder:
            self.skipTest('Optional local PDF rendering check')
        from PIL import Image, ImageDraw
        from io import BytesIO
        image=Image.new('RGB',(360,150),'white')
        draw=ImageDraw.Draw(image)
        draw.rectangle((5,5,355,145),outline='navy',width=4)
        draw.text((105,65),'TEST STAMP',fill='navy')
        buffer=BytesIO();image.save(buffer,format='PNG')
        self.env['manpower.clinic.settings'].create({'company_id':self.env.company.id,
                                                    'stamp':base64.b64encode(buffer.getvalue())})
        employees=self.env['hr.employee'].create([{'name':'عامل تجريبي رقم %s' % i,
            'employee_type':'worker','manpower_recruitment_status':'new','manpower_border_number':'300000%04d' % i}
            for i in range(1,36)])
        activities=employees.onboarding_ids.filtered(lambda a:a.kind=='medical')
        referral=self.env['manpower.medical.referral'].create({'clinic_name':'عيادة الاختبار / Test Clinic',
            'activity_ids':[Command.set(activities.ids)]})
        referral.action_issue()
        self.env['ir.config_parameter'].sudo().set_param('report.url','http://127.0.0.1:18079')
        report=self.env['ir.actions.report'].with_context(force_report_rendering=True)
        html,fmt=report._render_qweb_html('manpower_onboarding_operations.medical_letter',referral.ids)
        self.assertEqual(fmt,'html')
        output=Path(folder);output.mkdir(parents=True,exist_ok=True)
        (output/'clinic_letter_35_workers.html').write_bytes(html)
        bodies, ids, *_ = report._prepare_html(html, report_model='manpower.medical.referral')
        self.assertEqual(ids, referral.ids)
        (output/'clinic_letter_prepared.html').write_text(str(bodies[0]), encoding='utf-8')
