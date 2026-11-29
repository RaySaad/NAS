from odoo import api, fields, models, _


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    incoming_worker_ids = fields.One2many(
        'manpower.incoming.worker',
        'employee_id',
        string='Incoming Workers',
        readonly=True,
    )
    incoming_worker_count = fields.Integer(
        string='Incoming Worker Count',
        compute='_compute_incoming_worker_count',
    )

    @api.depends('incoming_worker_ids')
    def _compute_incoming_worker_count(self):
        for employee in self:
            employee.incoming_worker_count = len(employee.incoming_worker_ids)

    def action_view_incoming_workers(self):
        self.ensure_one()
        workers = self.incoming_worker_ids
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Incoming Workers'),
            'res_model': 'manpower.incoming.worker',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id)],
            'context': {'create': False},
        }
        if len(workers) == 1:
            action.update({
                'view_mode': 'form',
                'res_id': workers.id,
            })
        return action
