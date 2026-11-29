from odoo import api, fields, models


class RecruitmentAgency(models.Model):
    _name = 'manpower.recruitment.agency'
    _description = 'Recruitment Agency'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _inherits = {'res.partner': 'partner_id'}
    _order = 'name'

    partner_id = fields.Many2one(
        'res.partner',
        string='Contact',
        required=True,
        ondelete='cascade',
        auto_join=True,
    )
    agency_code = fields.Char(string='Agency Code / License No.', index=True, tracking=True)
    contact_person = fields.Char(string='Contact Person', tracking=True)
    _agency_code_unique = models.Constraint(
        'UNIQUE(agency_code)',
        'Agency Code / License No. must be unique.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault('company_type', 'company')
            vals.setdefault('is_company', True)
        return super().create(vals_list)
