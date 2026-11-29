from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.manpower_workforce.models.security import RECEPTION_TOKEN as TOKEN
SUPERVISOR = 'manpower_workforce.group_manpower_housing_supervisor'
HR = 'hr.group_hr_user'


class Employee(models.Model):
    _inherit = 'hr.employee'

    def write(self, vals):
        # Private Python token cannot be supplied by a browser/RPC caller.
        if self.env.context.get('_reception_token') is TOKEN and set(vals) == {'manpower_housing_id'}:
            # Delegate under the checked internal employee record; the foundation
            # guard treats sudo as system access only after reception validation.
            return super(Employee, self.sudo()).write(vals)
        return super().write(vals)


class IncomingWorker(models.Model):
    _inherit = 'manpower.incoming.worker'

    expected_housing_id = fields.Many2one('manpower.housing.location', string='Expected Housing', tracking=True,
                                         help='Planned destination only. Occupancy changes when housing confirms receipt.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            housing_id = vals.get('expected_housing_id', self.env.context.get('default_expected_housing_id'))
            if housing_id:
                housing = self.env['manpower.housing.location'].browse(housing_id)
                housing.check_access('read')
                if housing.company_id not in self.env.companies or not housing.active:
                    raise AccessError(self.env._('Select active housing in an allowed company.'))
        return super().create(vals_list)

    def _sync_reception(self):
        for worker in self.sudo():
            if worker.status != 'arrived' or not worker.employee_id:
                continue
            employee = worker.employee_id
            if worker.expected_housing_id and worker.expected_housing_id.company_id != employee.company_id:
                raise UserError(self.env._('Expected housing must belong to the employee company.'))
            # Serialize first creation with repeated contract/arrival updates.
            self.env.cr.execute('SELECT id FROM manpower_incoming_worker WHERE id=%s FOR UPDATE', [worker.id])
            reception = self.env['manpower.housing.reception'].sudo().search([('worker_id', '=', worker.id)], limit=1)
            values = {'worker_id': worker.id, 'company_id': employee.company_id.id,
                      'name': employee.name, 'worker_reference': 'EMP-%s' % employee.id,
                      'expected_housing_id': worker.expected_housing_id.id}
            if not reception:
                self.env['manpower.housing.reception'].sudo().with_context(_reception_token=TOKEN).create(values)
            elif reception.state == 'expected':
                reception.with_context(_reception_token=TOKEN).write(values)

    def write(self, vals):
        if 'expected_housing_id' in vals and vals['expected_housing_id']:
            housing = self.env['manpower.housing.location'].browse(vals['expected_housing_id'])
            housing.check_access('read')
            if housing.company_id not in self.env.companies or not housing.active:
                raise AccessError(self.env._('Select active housing in an allowed company.'))
        result = super().write(vals)
        if set(vals) & {'employee_id', 'status', 'expected_housing_id', 'name'}:
            self._sync_reception()
        return result


class Reception(models.Model):
    _name = 'manpower.housing.reception'
    _description = 'Housing Worker Reception'
    _order = 'id desc'

    name = fields.Char(string='Worker', readonly=True, required=True)
    worker_reference = fields.Char(readonly=True)
    worker_id = fields.Many2one('manpower.incoming.worker', required=True, ondelete='restrict', groups=HR)
    company_id = fields.Many2one('res.company', required=True, readonly=True)
    expected_housing_id = fields.Many2one('manpower.housing.location', readonly=True)
    received_housing_id = fields.Many2one('manpower.housing.location', readonly=True)
    received_by = fields.Many2one('res.users', readonly=True)
    received_at = fields.Datetime(readonly=True)
    state = fields.Selection([('expected', 'Expected'), ('received', 'Received')], default='expected', readonly=True, required=True)
    eligible = fields.Boolean(compute='_compute_eligible')
    _unique_worker = models.Constraint('UNIQUE(worker_id)', 'A worker may have only one initial housing receipt.')

    def _compute_eligible(self):
        for rec in self:
            worker = rec.sudo().worker_id
            employee = worker.employee_id
            rec.eligible = bool(rec.state == 'expected' and worker.active and worker.status == 'arrived'
                                and employee.active and employee.employee_type == 'worker' and not employee.manpower_housing_id)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_reception_token') is not TOKEN:
            raise AccessError(self.env._('Reception records are created from arrived recruitment workers.'))
        clean = self.with_context({k: v for k, v in self.env.context.items() if not k.startswith('default_')})
        return super(Reception, clean).create([{**vals, 'state': 'expected', 'received_at': False,
                                               'received_by': False, 'received_housing_id': False} for vals in vals_list])

    def write(self, vals):
        if self.env.context.get('_reception_token') is not TOKEN:
            raise AccessError(self.env._('Use Receive Worker to record housing receipt.'))
        if any(r.state == 'received' for r in self):
            raise UserError(self.env._('Housing receipts cannot be changed. Use a separate transfer process.'))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._('Housing receipts are retained for history.'))

    def action_receive(self):
        self.ensure_one()
        self.check_access('read')
        if not self.eligible:
            raise UserError(self.env._('This worker is not eligible for initial housing receipt.'))
        return {'type': 'ir.actions.act_window', 'name': self.env._('Receive Worker'),
                'res_model': 'manpower.receive.worker', 'view_mode': 'form', 'target': 'new',
                'context': {'default_lookup': self.worker_reference,
                            'default_housing_id': self.expected_housing_id.id}}


