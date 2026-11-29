from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ManpowerMainVisa(models.Model):
    _name = 'manpower.main.visa'
    _description = 'Main Recruitment Visa'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _rec_name = 'visa_number'

    visa_number = fields.Char(string='Main Visa Number', required=True, index=True, copy=False, tracking=True)
    nationality_id = fields.Many2one('res.country', string='Nationality', required=True, tracking=True)
    job_title = fields.Char(string='Job Title', required=True, tracking=True)
    worker_count = fields.Integer(string='Number of Workers', required=True, default=1, tracking=True)
    gender = fields.Selection([
        ('male', 'Male'),
        ('female', 'Female'),
    ], string='Gender', required=True, tracking=True)
    religion = fields.Selection([
        ('muslim', 'Muslim'),
        ('non_muslim', 'Non-Muslim'),
    ], string='Religion', tracking=True)
    destination = fields.Char(string='Destination of Arrival', required=True, tracking=True)
    agency_id = fields.Many2one('manpower.recruitment.agency', string='Authorized Agency', tracking=True)
    issue_date = fields.Date(string='Visa Issue Date', tracking=True)
    notes = fields.Text(string='Notes', tracking=True)
    active = fields.Boolean(default=True, tracking=True)

    incoming_worker_ids = fields.One2many('manpower.incoming.worker', 'main_visa_id', string='Incoming Workers')
    assigned_worker_count = fields.Integer(string='Assigned Workers', compute='_compute_worker_counts')
    remaining_worker_count = fields.Integer(string='Remaining Workers', compute='_compute_worker_counts')
    completion_percent = fields.Float(string='Completion %', compute='_compute_worker_counts')

    _visa_number_unique = models.Constraint(
        'UNIQUE(visa_number)',
        'Main Visa Number must be unique.',
    )

    @api.depends('worker_count', 'incoming_worker_ids', 'incoming_worker_ids.status')
    def _compute_worker_counts(self):
        excluded = {'cancelled', 'visa_cancelled', 'replaced'}
        for record in self:
            assigned = len(record.incoming_worker_ids.filtered(lambda w: w.status not in excluded))
            record.assigned_worker_count = assigned
            record.remaining_worker_count = max(record.worker_count - assigned, 0)
            record.completion_percent = (assigned / record.worker_count * 100.0) if record.worker_count else 0.0

    @api.constrains('worker_count')
    def _check_worker_count(self):
        for record in self:
            if record.worker_count <= 0:
                raise ValidationError(_('Number of Workers must be greater than zero.'))

    def action_view_incoming_workers(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Incoming Workers'),
            'res_model': 'manpower.incoming.worker',
            'view_mode': 'list,form',
            'domain': [('main_visa_id', '=', self.id)],
            'context': {
                'default_main_visa_id': self.id,
                'default_nationality_id': self.nationality_id.id,
                'default_job_title': self.job_title,
                'default_agency_id': self.agency_id.id,
            },
        }
