from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from .security import HEADCOUNT_TOKEN

CHATTER_FIELDS = {'message_follower_ids', 'message_partner_ids', 'message_main_attachment_id', 'activity_ids'}

class HousingLocation(models.Model):
    _name='manpower.housing.location'
    _description='Manpower Housing Location'
    _inherit=['mail.thread','mail.activity.mixin']
    _order='name'
    name=fields.Char(required=True, tracking=True)
    code=fields.Char(index=True)
    company_id=fields.Many2one('res.company', required=True, default=lambda s:s.env.company)
    active=fields.Boolean(default=True)
    employee_ids=fields.One2many('hr.employee','manpower_housing_id',string='Residents', groups='hr.group_hr_user')

class HousingAudit(models.Model):
    _name='manpower.housing.audit'
    _description='Housing Daily Headcount'
    _inherit=['mail.thread','mail.activity.mixin']
    _order='audit_date desc,id desc'
    name=fields.Char(default='New', readonly=True, copy=False)
    housing_id=fields.Many2one('manpower.housing.location',required=True,tracking=True)
    company_id=fields.Many2one(related='housing_id.company_id',store=True,index=True)
    audit_date=fields.Date(required=True, default=fields.Date.context_today)
    supervisor_id=fields.Many2one('res.users',default=lambda s:s.env.user,required=True)
    state=fields.Selection([('draft','Draft'),('done','Confirmed')],default='draft', tracking=True)
    line_ids=fields.One2many('manpower.housing.audit.line','audit_id',string='Headcount Lines')
    expected_count=fields.Integer(compute='_compute_counts')
    present_count=fields.Integer(compute='_compute_counts')
    absent_count=fields.Integer(compute='_compute_counts')
    notes=fields.Text()

    @api.depends('line_ids.presence')
    def _compute_counts(self):
        for audit in self:
            audit.expected_count=len(audit.line_ids)
            audit.present_count=len(audit.line_ids.filtered(lambda l:l.presence=='present'))
            audit.absent_count=len(audit.line_ids.filtered(lambda l:l.presence=='absent'))

    def _check_housing_access(self):
        hr = self.env.user.has_group('hr.group_hr_user')
        if not hr and not self.env.user.has_group('manpower_workforce.group_manpower_housing_supervisor'):
            raise AccessError(_('Housing supervisor permissions required.'))
        self.check_access('read')
        for audit in self:
            audit.housing_id.check_access('read')
            if audit.company_id not in self.env.companies:
                raise AccessError(_('Housing must belong to an active allowed company.'))
            if not hr and audit.housing_id not in self.env.user.sudo().manpower_housing_ids:
                raise AccessError(_('You cannot audit a housing location not assigned to you.'))

    def _lock_headcount(self):
        self.check_access('write')
        if self:
            self.flush_recordset()
            self.env.cr.execute('SELECT id FROM manpower_housing_audit WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.invalidate_recordset()
        self._check_housing_access()

    def _check_target_housing(self, housing):
        if not housing.exists():
            raise UserError(_('Select a housing location.'))
        housing.check_access('read')
        if housing.company_id not in self.env.companies:
            raise AccessError(_('Housing must belong to an active allowed company.'))
        if not self.env.user.has_group('hr.group_hr_user'):
            if (not self.env.user.has_group('manpower_workforce.group_manpower_housing_supervisor') or
                    housing not in self.env.user.sudo().manpower_housing_ids):
                raise AccessError(_('You cannot audit a housing location not assigned to you.'))

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(v) for v in vals_list]
        for vals in vals_list:
            housing=self.env['manpower.housing.location'].browse(vals.get('housing_id'))
            self._check_target_housing(housing)
            if (vals.get('state', 'draft') != 'draft' or vals.get('line_ids') or
                    vals.get('supervisor_id', self.env.uid) != self.env.uid or 'company_id' in vals):
                raise AccessError(_('Create a draft headcount, then use Generate Headcount and Confirm Audit.'))
            # Override context defaults as well as explicit client values.
            vals.update(state='draft', supervisor_id=self.env.uid, line_ids=[])
        records = super().create(vals_list)
        for record in records:
            super(HousingAudit, record).write({'name': 'HC-%06d' % record.id})
        return records

    def write(self, vals):
        self._lock_headcount()
        if any(a.state=='done' for a in self) and (set(vals)-CHATTER_FIELDS):
            raise UserError(_('Confirmed audits are immutable.'))
        allowed = {'audit_date', 'housing_id', 'notes', 'line_ids'} | CHATTER_FIELDS
        if self.env.context.get('_manpower_headcount') is HEADCOUNT_TOKEN:
            allowed.add('state')
        if set(vals) - allowed:
            raise AccessError(_('Use the headcount actions; audit identity and status cannot be edited directly.'))
        if 'housing_id' in vals:
            if any(a.line_ids for a in self):
                raise UserError(_('Housing cannot change after headcount lines are generated.'))
            self._check_target_housing(self.env['manpower.housing.location'].browse(vals['housing_id']))
        return super().write(vals)

    def unlink(self):
        raise UserError(_('Housing audits are retained for history.'))

    def action_generate(self):
        self._lock_headcount()
        for audit in self:
            if audit.state!='draft':
                raise UserError(_('Only draft audits can be generated.'))
            if audit.line_ids:
                raise UserError(_('Audit already has lines; do not overwrite a headcount.'))
            # Access and company checks run before this narrowly scoped read.
            # No employee ACL is granted to supervisors; only snapshots are exposed.
            employees=self.env['hr.employee'].sudo().search([
                ('employee_type','=','worker'),('active','=',True),
                ('manpower_housing_id','=',audit.housing_id.id),
                ('company_id','=',audit.company_id.id)])
            self.env['manpower.housing.audit.line'].with_context(_manpower_headcount=HEADCOUNT_TOKEN).create([
                {'audit_id':audit.id,'employee_id':e.id} for e in employees])
        return True

    def action_confirm(self):
        self._lock_headcount()
        for audit in self:
            if audit.state!='draft' or not audit.line_ids:
                raise UserError(_('Generate a draft headcount before confirmation.'))
            if any(line.presence=='pending' for line in audit.line_ids):
                raise UserError(_('Record a presence result for every worker.'))
            if any(l.presence=='absent' and not (l.notes or '').strip() for l in audit.line_ids):
                raise UserError(_('Explain every recorded absence.'))
            for line in audit.line_ids.filtered('became_willing'):
                if line.presence!='present':
                    raise UserError(_('Only a physically present worker can confirm willingness.'))
                # Recheck current assignment before the only elevated mutation.
                emp = line.sudo().employee_id
                self.env.cr.execute('SELECT id FROM hr_employee WHERE id = %s FOR UPDATE', [emp.id])
                emp.invalidate_recordset()
                if (not emp.active or emp.employee_type != 'worker' or
                        emp.manpower_housing_id != audit.housing_id or emp.company_id != audit.company_id):
                    raise UserError(_('Worker does not belong to the selected housing and company.'))
                emp.with_context(_manpower_headcount=HEADCOUNT_TOKEN).action_mark_willing()
            audit.with_context(_manpower_headcount=HEADCOUNT_TOKEN).write({'state':'done'})
            audit.message_post(body=_('Daily headcount confirmed: %(present)s present, %(absent)s absent.',
                present=audit.present_count,absent=audit.absent_count))
        return True