class ReceiveWorker(models.TransientModel):
    _name = 'manpower.receive.worker'
    _description = 'Receive Worker'

    housing_id = fields.Many2one('manpower.housing.location', required=True)
    lookup = fields.Char(string='Exact Worker Reference or Border Number', required=True)
    matched_name = fields.Char(string='Matched Worker', readonly=True)
    matched_reference = fields.Char(readonly=True)
    lookup_checked = fields.Boolean(readonly=True)

    def _candidate(self):
        self.ensure_one()
        self.check_access('write')
        if not (self.env.user.has_group(HR) or self.env.user.has_group(SUPERVISOR)):
            raise AccessError(self.env._('Housing supervisor permissions required.'))
        housing = self.housing_id
        housing.check_access('read')
        if not housing or not housing.active or housing.company_id not in self.env.companies:
            raise AccessError(self.env._('Select active housing in an allowed company.'))
        if not self.env.user.has_group(HR) and housing not in self.env.user.sudo().manpower_housing_ids:
            raise AccessError(self.env._('You can receive workers only into your assigned housing.'))
        lookup = (self.lookup or '').strip()
        if not lookup:
            raise UserError(self.env._('Enter the exact worker reference or border number.'))
        records = self.env['manpower.housing.reception'].sudo().search([
            ('company_id', '=', housing.company_id.id), ('state', '=', 'expected'),
            '|', ('worker_reference', '=', lookup), ('worker_id.border_number', '=', lookup),
        ], limit=2)
        if len(records) != 1:
            raise UserError(self.env._('No unique eligible arrived worker was found. Check the reference with Recruitment.'))
        candidate = records[0]
        worker = candidate.worker_id
        employee = worker.employee_id
        if (not worker.active or worker.status != 'arrived' or not employee or not employee.active or
                employee.employee_type != 'worker' or employee.company_id != housing.company_id or
                employee.manpower_housing_id or
                (candidate.expected_housing_id and candidate.expected_housing_id != housing)):
            raise UserError(self.env._('The worker is not eligible for this housing. Already housed workers require a transfer.'))
        return candidate

    def write(self, vals):
        if self.env.context.get('_reception_token') is not TOKEN:
            if set(vals) & {'matched_name', 'matched_reference', 'lookup_checked'}:
                raise AccessError(self.env._('Use Find Worker to verify the worker identity.'))
            if set(vals) & {'housing_id', 'lookup'}:
                vals = {**vals, 'matched_name': False, 'matched_reference': False, 'lookup_checked': False}
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        prepared = [{**v, 'matched_name': False, 'matched_reference': False, 'lookup_checked': False} for v in vals_list]
        return super().create(prepared)

    def action_find(self):
        candidate = self._candidate()
        self.with_context(_reception_token=TOKEN).write({'matched_name': candidate.name,
                'matched_reference': candidate.worker_reference, 'lookup_checked': True})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new', 'name': self.env._('Receive Worker')}

    def action_receive(self):
        self.ensure_one()
        if not self.lookup_checked:
            raise UserError(self.env._('Find and verify the worker before confirming receipt.'))
        candidate = self._candidate()
        employee = candidate.worker_id.employee_id
        self.env.cr.execute('SELECT id FROM manpower_incoming_worker WHERE id=%s FOR UPDATE', [candidate.worker_id.id])
        employee.flush_recordset()
        self.env.cr.execute('SELECT id FROM hr_employee WHERE id=%s FOR UPDATE', [employee.id])
        self.env.cr.execute('SELECT id FROM manpower_housing_reception WHERE id=%s FOR UPDATE', [candidate.id])
        employee.invalidate_recordset()
        candidate.invalidate_recordset()
        candidate.worker_id.invalidate_recordset()
        candidate = self._candidate()
        if candidate.worker_reference != self.matched_reference or candidate.name != self.matched_name:
            raise UserError(self.env._('Worker details changed. Find the worker again before receipt.'))
        received_at = fields.Datetime.now()
        employee.with_context(_reception_token=TOKEN).write({'manpower_housing_id': self.housing_id.id})
        candidate.with_context(_reception_token=TOKEN).write({
            'received_housing_id': self.housing_id.id, 'received_by': self.env.uid,
            'received_at': received_at, 'state': 'received',
        })
        # Notify the HR officers in this company inside Odoo. No external email.
        hr_users = self.env.ref(HR).sudo().all_user_ids.filtered(
            lambda u: u.active and not u.share and candidate.company_id in u.company_ids)
        for user in hr_users:
            employee.activity_schedule('mail.mail_activity_data_todo', user_id=user.id,
                summary=self.env._('Worker received into housing'),
                note=self.env._('Received into %(housing)s by %(user)s at %(time)s. No approval is required.',
                                housing=self.housing_id.name, user=self.env.user.name, time=received_at))
        employee.message_post(body=self.env._('Housing receipt: %(housing)s; received by %(user)s at %(time)s.',
                              housing=self.housing_id.name, user=self.env.user.name, time=received_at))
        return {'type': 'ir.actions.act_window_close'}
