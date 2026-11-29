from odoo import api, fields, models
from odoo.exceptions import ValidationError, UserError
from .visa_dates import hijri_to_gregorian, gregorian_to_hijri

EXCLUDED = ('cancelled', 'visa_cancelled', 'replaced')


class MainVisa(models.Model):
    _inherit = 'manpower.main.visa'

    establishment_number = fields.Char(string='Establishment Number (700)', index=True, tracking=True)

    # Legacy columns remain for upgrade history; new assignments use allocations.
    nationality_id = fields.Many2one(required=False)
    job_title = fields.Char(required=False)
    gender = fields.Selection(required=False)
    destination = fields.Char(required=False)
    issue_date_hijri = fields.Char(string='Visa Issue Date (Hijri)', compute='_compute_hijri', inverse='_inverse_hijri')
    allocation_ids = fields.One2many('manpower.visa.allocation', 'main_visa_id', string='Visa Allocations', copy=True)
    allocated_worker_count = fields.Integer(string='Total Allocated Workers', compute='_compute_allocation_totals')
    allocations_reviewed = fields.Boolean(string='Allocations Reviewed', default=False, copy=False, tracking=True)

    @api.depends('issue_date')
    def _compute_hijri(self):
        for visa in self:
            try:
                visa.issue_date_hijri = gregorian_to_hijri(visa.issue_date) if visa.issue_date else False
            except (ValueError, OverflowError):
                visa.issue_date_hijri = False

    def _inverse_hijri(self):
        for visa in self:
            visa.issue_date = visa._convert_hijri(visa.issue_date_hijri) if visa.issue_date_hijri else False

    def _convert_hijri(self, value):
        try:
            return hijri_to_gregorian(value)
        except (ValueError, OverflowError) as exc:
            raise ValidationError(self.env._('Enter a valid Umm al-Qura Hijri date as YYYY/MM/DD (1343–1500 AH).')) from exc

    @api.onchange('issue_date_hijri')
    def _onchange_hijri(self):
        if self.issue_date_hijri:
            self.issue_date = self._convert_hijri(self.issue_date_hijri)

    @api.constrains('issue_date')
    def _check_date_range(self):
        for visa in self:
            if visa.issue_date:
                try:
                    gregorian_to_hijri(visa.issue_date)
                except (ValueError, OverflowError) as exc:
                    raise ValidationError(self.env._('The issue date is outside the supported Umm al-Qura calendar range.')) from exc

    def _date_values(self, vals):
        vals = dict(vals)
        if 'issue_date_hijri' in vals:
            hijri = vals.pop('issue_date_hijri')
            converted = self._convert_hijri(hijri) if hijri else False
            if 'issue_date' in vals and fields.Date.to_date(vals['issue_date']) != (converted or None):
                raise ValidationError(self.env._('The Hijri and Gregorian issue dates do not represent the same day.'))
            vals['issue_date'] = converted
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._date_values(v) for v in vals_list])

    def write(self, vals):
        return super().write(self._date_values(vals))

    @api.depends('allocation_ids.worker_count')
    def _compute_allocation_totals(self):
        for visa in self:
            visa.allocated_worker_count = sum(visa.allocation_ids.mapped('worker_count'))

    @api.depends('allocation_ids.worker_count', 'incoming_worker_ids.status')
    def _compute_worker_counts(self):
        for visa in self:
            total = sum(visa.allocation_ids.mapped('worker_count'))
            assigned = len(visa.incoming_worker_ids.filtered(lambda w: w.status not in EXCLUDED))
            visa.assigned_worker_count = assigned
            visa.remaining_worker_count = max(total - assigned, 0)
            visa.completion_percent = assigned / total * 100 if total else 0

    def action_confirm_allocations(self):
        for visa in self:
            if not visa.allocation_ids or any(a.worker_count <= 0 for a in visa.allocation_ids):
                raise UserError(self.env._('Add the full visa allocations with positive quantities before confirming.'))
            visa.allocations_reviewed = True
            visa.message_post(body=self.env._('Visa allocations reviewed and confirmed.'))
        return True

    def action_view_incoming_workers(self):
        action = super().action_view_incoming_workers()
        action['context'] = {'default_main_visa_id': self.id}
        if len(self.allocation_ids) == 1:
            line = self.allocation_ids
            action['context'].update(default_allocation_id=line.id,
                                     default_nationality_id=line.nationality_id.id,
                                     default_job_title=line.job_title)
        return action


