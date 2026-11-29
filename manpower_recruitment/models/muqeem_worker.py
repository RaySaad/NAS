from odoo import api, fields, models
from odoo.exceptions import UserError


class IncomingWorker(models.Model):
    _inherit = 'manpower.incoming.worker'

    muqeem_employer_number = fields.Char(string='Muqeem Employer Number', tracking=True)
    muqeem_gender = fields.Char(string='Muqeem Gender', tracking=True)
    muqeem_first_entry_date = fields.Date(string='First Entry Date', tracking=True)
    muqeem_entry_port = fields.Char(string='Last Entry Port', tracking=True)
    muqeem_visa_expiry_date = fields.Date(string='Visa Expiry Date', tracking=True)
    muqeem_exit_before_date = fields.Date(string='Exit Before (Gregorian)', tracking=True)
    muqeem_exit_before_hijri = fields.Char(string='Exit Before (Hijri)', tracking=True)
    muqeem_visa_type = fields.Char(string='Visa Type', tracking=True)
    muqeem_birth_date = fields.Date(string='Date of Birth', tracking=True)
    muqeem_muqeem_status = fields.Char(string='Muqeem Status', tracking=True)
    muqeem_line_ids = fields.One2many('manpower.muqeem.import.line', 'worker_id', string='Muqeem Imports')
    muqeem_import_count = fields.Integer(string='Muqeem Imports', compute='_compute_muqeem_count')

    @api.depends('muqeem_line_ids')
    def _compute_muqeem_count(self):
        for worker in self:
            worker.muqeem_import_count = len(worker.muqeem_line_ids)

    def _lock_arrival(self):
        if not self:
            return
        self.check_access('write')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM manpower_incoming_worker WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        self.invalidate_recordset()

    def action_confirm_arrival(self):
        self._lock_arrival()
        for worker in self:
            if not worker.active or worker.status not in ('pending_arrival', 'arrived'):
                raise UserError(self.env._('Only active Pending Arrival or Arrived workers can be confirmed.'))
            if not worker.employee_id:
                Employee = self.env['hr.employee'].with_context(active_test=False)
                existing = Employee.search([('passport_id', '=', worker.passport_number)])
                if existing:
                    raise UserError(self.env._('An employee already has this passport. Resolve the employee link before confirming arrival.'))
            was_arrived = worker.status == 'arrived'
            previous_user = worker.arrival_confirmed_by_id
            super(IncomingWorker, worker).action_confirm_arrival()
            if was_arrived and previous_user:
                worker.arrival_confirmed_by_id = previous_user
            worker._sync_muqeem_employee()
        return True

    def _sync_muqeem_employee(self):
        for worker in self:
            if not worker.employee_id:
                continue
            vals = {'manpower_border_number': worker.border_number,
                    'manpower_arrival_date': worker.arrival_date}
            if worker.muqeem_birth_date:
                vals['birthday'] = worker.muqeem_birth_date
            if not worker.employee_id.manpower_recruitment_status:
                vals['manpower_recruitment_status'] = 'new'
            if not worker.employee_id.passport_id:
                vals['passport_id'] = worker.passport_number
            if not worker.employee_id.country_id:
                vals['country_id'] = worker.nationality_id.id
            worker.employee_id.write(vals)

    def action_view_muqeem_imports(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': self.env._('Muqeem Imports'),
                'res_model': 'manpower.muqeem.import.line', 'view_mode': 'list,form',
                'domain': [('worker_id', '=', self.id)], 'context': {'create': False}}


class Employee(models.Model):
    _inherit = 'hr.employee'

    manpower_border_number = fields.Char(string='Border Number', tracking=True, copy=False, groups='hr.group_hr_user')
    manpower_arrival_date = fields.Date(string='Arrival Date', tracking=True, copy=False, groups='hr.group_hr_user')
    manpower_recruitment_status = fields.Selection([('new', 'New')], string='Recruitment Status',
                                                 tracking=True, copy=False, groups='hr.group_hr_user')