class HousingAuditLine(models.Model):
    _name='manpower.housing.audit.line'
    _description='Housing Headcount Line'
    _order='id'
    audit_id=fields.Many2one('manpower.housing.audit',required=True,ondelete='cascade',index=True)
    company_id=fields.Many2one(related='audit_id.company_id',store=True)
    employee_id=fields.Many2one('hr.employee',required=True,ondelete='restrict', groups='hr.group_hr_user')
    snapshot_name=fields.Char(string='Worker at Audit Creation',readonly=True)
    snapshot_willingness=fields.Selection([
        ('willing','Willing to Work'),('refusing','Refusing to Work'),('review','Under Review')],readonly=True)
    snapshot_marketing=fields.Selection([('ready','Ready for Marketing'),('blocked','Not Ready')],readonly=True)
    presence=fields.Selection([('pending','Not Checked'),('present','Present'),('absent','Absent')],default='pending',required=True)
    became_willing=fields.Boolean(string='Now Willing to Work')
    notes=fields.Char(string='Observation / Absence Reason')
    _unique_employee_audit=models.Constraint('UNIQUE(audit_id, employee_id)','Worker may appear only once in each audit.')

    def write(self,vals):
        self.check_access('write')
        self.mapped('audit_id')._lock_headcount()
        if any(line.audit_id.state=='done' for line in self):
            raise UserError(_('Confirmed audit lines cannot be changed.'))
        if set(vals) - {'presence','became_willing','notes'}:
            raise UserError(_('Audit snapshots cannot be replaced.'))
        self.mapped('audit_id')._check_housing_access()
        return super().write(vals)

    @api.model_create_multi
    def create(self,vals_list):
        if self.env.context.get('_manpower_headcount') is not HEADCOUNT_TOKEN:
            raise AccessError(_('Use Generate Headcount to create worker snapshots.'))
        audits=self.env['manpower.housing.audit'].browse([v['audit_id'] for v in vals_list])
        audits._lock_headcount()
        if any(a.state!='draft' for a in audits):
            raise UserError(_('Cannot add lines to a confirmed audit.'))
        vals_list = [dict(v) for v in vals_list]
        for vals in vals_list:
            audit=self.env['manpower.housing.audit'].browse(vals['audit_id'])
            emp=self.env['hr.employee'].sudo().browse(vals['employee_id'])
            if not emp.active or emp.manpower_housing_id!=audit.housing_id or emp.company_id!=audit.company_id or emp.employee_type!='worker':
                raise UserError(_('Worker does not belong to the selected housing and company.'))
            vals.update(snapshot_name=emp.name, snapshot_willingness=emp.manpower_willingness or 'review',
                        snapshot_marketing=emp.manpower_marketing_status, presence='pending', became_willing=False)
        # Restricted employee_id is set only by this private, validated path.
        return super(HousingAuditLine, self.sudo()).create(vals_list)

    def unlink(self):
        raise UserError(_('Housing audits are retained for history.'))
