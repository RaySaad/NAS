"""Database regression suite for an isolated Odoo test database.

Provided with the release; not executed against the user's local database.
"""
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError


@tagged('post_install', '-at_install')
class TestHousingSecurity(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.a = cls.env.company
        cls.b = cls.env['res.company'].create({'name': 'Workforce Security B'})
        cls.h1, cls.h2, cls.h3 = cls.env['manpower.housing.location'].sudo().create([
            {'name': 'Assigned A', 'company_id': cls.a.id},
            {'name': 'Unassigned A', 'company_id': cls.a.id},
            {'name': 'Assigned B', 'company_id': cls.b.id},
        ])
        cls.supervisor = cls.env['res.users'].sudo().create({
            'name': 'Housing only', 'login': 'workforce_security_supervisor',
            'company_id': cls.a.id, 'company_ids': [(6, 0, [cls.a.id])],
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                cls.env.ref('manpower_workforce.group_manpower_housing_supervisor').id])],
            'manpower_housing_ids': [(6, 0, [cls.h1.id, cls.h3.id])],
        })
        cls.worker = cls.env['hr.employee'].sudo().create({
            'name': 'Assigned test worker', 'company_id': cls.a.id,
            'employee_type': 'worker', 'passport_id': 'PRIVATE-TEST',
            'manpower_housing_id': cls.h1.id, 'manpower_willingness': 'review',
        })

    def _as_supervisor(self, records):
        return records.with_user(self.supervisor).with_context(allowed_company_ids=[self.a.id])

    def test_assignment_and_company_visibility(self):
        locations = self._as_supervisor(self.env['manpower.housing.location'])
        self.assertEqual(locations.search([('id', 'in', (self.h1 | self.h2 | self.h3).ids)]), self._as_supervisor(self.h1))
        with self.assertRaises(AccessError):
            self._as_supervisor(self.h2).read(['name'])
        with self.assertRaises(AccessError):
            self._as_supervisor(self.h3).read(['name'])
        with self.assertRaises(AccessError):
            self._as_supervisor(self.supervisor).write({'manpower_housing_ids': [(4, self.h2.id)]})

    def test_supervisor_headcount_without_hr_permissions(self):
        audits = self._as_supervisor(self.env['manpower.housing.audit'])
        audit = audits.create({'housing_id': self.h1.id})
        audit.action_generate()
        self.assertEqual(len(audit.line_ids), 1)
        self.assertEqual(audit.line_ids.snapshot_name, self.worker.name)
        with self.assertRaises(AccessError):
            audit.line_ids.read(['employee_id'])
        with self.assertRaises(AccessError):
            self._as_supervisor(self.worker).read(['passport_id'])
        audit.line_ids.write({'presence': 'present', 'became_willing': True})
        audit.action_confirm()
        self.assertEqual(audit.state, 'done')
        self.assertEqual(self.worker.manpower_willingness, 'willing')
        self.assertFalse(self.worker.manpower_hr_cleared)
        with self.assertRaises(UserError):
            audit.line_ids.write({'presence': 'absent'})
        audit.message_post(body='Completed audit follow-up')

    def test_direct_mutations_rejected(self):
        audit = self._as_supervisor(self.env['manpower.housing.audit']).create({'housing_id': self.h1.id})
        with self.assertRaises(AccessError):
            audit.write({'state': 'done'})
        with self.assertRaises(AccessError):
            audit.write({'housing_id': self.h2.id})
        with self.assertRaises(AccessError):
            self._as_supervisor(self.worker).action_mark_willing()
        with self.assertRaises(AccessError):
            self._as_supervisor(self.worker).write({'manpower_hr_cleared': True})
        with self.assertRaises(AccessError):
            self._as_supervisor(self.env['manpower.housing.audit.line']).with_context(
                _manpower_headcount=True).create({'audit_id': audit.id, 'employee_id': self.worker.id})

    def test_assignment_changes_refresh_warmed_rules(self):
        locations = self._as_supervisor(self.env['manpower.housing.location'])
        domain = [('id', 'in', (self.h1 | self.h2).ids)]
        # Warm a rule for an empty assignment, as in a newly configured account.
        self.supervisor.sudo().write({'manpower_housing_ids': [(6, 0, [])]})
        self.assertFalse(locations.search(domain))
        audit = self.env['manpower.housing.audit'].sudo().create({'housing_id': self.h2.id})
        audits = self._as_supervisor(self.env['manpower.housing.audit'])
        self.assertFalse(audits.search([('id', '=', audit.id)]))
        self.supervisor.sudo().write({'manpower_housing_ids': [(6, 0, [self.h2.id])]})
        self.assertEqual(locations.search(domain).ids, self.h2.ids)
        self.assertEqual(audits.search([('id', '=', audit.id)]).ids, audit.ids)
        # Revocation must also take effect after the allowed domain is cached.
        self.supervisor.sudo().write({'manpower_housing_ids': [(6, 0, [])]})
        self.assertFalse(locations.search(domain))
        self.assertFalse(audits.search([('id', '=', audit.id)]))
