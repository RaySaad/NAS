from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ManpowerIncomingWorker(models.Model):
    _name = 'manpower.incoming.worker'
    _description = 'Incoming Worker'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Worker Name', required=True, index=True, tracking=True)
    passport_number = fields.Char(string='Passport Number', required=True, index=True, copy=False, tracking=True)
    nationality_id = fields.Many2one('res.country', string='Nationality', required=True, tracking=True)
    job_title = fields.Char(string='Job Title', tracking=True)
    individual_visa_number = fields.Char(string='Individual Visa Number', index=True, copy=False, tracking=True)
    visa_date = fields.Date(string='Visa Date', tracking=True)
    main_visa_id = fields.Many2one('manpower.main.visa', string='Main Visa', required=True, ondelete='restrict', index=True, tracking=True)
    agency_id = fields.Many2one('manpower.recruitment.agency', string='Recruitment Agency', ondelete='restrict', index=True, tracking=True)
    border_number = fields.Char(string='Border Number', index=True, copy=False, tracking=True)
    arrival_date = fields.Date(string='Arrival Date', tracking=True)
    arrival_confirmed_by_id = fields.Many2one('res.users', string='Arrival Confirmed By', readonly=True, tracking=True)
    employee_id = fields.Many2one('hr.employee', string='Employee', readonly=True, copy=False, tracking=True)
    notes = fields.Text(string='Notes', tracking=True)
    active = fields.Boolean(default=True, tracking=True)

    status = fields.Selection([
        ('pending_arrival', 'Pending Arrival'),
        ('arrived', 'Arrived'),
        ('cancelled', 'Cancelled'),
        ('visa_cancelled', 'Visa Cancelled'),
        ('no_show', 'No Show'),
        ('replaced', 'Replaced'),
    ], string='Status', required=True, default='pending_arrival', index=True, tracking=True)

    assignment_ids = fields.One2many('manpower.worker.assignment', 'worker_id', string='Assignment History', readonly=True)

    _passport_unique = models.Constraint(
        'UNIQUE(passport_number)',
        'An Incoming Worker with this Passport Number already exists.',
    )
    _individual_visa_unique = models.Constraint(
        'UNIQUE(individual_visa_number)',
        'Individual Visa Number must be unique.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('passport_number'):
                vals['passport_number'] = self._normalize_passport(vals['passport_number'])
        records = super().create(vals_list)
        for record in records:
            record._create_assignment_history(reason='initial')
        return records

    def write(self, vals):
        tracked_assignment = 'main_visa_id' in vals or 'agency_id' in vals
        old_values = {
            record.id: (record.main_visa_id.id, record.agency_id.id)
            for record in self
        } if tracked_assignment else {}

        if vals.get('passport_number'):
            vals['passport_number'] = self._normalize_passport(vals['passport_number'])

        result = super().write(vals)
        if tracked_assignment:
            for record in self:
                old_main_visa_id, old_agency_id = old_values[record.id]
                if (record.main_visa_id.id, record.agency_id.id) != (old_main_visa_id, old_agency_id):
                    record._close_current_assignment()
                    record._create_assignment_history(reason='reassignment')
        return result

    @api.model
    def _normalize_passport(self, passport):
        return ''.join((passport or '').split()).upper()

    @api.constrains('passport_number')
    def _check_passport_number(self):
        for record in self:
            if not record.passport_number:
                raise ValidationError(_('Passport Number is required.'))

    def _close_current_assignment(self):
        today = fields.Date.context_today(self)
        assignments = self.assignment_ids.filtered(lambda a: not a.date_to)
        assignments.write({'date_to': today})

    def _create_assignment_history(self, reason='initial'):
        Assignment = self.env['manpower.worker.assignment']
        today = fields.Date.context_today(self)
        for record in self:
            Assignment.create({
                'worker_id': record.id,
                'main_visa_id': record.main_visa_id.id,
                'agency_id': record.agency_id.id,
                'date_from': today,
                'reason': reason,
            })

    def action_confirm_arrival(self):
        for record in self:
            record.write({
                'status': 'arrived',
                'arrival_date': record.arrival_date or fields.Date.context_today(record),
                'arrival_confirmed_by_id': record.arrival_confirmed_by_id.id or self.env.user.id,
            })
        return True
