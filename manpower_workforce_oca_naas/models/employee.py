from odoo import api, models, _
from odoo.exceptions import UserError

class HrEmployee(models.Model):
    _inherit='hr.employee'

    @api.model
    def _check_manpower_employee_ou_schema(self):
        field=self._fields.get('operating_unit_id')
        if not field or field.type!='many2one' or field.comodel_name!='operating.unit':
            raise UserError(_('Incompatible employee Operating Unit field. Expected operating_unit_id to reference operating.unit.'))
        return True
