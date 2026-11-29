from odoo import fields, Command
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError
from odoo.addons.manpower_recruitment.models.worker_contract import _CONFIRM


@tagged('post_install', '-at_install', 'manpower_build')
class TestReception(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('hr.group_hr_manager')
        cls.housing = cls.env['manpower.housing.location'].create({'name':'Test Housing'})
        cls.other_housing = cls.env['manpower.housing.location'].create({'name':'Other Housing'})
        cls.supervisor = cls.env['res.users'].create({'name':'Reception Supervisor','login':'test_reception_supervisor',
            'group_ids':[Command.set([cls.env.ref('base.group_user').id,cls.env.ref('manpower_workforce.group_manpower_housing_supervisor').id])],
            'manpower_housing_ids':[Command.set(cls.housing.ids)]})
        cls.visa = cls.env['manpower.main.visa'].create({'visa_number':'1300000001',
            'nationality_id':cls.env.ref('base.ma').id,'job_title':'Worker','gender':'female','destination':'Riyadh'})
        cls.worker = cls.env['manpower.incoming.worker'].create({'name':'Arrived Worker',
            'passport_number':'TESTRECEPTION1','nationality_id':cls.env.ref('base.ma').id,'main_visa_id':cls.visa.id,
            'border_number':'3000000001','status':'arrived','arrival_date':fields.Date.today()})
        cls.employee = cls.env['hr.employee'].create({'name':'Arrived Worker', 'employee_type':'worker',
            'manpower_recruitment_status':'new'})
        cls.worker.with_context(_contract_confirm=_CONFIRM).write({'employee_id':cls.employee.id})
        cls.reception=cls.env['manpower.housing.reception'].search([('worker_id','=',cls.worker.id)])

    def wizard(self, housing=None, lookup=None):
        return self.env['manpower.receive.worker'].with_user(self.supervisor).create({
            'housing_id':(housing or self.housing).id, 'lookup':lookup or self.worker.border_number})

    def test_exact_lookup_receipt_and_audit_snapshot(self):
        self.assertEqual(len(self.reception),1)
        # Unassigned arrivals are not exposed as a browsable list to supervisors.
        with self.assertRaises(AccessError):
            self.reception.with_user(self.supervisor).read(['name'])
        existing=self.env['hr.employee'].create({'name':'Existing Resident','employee_type':'worker','manpower_housing_id':self.housing.id})
        audit=self.env['manpower.housing.audit'].with_user(self.supervisor).create({'housing_id':self.housing.id})
        audit.action_generate()
        audit.line_ids.write({'presence':'present'})
        audit.action_confirm()
        wizard=self.wizard()
        wizard.action_find()
        self.assertEqual(wizard.matched_name,self.employee.name)
        wizard.action_receive()
        self.assertEqual(self.employee.manpower_housing_id,self.housing)
        self.assertEqual(self.reception.received_by,self.supervisor)
        self.assertEqual(self.reception.state,'received')
        self.assertEqual(self.employee.manpower_willingness,'review')
        self.assertFalse(self.employee.manpower_hr_cleared)
        self.assertEqual(self.employee.manpower_recruitment_status,'new')
        self.assertEqual(len(audit.line_ids),1)
        next_audit=self.env['manpower.housing.audit'].with_user(self.supervisor).create({'housing_id':self.housing.id})
        next_audit.action_generate()
        self.assertEqual(next_audit.expected_count,2)
        self.assertTrue(next_audit.name.startswith('HC-'))
        with self.assertRaises(UserError):
            wizard.action_receive()
        with self.assertRaises(AccessError):
            self.employee.with_user(self.supervisor).read(['identification_id'])

    def test_expected_arrival_visibility_and_destination(self):
        self.worker.expected_housing_id=self.housing
        self.assertEqual(self.reception.with_user(self.supervisor).read(['name'])[0]['name'],self.employee.name)
        wizard=self.wizard()
        wizard.action_find()
        self.worker.expected_housing_id=self.other_housing
        with self.assertRaises(UserError):
            wizard.action_receive()

    def test_housing_scope_and_revocation(self):
        wizard=self.wizard(housing=self.other_housing)
        with self.assertRaises(AccessError):
            wizard.action_find()
        wizard=self.wizard()
        wizard.action_find()
        self.supervisor.manpower_housing_ids=[Command.clear()]
        with self.assertRaises(AccessError):
            wizard.action_receive()

    def test_requires_arrived_unhoused_worker(self):
        wizard=self.wizard()
        wizard.action_find()
        self.employee.manpower_housing_id=self.other_housing
        with self.assertRaises(UserError):
            wizard.action_receive()
        self.assertEqual(self.employee.manpower_housing_id,self.other_housing)

    def test_forged_wizard_cannot_bypass_find(self):
        wizard=self.env['manpower.receive.worker'].with_user(self.supervisor).create({
            'housing_id':self.housing.id,'lookup':self.worker.border_number,
            'lookup_checked':True,'matched_name':self.employee.name})
        with self.assertRaises(UserError):
            wizard.action_receive()
        with self.assertRaises(AccessError):
            wizard.lookup_checked=True
        with self.assertRaises(AccessError):
            self.reception.with_user(self.supervisor).write({'state':'received'})

    def test_lookup_change_requires_new_verification(self):
        wizard=self.wizard()
        wizard.action_find()
        wizard.lookup='not an exact reference'
        self.assertFalse(wizard.lookup_checked)
        with self.assertRaises(UserError):
            wizard.action_receive()
