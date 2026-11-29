from odoo import fields, models
from odoo.exceptions import UserError


class MofaMainVisa(models.Model):
    _inherit = 'manpower.mofa.import'

    def _lock_main_visa_review(self):
        self.ensure_one()
        self.check_access('write')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM manpower_mofa_import WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.state != 'parsed' or not self.detected_main_visa_number:
            raise UserError(self.env._('Parse and review the MOFA PDF first.'))

    def _link_existing_main_visa(self):
        visa = self.env['manpower.main.visa'].with_context(active_test=False).search(
            [('visa_number', '=', self.detected_main_visa_number)], limit=1)
        if visa:
            self.write({'main_visa_id': visa.id})
            self.action_match_allocations()
        return visa

    def action_review_main_visa(self):
        self._lock_main_visa_review()
        if self._link_existing_main_visa():
            return self._return_to_mofa()
        Review = self.env['manpower.main.visa.pdf.import']
        review = Review.search([('source_mofa_id', '=', self.id), ('state', '!=', 'done')], order='id desc', limit=1)
        if not review or review.file_data != self.pdf_file:
            review = Review.create({'file_data': self.pdf_file, 'file_name': self.pdf_filename or 'MOFA.pdf',
                                    'source_mofa_id': self.id})
            review.action_analyze()
        return {'type': 'ir.actions.act_window', 'res_model': Review._name,
                'res_id': review.id, 'view_mode': 'form', 'target': 'current'}

    def _return_to_mofa(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'current'}


class MainVisaReview(models.Model):
    _inherit = 'manpower.main.visa.pdf.import'

    source_mofa_id = fields.Many2one('manpower.mofa.import', string='Source MOFA Import',
                                     readonly=True, copy=False, ondelete='restrict')

    def write(self, vals):
        if 'source_mofa_id' in vals:
            raise UserError(self.env._('The source MOFA import cannot be changed.'))
        return super().write(vals)

    def action_create_main_visa(self):
        self.ensure_one()
        source = self.source_mofa_id
        if not source:
            return super().action_create_main_visa()
        source._lock_main_visa_review()
        self._lock()
        if self.file_data != source.pdf_file or self.visa_number != source.detected_main_visa_number:
            raise UserError(self.env._('The source PDF or visa number changed. Start a new Main Visa review from the MOFA import.'))
        # Serialize creation attempts by visa number, including different MOFA
        # batches. The existing UNIQUE(visa_number) remains the final safeguard.
        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s)', [int(self.visa_number)])
        if source._link_existing_main_visa():
            return source._return_to_mofa()
        if not self.full_allocation:
            raise UserError(self.env._('Confirm All Missions Included only after completing the full authorized allocation.'))
        super().action_create_main_visa()
        source.write({'main_visa_id': self.main_visa_id.id})
        source.action_match_allocations()
        return source._return_to_mofa()

    def action_return_to_mofa(self):
        self.ensure_one()
        self.source_mofa_id.check_access('read')
        return self.source_mofa_id._return_to_mofa()
