from odoo import fields, models


class ManpowerWorkerAssignment(models.Model):
    _name = 'manpower.worker.assignment'
    _description = 'Incoming Worker Assignment History'
    _order = 'date_from desc, id desc'

    worker_id = fields.Many2one('manpower.incoming.worker', string='Incoming Worker', required=True, ondelete='cascade', index=True)
    main_visa_id = fields.Many2one('manpower.main.visa', string='Main Visa', required=True, ondelete='restrict', index=True)
    agency_id = fields.Many2one('manpower.recruitment.agency', string='Recruitment Agency', ondelete='restrict', index=True)
    date_from = fields.Date(string='From Date', required=True, default=fields.Date.context_today)
    date_to = fields.Date(string='To Date')
    reason = fields.Selection([
        ('initial', 'Initial Assignment'),
        ('reassignment', 'Reassignment'),
    ], string='Reason', required=True, default='initial')
    notes = fields.Char(string='Notes')
