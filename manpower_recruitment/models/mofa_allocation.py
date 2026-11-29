from odoo import api, fields, models
from odoo.exceptions import ValidationError, UserError
from .muqeem_parser import arabic_key

ALIASES = {'الهند': 'IN', 'نيبال': 'NP', 'الفلبين': 'PH', 'سريلانكا': 'LK',
           'الاردن': 'JO', 'باكستان': 'PK', 'بنجلاديش': 'BD', 'بنغلاديش': 'BD',
           'اثيوبيا': 'ET', 'المغرب': 'MA', 'morocco': 'MA'}


def mission_key(value, country_code):
    key = arabic_key(value)
    # The Morocco authorization names the mission country, while its issued
    # worker table names Rabat. Restrict equivalence to Morocco allocations.
    if country_code == 'MA' and key in {'المغرب', 'morocco', 'الرباط', 'rabat'}:
        return 'ma-rabat'
    return key


class MofaImport(models.Model):
    _inherit = 'manpower.mofa.import'

    def action_match_allocations(self):
        for batch in self:
            if batch.state == 'done':
                raise UserError(self.env._('Imported audit batches cannot be rematched.'))
            for line in batch.line_ids:
                country = self.env['res.country']
                source = arabic_key(line.nationality_text)
                if source:
                    code = ALIASES.get(source)
                    if code:
                        country = country.search([('code', '=', code)], limit=1)
                    else:
                        languages = self.env['res.lang'].search([]).mapped('code')
                        countries = country.search([])
                        country = countries.filtered(lambda c: any(arabic_key(c.with_context(lang=lang).name) == source for lang in languages))
                matches = batch.main_visa_id.allocation_ids.filtered(
                    lambda a: len(country) == 1 and a.nationality_id == country
                    and arabic_key(a.job_title) == arabic_key(line.source_job_title)
                    and mission_key(a.origin, country.code) == mission_key(line.source_origin, country.code))
                line.write({'nationality_id': country.id if len(country) == 1 else False,
                            'allocation_id': matches.id if len(matches) == 1 else False,
                            'allocation_reviewed': len(matches) == 1})
        return True

    def action_import_workers(self):
        for batch in self:
            if not batch.main_visa_id.allocations_reviewed:
                raise UserError(self.env._('Review and confirm the Main Visa allocations before importing workers.'))
            for line in batch.line_ids:
                line._validated_allocation()
        return super().action_import_workers()


class MofaImportLine(models.Model):
    _inherit = 'manpower.mofa.import.line'

    nationality_text = fields.Char(string='Nationality from PDF', readonly=True)
    nationality_id = fields.Many2one('res.country', string='Worker Nationality')
    source_job_title = fields.Char(string='Profession from PDF', readonly=True)
    source_origin = fields.Char(string='Origin from PDF', readonly=True)
    allocation_id = fields.Many2one('manpower.visa.allocation', string='Visa Allocation', ondelete='restrict')
    allocation_reviewed = fields.Boolean(string='Allocation Reviewed')

    @api.onchange('nationality_id', 'allocation_id')
    def _onchange_allocation_choice(self):
        self.allocation_reviewed = False

    def _validated_allocation(self):
        self.ensure_one()
        line = self.allocation_id
        if not line or not self.allocation_reviewed or not self.nationality_id:
            raise ValidationError(self.env._('Select the worker nationality and allocation, then mark Allocation Reviewed.'))
        if line.main_visa_id != self.import_id.main_visa_id or line.nationality_id != self.nationality_id:
            raise ValidationError(self.env._('The allocation must belong to this Main Visa and match the worker nationality.'))
        code = ALIASES.get(arabic_key(self.nationality_text))
        if code and code != self.nationality_id.code:
            raise ValidationError(self.env._('The selected nationality conflicts with the nationality printed in the PDF.'))
        return line
