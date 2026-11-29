from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from .security import HEADCOUNT_TOKEN, RECEPTION_TOKEN

class Employee(models.Model):
    _inherit = 'hr.employee'

    manpower_willingness = fields.Selection([
        ('willing','Willing to Work'),('refusing','Refusing to Work'),
        ('review','Under Review')], string='Work Willingness',
        default='review', tracking=True, copy=False, groups='hr.group_hr_user,manpower_workforce.group_manpower_housing_supervisor')
    manpower_hr_cleared = fields.Boolean(string='HR Readiness Clearance',
        groups='hr.group_hr_user', default=False, copy=False, tracking=True)
    manpower_housing_id = fields.Many2one('manpower.housing.location',
        string='Housing Location', tracking=True, index=True, check_company=True,
        groups='hr.group_hr_user,manpower_workforce.group_manpower_housing_supervisor')
    manpower_marketing_status = fields.Selection([
        ('ready','Ready for Marketing'),('blocked','Not Ready')],
        string='Marketing Availability', compute='_compute_marketing_status',
        search='_search_marketing_status')
    manpower_marketing_blockers = fields.Char(string='Readiness Issues',
        compute='_compute_marketing_status')

    def _is_hr_ready(self):
        self.ensure_one()
        # Recruitment onboarding controls readiness on its own model extension.
        # Existing workers can receive separate HR clearance after verification.
        if 'manpower_recruitment_status' in self._fields and self.manpower_recruitment_status:
            return self.manpower_recruitment_status == 'ready'
        return bool(self.manpower_hr_cleared)

    @api.depends('employee_type','active','manpower_willingness','manpower_hr_cleared',
                 'manpower_housing_id','company_id')
    def _compute_marketing_status(self):
        for employee in self:
            blockers=[]
            if employee.employee_type != 'worker':
                blockers.append(_('Not classified as a manpower worker'))
            if not employee.active:
                blockers.append(_('Employee record is inactive'))
            if employee.manpower_willingness != 'willing':
                blockers.append(_('Worker has not confirmed willingness to work'))
            if not employee._is_hr_ready():
                blockers.append(_('HR onboarding/readiness clearance is missing'))
            # This is a readiness signal, not booking availability; pending leave,
            # compliance and assignment integrations must add their own gates.
            employee.manpower_marketing_status = 'blocked' if blockers else 'ready'
            employee.manpower_marketing_blockers = '; '.join(blockers)

    def _search_marketing_status(self, operator, value):
        # Non-stored status: intentionally avoid incorrect database search domains.
        if operator not in ('=', '!=') or value not in ('ready','blocked'):
            raise UserError(_('Unsupported marketing status filter'))
        matches=self.search([('employee_type','=','worker')]).filtered(
            lambda e:e.manpower_marketing_status==value).ids
        return [('id','in' if operator=='=' else 'not in',matches)]

    def action_mark_willing(self):
        internal = self.env.context.get('_manpower_headcount') is HEADCOUNT_TOKEN
        if not internal and not self.env.user.has_group('hr.group_hr_user'):
            raise AccessError(_('Supervisors must update willingness through a confirmed headcount.'))
        if not internal:
            self.check_access('write')
        for emp in self:
            if emp.employee_type != 'worker':
                raise UserError(_('Only manpower workers may use this action.'))
            emp.write({'manpower_willingness':'willing'})
            emp.message_post(body=_('Worker confirmed willingness to work during housing review. Marketing eligibility: %(result)s. %(issues)s',
                                    result=emp.manpower_marketing_status,issues=emp.manpower_marketing_blockers or ''))
        return True

    def write(self, vals):
        if 'manpower_hr_cleared' in vals and not self.env.user.has_group('hr.group_hr_user'):
            raise AccessError(_('Only HR can approve worker readiness clearance.'))
        if ('manpower_willingness' in vals and
                self.env.context.get('_manpower_headcount') is not HEADCOUNT_TOKEN and
                not self.env.user.has_group('hr.group_hr_user')):
            raise AccessError(_('Supervisors must update willingness through a confirmed headcount.'))
        if ('manpower_housing_id' in vals and not self.env.user.has_group('hr.group_hr_user')
                and self.env.context.get('_reception_token') is not RECEPTION_TOKEN):
            raise AccessError(_('Only HR can change worker housing location in this release.'))
        return super().write(vals)

class Users(models.Model):
    _inherit='res.users'

    def _get_invalidation_fields(self):
        # Assignment changes must invalidate cached housing/headcount rule domains.
        return super()._get_invalidation_fields() | {'manpower_housing_ids'}

    manpower_housing_ids=fields.Many2many('manpower.housing.location',
        'manpower_housing_user_rel','user_id','housing_id',string='Assigned Housing Locations',
        groups='base.group_system',
        )

    def write(self, vals):
        if 'manpower_housing_ids' in vals and not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Only a Settings administrator can assign supervisor housing.'))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if any('manpower_housing_ids' in vals for vals in vals_list) and not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Only a Settings administrator can assign supervisor housing.'))
        return super().create(vals_list)