class VisaAllocation(models.Model):
    _name = 'manpower.visa.allocation'
    _description = 'Visa Allocation'
    _order = 'main_visa_id, id'

    main_visa_id = fields.Many2one('manpower.main.visa', string='Main Visa', required=True, ondelete='cascade', index=True)
    nationality_id = fields.Many2one('res.country', string='Nationality', required=True)
    job_title = fields.Char(string='Profession', required=True)
    origin = fields.Char(string='Issuing Mission / Origin', required=True)
    gender = fields.Selection([('male', 'Male'), ('female', 'Female')], string='Gender')
    religion = fields.Selection([('muslim', 'Muslim'), ('non_muslim', 'Non-Muslim')], string='Religion')
    worker_count = fields.Integer(string='Allocated Workers', required=True, default=1)
    capacity_revision = fields.Integer(readonly=True, default=0)
    worker_ids = fields.One2many('manpower.incoming.worker', 'allocation_id', string='Incoming Workers')
    assigned_count = fields.Integer(string='Assigned Workers', compute='_compute_counts')
    remaining_count = fields.Integer(string='Remaining Workers', compute='_compute_counts')

    @api.depends('nationality_id', 'job_title', 'origin')
    def _compute_display_name(self):
        for line in self:
            line.display_name = ' / '.join(filter(None, [line.nationality_id.name, line.job_title, line.origin]))

    @api.depends('worker_ids.status', 'worker_count')
    def _compute_counts(self):
        for line in self:
            line.assigned_count = len(line.worker_ids.filtered(lambda w: w.status not in EXCLUDED))
            line.remaining_count = max(line.worker_count - line.assigned_count, 0)

    @api.constrains('worker_count')
    def _check_quantity(self):
        for line in self:
            if line.worker_count <= 0 or line.worker_count < line.assigned_count:
                raise ValidationError(self.env._('Allocation quantity must be positive and cannot be below its assigned workers.'))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.main_visa_id.write({'allocations_reviewed': False})
        return lines

    def write(self, vals):
        if set(vals) & {'main_visa_id', 'nationality_id', 'job_title', 'origin'} and self.worker_ids:
            raise ValidationError(self.env._('An allocation with linked workers cannot change identity. Review worker assignments first.'))
        visas = self.main_visa_id
        result = super().write(vals)
        (visas | self.main_visa_id).write({'allocations_reviewed': False})
        return result

    def unlink(self):
        if self.worker_ids:
            raise ValidationError(self.env._('An allocation with linked workers cannot be deleted.'))
        visas = self.main_visa_id
        result = super().unlink()
        visas.write({'allocations_reviewed': False})
        return result


class IncomingWorker(models.Model):
    _inherit = 'manpower.incoming.worker'

    allocation_id = fields.Many2one('manpower.visa.allocation', string='Visa Allocation', ondelete='restrict', tracking=True, index=True)
    visa_origin = fields.Char(string='MOFA Origin', tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            visa = self.env['manpower.main.visa'].browse(vals.get('main_visa_id'))
            if visa.allocation_ids and not vals.get('allocation_id'):
                raise ValidationError(self.env._('Select a visa allocation for this worker.'))
        return super().create(vals_list)

    @api.onchange('allocation_id')
    def _onchange_allocation(self):
        if self.allocation_id:
            self.main_visa_id = self.allocation_id.main_visa_id
            self.nationality_id = self.allocation_id.nationality_id
            self.job_title = self.allocation_id.job_title

    @api.constrains('allocation_id', 'main_visa_id', 'nationality_id', 'status')
    def _check_allocation(self):
        allocations = self.allocation_id.sorted('id')
        if allocations:
            # Updating the lock row also forces a serialization retry when two
            # Odoo repeatable-read transactions reserve the last place together.
            self.env.cr.execute('SELECT id FROM manpower_visa_allocation WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(allocations.ids)])
            self.env.cr.execute('UPDATE manpower_visa_allocation SET capacity_revision = COALESCE(capacity_revision, 0) + 1 WHERE id IN %s', [tuple(allocations.ids)])
            allocations.invalidate_recordset()
        for worker in self:
            line = worker.allocation_id
            if not line:
                continue
            if line.main_visa_id != worker.main_visa_id or line.nationality_id != worker.nationality_id:
                raise ValidationError(self.env._('Worker nationality and Main Visa must match the selected allocation.'))
            if line.assigned_count > line.worker_count:
                raise ValidationError(self.env._('The selected visa allocation has no remaining capacity.'))
