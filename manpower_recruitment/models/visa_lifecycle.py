from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from .visa_dates import gregorian_to_hijri
from .visa_allocation import EXCLUDED


class MainVisa(models.Model):
    _inherit = 'manpower.main.visa'

    expiry_date = fields.Date(string='Main Visa Expiry Date', compute='_compute_expiry_date',
                              store=True, readonly=False, tracking=True)
    expiry_date_hijri = fields.Char(string='Expiry Date (Hijri)', compute='_compute_expiry_hijri')
    is_cancelled = fields.Boolean(string='Visa Cancelled', default=False, copy=False, tracking=True)
    issued_visa_count = fields.Integer(string='Issued Visas', compute='_compute_visa_state', store=True)
    visa_state = fields.Selection([
        ('active', 'Active'), ('expired', 'Expired'), ('cancelled', 'Cancelled'),
        ('completed', 'Completed'),
    ], string='Visa Status', compute='_compute_visa_state', store=True, tracking=True, index=True)

    @api.depends('issue_date')
    def _compute_expiry_date(self):
        for visa in self:
            visa.expiry_date = visa.issue_date + relativedelta(years=2) if visa.issue_date else False

    @api.depends('expiry_date')
    def _compute_expiry_hijri(self):
        for visa in self:
            try:
                visa.expiry_date_hijri = gregorian_to_hijri(visa.expiry_date) if visa.expiry_date else False
            except (ValueError, OverflowError):
                visa.expiry_date_hijri = False

    @api.constrains('issue_date', 'expiry_date')
    def _check_expiry_date(self):
        for visa in self:
            if visa.issue_date and visa.expiry_date and visa.expiry_date < visa.issue_date:
                raise ValidationError(self.env._('Main Visa expiry cannot be before its issue date.'))

    @api.depends('is_cancelled', 'expiry_date', 'allocation_ids.worker_count',
                 'incoming_worker_ids.individual_visa_number', 'incoming_worker_ids.status',
                 'incoming_worker_ids.allocation_id')
    def _compute_visa_state(self):
        today = fields.Date.context_today(self)
        for visa in self:
            # Archived records still represent issued visas; worker cancellation releases capacity.
            workers = visa.with_context(active_test=False).incoming_worker_ids.filtered(
                lambda w: w.individual_visa_number and w.status not in EXCLUDED)
            visa.issued_visa_count = len(workers)
            complete = bool(visa.allocation_ids) and all(
                len(workers.filtered(lambda w: w.allocation_id == line)) >= line.worker_count
                for line in visa.allocation_ids)
            visa.visa_state = ('cancelled' if visa.is_cancelled else 'completed' if complete else
                               'expired' if visa.expiry_date and visa.expiry_date < today else 'active')

    @api.model
    def _cron_refresh_visa_states(self):
        self.with_context(active_test=False).search([])._compute_visa_state()

    def action_cancel_visa(self):
        self.write({'is_cancelled': True})
        return True

    def action_restore_visa(self):
        self.write({'is_cancelled': False})
        return True


class IncomingWorker(models.Model):
    _inherit = 'manpower.incoming.worker'

    individual_visa_expiry_date = fields.Date(string='Individual Visa Expiry Date',
                                             compute='_compute_individual_expiry', store=True)

    @api.depends('visa_date')
    def _compute_individual_expiry(self):
        for worker in self:
            worker.individual_visa_expiry_date = worker.visa_date + relativedelta(days=90) if worker.visa_date else False
