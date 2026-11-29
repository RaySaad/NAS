import base64
from copy import deepcopy
from unittest.mock import patch

from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError
from ..models import main_visa_pdf_import as importer


@tagged('post_install', '-at_install')
class TestMainVisaPdf(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('manpower_recruitment.manpower_recruitment_group_manager')

    def batch(self):
        batch=self.env['manpower.main.visa.pdf.import'].create({
            'file_name':'authorization.pdf','file_data':base64.b64encode(b'%PDF-test'),
        })
        data={'visa_number':'1306347781','establishment_number':'7005883074',
              'issue_date_hijri':'1448/03/20','lines':[{'worker_count':20,
              'job_title':'Support Worker','origin':'Manila','nationality_text':'الفلبين'}]}
        with patch.object(importer,'ModernPdfReader'), patch.object(importer,'parse_main_visa_pdf',return_value=deepcopy(data)):
            batch.action_analyze()
        return batch

    def test_preview_does_not_create(self):
        batch=self.batch()
        self.assertEqual(batch.state,'review')
        self.assertFalse(batch.main_visa_id)
        self.assertEqual(batch.line_ids.nationality_id.code,'PH')
        self.assertEqual(batch.line_ids.worker_count,20)
        self.assertTrue(batch.issue_date)
        self.assertFalse(batch.full_allocation)

    def test_create_partial_and_repeat(self):
        batch=self.batch()
        batch.reviewed=True
        result=batch.action_create_main_visa()
        visa=batch.main_visa_id
        self.assertEqual(result['res_id'],visa.id)
        self.assertEqual(visa.establishment_number,'7005883074')
        self.assertEqual(visa.allocated_worker_count,20)
        self.assertFalse(visa.allocations_reviewed)
        self.assertFalse(visa.incoming_worker_ids)
        self.assertEqual(visa.visa_state,'active')
        self.assertEqual(batch.action_create_main_visa()['res_id'],visa.id)
        self.assertEqual(self.env['ir.attachment'].search_count([('res_model','=',visa._name),('res_id','=',visa.id)]),1)

    def test_full_allocation(self):
        batch=self.batch()
        batch.full_allocation=True
        batch.reviewed=True
        batch.action_create_main_visa()
        self.assertTrue(batch.main_visa_id.allocations_reviewed)

    def test_duplicate_preserved(self):
        visa=self.env['manpower.main.visa'].create({'visa_number':'1306347781'})
        batch=self.batch()
        batch.reviewed=True
        with self.assertRaises(UserError):batch.action_create_main_visa()
        self.assertFalse(visa.allocation_ids)
        self.assertFalse(visa.establishment_number)

    def test_review_and_required_values(self):
        batch=self.batch()
        with self.assertRaises(UserError):batch.action_create_main_visa()
        batch.line_ids.worker_count=0
        batch.reviewed=True
        with self.assertRaises(ValidationError):batch.action_create_main_visa()

    def test_country_conflict(self):
        batch=self.batch()
        batch.line_ids.nationality_id=self.env.ref('base.in')
        batch.reviewed=True
        with self.assertRaises(ValidationError):batch.action_create_main_visa()

    def test_audit_guards(self):
        batch=self.batch()
        with self.assertRaises(UserError):batch.state='done'
        batch.reviewed=True
        batch.line_ids.worker_count=19
        self.assertFalse(batch.reviewed)
        batch.reviewed=True
        batch.action_create_main_visa()
        with self.assertRaises(UserError):batch.line_ids.worker_count=18
        with self.assertRaises(UserError):batch.visa_number='1306347782'

    def test_invalid_file(self):
        batch=self.env['manpower.main.visa.pdf.import'].create({'file_name':'image.png','file_data':base64.b64encode(b'not pdf')})
        with self.assertRaises(UserError):batch.action_analyze()

    def test_combined_review_save(self):
        batch=self.batch()
        batch.write({'full_allocation':True,'line_ids':[(1,batch.line_ids.id,{'worker_count':20})],'reviewed':True})
        self.assertTrue(batch.reviewed)
        batch.action_create_main_visa()
        self.assertTrue(batch.main_visa_id.allocations_reviewed)

    def test_chatter_on_completed_import(self):
        batch=self.batch()
        batch.reviewed=True
        batch.action_create_main_visa()
        message=batch.message_post(body='HR follow-up note', subtype_xmlid='mail.mt_note')
        self.assertEqual(message.res_id,batch.id)
        batch.message_subscribe(partner_ids=[self.env.user.partner_id.id])
        activity=batch.activity_schedule('mail.mail_activity_data_todo', summary='Review source', user_id=self.env.uid)
        self.assertTrue(activity)
        self.assertTrue(batch.message_follower_ids)
        batch.message_post(body='Supporting file', attachments=[('review.txt', b'Reviewed')], subtype_xmlid='mail.mt_note')
        with self.assertRaises(UserError):batch.visa_number='1306347782'
        view=batch.get_view(view_id=self.env.ref('manpower_recruitment.main_visa_pdf_import_form').id, view_type='form')
        self.assertIn('<chatter',view['arch'])
