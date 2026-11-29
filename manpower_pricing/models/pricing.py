import json
from decimal import Decimal

from odoo import api, fields, models, _, Command
from odoo.exceptions import AccessError, UserError, ValidationError

from ..engine import calculate, dec, money, VERSION

_TOKEN = object()
_GROUP = 'manpower_pricing.group_manager'
_INPUTS = {'name', 'company_id', 'calculation_date', 'rate_id', 'profession_id', 'country_id',
           'request_type', 'quantity', 'months', 'salary_mode', 'gross_input', 'basic_input',
           'food_input', 'housing', 'transport', 'overtime', 'hard_work', 'other', 'leave_days',
           'driving', 'saudization', 'client_eos', 'client_vacation', 'client_ticket',
           'client_recruitment', 'insurance_tier', 'profit', 'discount', 'manual_unit', 'tax_id', 'baladia', 'fee_adjustment', 'adjustment_reason'}
RATE_DEFAULTS = dict(visa_total=2000, salary_floor=1000, iqama=54, hrdf=808,
                     medical=3, insurance=30, bank=8, stamp=0, linkage=20, overhead=150,
                     driving_total=8150, driving_threshold=1200, driving_high=54.20,
                     gosi_percent=2, saudization=600, om_coverage=1200, om_commission=200,
                     default_ticket=2500, baladia=100)


def _manager(env):
    if not env.su and not env.user.has_group(_GROUP):
        raise AccessError(env._('Pricing Manager permission is required.'))


def _lock(records):
    records.check_access('write')
    records.env.cr.execute('SELECT id FROM "%s" WHERE id IN %%s ORDER BY id FOR UPDATE' % records._table,
                           [tuple(records.ids) or (0,)])
    records.invalidate_recordset()


def _json(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True,
                      default=lambda x: str(x) if isinstance(x, (Decimal,)) else str(x))


class Profession(models.Model):
    _name = 'manpower.pricing.profession'
    _description = 'Pricing Profession'
    name = fields.Char(required=True, translate=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    general_labor = fields.Boolean(string='General Laborer Salary Cap Applies')
    active = fields.Boolean(default=True)


class RateVersion(models.Model):
    _name = 'manpower.pricing.rate'
    _description = 'Pricing Rate Version'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(required=True, default='Naas approved v1.0 — 29 November 2026')
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection([('draft', 'Draft'), ('frozen', 'Frozen for Testing')], default='draft', readonly=True)
    effective_from = fields.Date(required=True, default=fields.Date.context_today)
    effective_to = fields.Date()
    source = fields.Char(required=True, default='Naas approved workbook v1.0; Osama; 29 November 2026')
    country_ids = fields.One2many('manpower.pricing.country', 'rate_id', string='Country Costs')
    visa_total = fields.Monetary(default=2000, string='Visa or Transfer Total')
    salary_floor = fields.Monetary(default=1000)
    iqama = fields.Monetary(default=54)
    hrdf = fields.Monetary(default=808, string='HRDF')
    medical = fields.Monetary(default=3)
    insurance = fields.Monetary(default=30)
    bank = fields.Monetary(default=8)
    stamp = fields.Monetary(default=0)
    linkage = fields.Monetary(default=20)
    overhead = fields.Monetary(default=150)
    driving_total = fields.Monetary(default=8150)
    driving_threshold = fields.Monetary(default=1200)
    driving_high = fields.Monetary(default=54.20, string='Driving Monthly Above Threshold')
    gosi_percent = fields.Float(default=2, digits=(16, 2), string='GOSI Percent')
    saudization = fields.Monetary(default=600)
    om_coverage = fields.Monetary(default=1200, string='O&M Coverage')
    om_commission = fields.Monetary(default=200, string='O&M Commission')
    baladia = fields.Monetary(default=100, string='Baladia Monthly Cost')
    default_ticket = fields.Monetary(default=2500, string='Default Flight Total')

    @api.constrains(*RATE_DEFAULTS, 'effective_from', 'effective_to', 'company_id')
    def _validate(self):
        for rec in self:
            if rec.currency_id.name != 'SAR':
                raise ValidationError(_('Phase 1 supports SAR companies only.'))
            if any(not dec(rec[f]).is_finite() or dec(rec[f]) < 0 for f in RATE_DEFAULTS):
                raise ValidationError(_('Rates must be finite and non-negative.'))
            if rec.gosi_percent > 100:
                raise ValidationError(_('GOSI percent cannot exceed 100.'))
            if rec.effective_to and rec.effective_to < rec.effective_from:
                raise ValidationError(_('The end date cannot precede the start date.'))

    @api.model_create_multi
    def create(self, vals_list):
        _manager(self.env)
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft' or self.env.context.get('default_state', 'draft') != 'draft':
                raise UserError(_('Create a draft rate version first.'))
        return super().create(vals_list)

    def write(self, vals):
        _manager(self.env)
        _lock(self)
        if any(r.state == 'frozen' for r in self):
            raise UserError(_('Frozen rate versions cannot change. Create a new version.'))
        if 'state' in vals and self.env.context.get('_pricing_token') is not _TOKEN:
            raise UserError(_('Use Freeze for Testing.'))
        return super().write(vals)

    def unlink(self):
        _manager(self.env)
        _lock(self)
        if any(r.state == 'frozen' for r in self):
            raise UserError(_('Frozen rate versions cannot be deleted.'))
        return super().unlink()

    def action_freeze(self):
        _manager(self.env)
        self.ensure_one()
        self.with_context(_pricing_token=_TOKEN).write({'state': 'frozen'})

    def action_load_reference_countries(self):
        _manager(self.env)
        self.ensure_one()
        _lock(self)
        if self.state != 'draft':
            raise UserError(_('Reference country rows can only be loaded into a draft.'))
        for code, amount in [('IN', 0), ('PK', 0), ('BD', 0), ('NP', 0), ('ID', 4500), ('PH', 2500), ('LK', 4500), ('EG', 0), ('SD', 0), ('UG', 0), ('YE', 0)]:
            country = self.env['res.country'].search([('code', '=', code)], limit=1)
            if country and country not in self.country_ids.country_id:
                self.env['manpower.pricing.country'].create({
                    'rate_id': self.id, 'country_id': country.id,
                    'ticket_total': 2500, 'recruitment_total': amount})


class CountryCost(models.Model):
    _name = 'manpower.pricing.country'
    _description = 'Pricing Country Cost'
    _check_company_auto = True
    rate_id = fields.Many2one('manpower.pricing.rate', required=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='rate_id.company_id', store=True)
    currency_id = fields.Many2one(related='rate_id.currency_id')
    country_id = fields.Many2one('res.country', required=True)
    ticket_total = fields.Monetary(default=2500)
    recruitment_total = fields.Monetary(default=0)
    _unique_country = models.Constraint('UNIQUE(rate_id, country_id)', 'One country cost per rate version is allowed.')

    def _guard(self, rates):
        _manager(self.env)
        _lock(rates)
        if any(r.state != 'draft' for r in rates):
            raise UserError(_('Country costs on frozen rate versions cannot change.'))

    @api.model_create_multi
    def create(self, vals_list):
        if any(set(v) - {'rate_id', 'country_id', 'ticket_total', 'recruitment_total'} for v in vals_list):
            raise AccessError(_('Only country cost inputs may be supplied.'))
        rates = self.env['manpower.pricing.rate'].browse([
            v.get('rate_id') or self.env.context.get('default_rate_id') for v in vals_list])
        self._guard(rates)
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) - {'rate_id', 'country_id', 'ticket_total', 'recruitment_total'}:
            raise AccessError(_('Only country cost inputs may be supplied.'))
        self.check_access('write')
        self._guard(self.rate_id | self.env['manpower.pricing.rate'].browse(vals.get('rate_id', [])))
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        self._guard(self.rate_id)
        return super().unlink()

    @api.constrains('ticket_total', 'recruitment_total')
    def _validate(self):
        for rec in self:
            if dec(rec.ticket_total) < 0 or dec(rec.recruitment_total) < 0:
                raise ValidationError(_('Country costs cannot be negative.'))


class Worksheet(models.Model):
    _name = 'manpower.pricing.worksheet'
    _description = 'Internal Pricing Worksheet'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(required=True, default='New pricing test')
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    calculation_date = fields.Date(default=fields.Date.context_today, required=True)
    rate_id = fields.Many2one('manpower.pricing.rate', required=True, check_company=True)
    profession_id = fields.Many2one('manpower.pricing.profession', required=True, check_company=True)
    country_id = fields.Many2one('res.country', required=True)
    request_type = fields.Selection([('normal', 'Normal'), ('om', 'Operation and Maintenance'),
                                    ('transfer', 'Sponsorship Transfer'), ('lump', 'Lump Sum')], required=True, default='normal')
    quantity = fields.Integer(default=1, required=True, string='Workers')
    months = fields.Integer(default=24, required=True, string='Duration in Months')
    salary_mode = fields.Selection([('gross', 'Gross Entry'), ('manual', 'Manual Breakdown')], default='gross', required=True)
    gross_input = fields.Monetary(default=1000, string='Entered Gross Salary')
    basic_input = fields.Monetary(string='Manual Basic Salary')
    food_input = fields.Monetary(string='Manual Food Allowance')
    housing = fields.Monetary(default=0)
    transport = fields.Monetary(default=0)
    overtime = fields.Monetary(default=0)
    hard_work = fields.Monetary(default=0)
    other = fields.Monetary(default=0)
    gross = fields.Monetary(compute='_salary', string='Gross Salary')
    basic = fields.Monetary(compute='_salary', string='Basic Salary')
    food = fields.Monetary(compute='_salary', string='Food Allowance')
    leave_days = fields.Integer(default=21, required=True, string='Annual Leave Days')
    driving = fields.Boolean(string='Include Driving Licence')
    baladia = fields.Boolean(string='Include Baladia Health Card')
    fee_adjustment = fields.Monetary(string='Authorized Monthly Fee Adjustment', copy=False)
    adjustment_reason = fields.Text(string='Adjustment Reason', copy=False)
    adjustment_user_id = fields.Many2one('res.users', readonly=True, copy=False, string='Adjustment Recorded By')
    adjustment_date = fields.Datetime(readonly=True, copy=False, string='Adjustment Recorded On')
    saudization = fields.Boolean(string='Include Ordinary Saudization')
    client_eos = fields.Boolean(string='Client Bears EOS')
    client_vacation = fields.Boolean(string='Client Bears Vacation')
    client_ticket = fields.Boolean(string='Client Bears Ticket')
    client_recruitment = fields.Boolean(string='Client Bears Recruitment')
    insurance_tier = fields.Selection([('vip', 'VIP'), ('a', 'A'), ('b', 'B'), ('c', 'C')], default='c', string='Insurance Tier — Informational')
    profit = fields.Float(default=10, digits=(16, 2), string='Profit Percent')
    discount = fields.Float(default=0, digits=(16, 2), string='Discount Percent')
    manual_unit = fields.Monetary(string='Lump Sum Monthly Unit Price')
    tax_id = fields.Many2one('account.tax', required=True, check_company=True, string='Sales VAT')
    last_run_id = fields.Many2one('manpower.pricing.run', readonly=True, copy=False, ondelete='restrict', check_company=True)
    run_ids = fields.One2many('manpower.pricing.run', 'worksheet_id', readonly=True, copy=False)
    state = fields.Selection([('draft', 'Needs Calculation'), ('calculated', 'Calculated — Test Only')], default='draft', readonly=True, copy=False)
    warnings = fields.Text(related='last_run_id.warnings')
    unit_price = fields.Monetary(related='last_run_id.unit_price')
    monthly_total = fields.Monetary(related='last_run_id.monthly_total')
    tax_total = fields.Monetary(related='last_run_id.tax_total')
    monthly_inclusive = fields.Monetary(related='last_run_id.monthly_inclusive')
    contract_total = fields.Monetary(related='last_run_id.contract_total')
    margin_percent = fields.Float(related='last_run_id.margin_percent')

    @api.depends('salary_mode', 'gross_input', 'basic_input', 'food_input', 'country_id',
                 'housing', 'transport', 'overtime', 'hard_work', 'other')
    def _salary(self):
        for rec in self:
            allowances = sum((money(rec[f]) for f in ('housing', 'transport', 'overtime', 'hard_work', 'other')), Decimal('0'))
            if rec.salary_mode == 'manual':
                rec.food = money(rec.food_input)
                rec.basic = money(rec.basic_input)
                rec.gross = money(rec.food_input) + money(rec.basic_input) + allowances
            else:
                rec.food = 300 if rec.country_id.code == 'PH' else 200
                rec.gross = money(rec.gross_input)
                rec.basic = money(rec.gross_input) - dec(rec.food) - allowances

    @api.onchange('gross_input', 'country_id')
    def _onchange_gross_defaults(self):
        for rec in self:
            if rec.salary_mode == 'gross':
                rec.basic_input = rec.basic
                rec.food_input = rec.food

    @api.onchange('basic_input', 'food_input', 'housing', 'transport', 'overtime', 'hard_work', 'other')
    def _onchange_manual_components(self):
        for rec in self:
            if rec.salary_mode == 'gross' and (money(rec.basic_input) != money(rec.basic) or money(rec.food_input) != money(rec.food)):
                rec.salary_mode = 'manual'

    def _adjustment_values(self, vals, creating=False):
        vals = dict(vals)
        keys = {'fee_adjustment', 'adjustment_reason'}
        supplied = keys & vals.keys()
        if creating:
            for key in keys:
                if key not in vals and self.env.context.get('default_' + key):
                    vals[key] = self.env.context['default_' + key]
            supplied = keys & vals.keys()
        if supplied:
            # Harmless zero/empty defaults are allowed; actual overrides require a manager.
            if not creating or vals.get('fee_adjustment') or vals.get('adjustment_reason'):
                _manager(self.env)
            amount = money(vals.get('fee_adjustment', 0 if creating else self.fee_adjustment))
            reason = vals.get('adjustment_reason', '' if creating else self.adjustment_reason) or ''
            if (amount or (not creating and self.fee_adjustment)) and not reason.strip():
                raise UserError(_('Enter a reason for the fee adjustment or its removal.'))
            vals.update(adjustment_user_id=self.env.uid, adjustment_date=fields.Datetime.now())
        return vals

    def _commercial_guard(self, vals, creating=False):
        if self.env.su or self.env.user.has_group(_GROUP):
            return
        for key, default in [('profit', 10), ('discount', 0)]:
            if key in vals and (not creating or money(vals[key]) != money(default)):
                raise AccessError(_('Only Pricing Managers can change profit and discount.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if set(vals) - _INPUTS:
                raise AccessError(_('Only worksheet inputs may be supplied.'))
            for key in ('state', 'last_run_id', 'run_ids'):
                if key in vals or self.env.context.get('default_' + key):
                    raise AccessError(_('Calculation results are system-generated.'))
            self._commercial_guard({**{k: self.env.context.get('default_' + k, d) for k, d in [('profit', 10), ('discount', 0)]}, **vals}, True)
        clean = []
        for vals in vals_list:
            if any(self.env.context.get('default_' + key) for key in ('adjustment_user_id', 'adjustment_date')):
                raise AccessError(_('Adjustment audit fields are system-generated.'))
            vals = dict(vals)
            country = self.env['res.country'].browse(vals.get('country_id') or self.env.context.get('default_country_id'))
            food = 300 if country.code == 'PH' else 200
            if vals.get('salary_mode', 'gross') == 'gross':
                basic = vals.get('gross_input', 1000) - food - sum(vals.get(f, 0) for f in ('housing','transport','overtime','hard_work','other'))
                if 'salary_mode' not in vals and (money(vals.get('basic_input', basic)) != money(basic) or money(vals.get('food_input', food)) != money(food)):
                    vals['salary_mode'] = 'manual'
                vals.setdefault('food_input', food)
                vals.setdefault('basic_input', basic)
            clean.append(self._adjustment_values(vals, creating=True))
        return super().create(clean)

    def write(self, vals):
        _lock(self)
        if self.env.context.get('_pricing_token') is _TOKEN:
            return super().write(vals)
        if set(vals) - _INPUTS:
            raise AccessError(_('Only worksheet inputs may be supplied.'))
        if {'state', 'last_run_id', 'run_ids'} & vals.keys():
            raise AccessError(_('Calculation results are system-generated.'))
        self._commercial_guard(vals)
        if len(self) > 1:
            for rec in self:
                rec.write(vals)
            return True
        vals = self._adjustment_values(vals)
        components = {'basic_input', 'food_input', 'housing', 'transport', 'overtime', 'hard_work', 'other'}
        if self.salary_mode == 'gross' and {'gross_input', 'country_id'} & vals.keys() and vals.get('salary_mode', 'gross') == 'gross':
            country = self.env['res.country'].browse(vals.get('country_id', self.country_id.id))
            food = 300 if country.code == 'PH' else 200
            basic = money(vals.get('gross_input', self.gross_input)) - food - sum(money(vals.get(f, self[f])) for f in ('housing','transport','overtime','hard_work','other'))
            if money(vals.get('basic_input', basic)) == money(basic) and money(vals.get('food_input', food)) == money(food):
                vals.update(salary_mode='gross', basic_input=float(basic), food_input=food)
        if self.salary_mode == 'gross' and components & vals.keys() and vals.get('salary_mode') != 'gross':
            vals = dict(vals)
            vals.setdefault('basic_input', self.basic)
            vals.setdefault('food_input', self.food)
            vals['salary_mode'] = 'manual'
        if 'company_id' in vals and self.run_ids:
            raise UserError(_('A worksheet with calculation history cannot change company.'))
        vals = dict(vals, state='draft', last_run_id=False)
        return super().write(vals)

    def unlink(self):
        _lock(self)
        if self.run_ids:
            raise UserError(_('Worksheets with calculation history cannot be deleted.'))
        return super().unlink()

    def action_reset_salary(self):
        for rec in self:
            rec.write({'gross_input': rec.gross, 'salary_mode': 'gross', 'basic_input': 0, 'food_input': 0})

    def action_calculate(self):
        self.ensure_one()
        _lock(self)
        rate = self.rate_id
        rate.check_access('read')
        if rate.state != 'frozen':
            raise UserError(_('Freeze the selected rate version for testing first.'))
        if self.company_id != rate.company_id or self.profession_id.company_id != self.company_id:
            raise UserError(_('The worksheet, profession and rates must belong to the same company.'))
        if self.company_id not in self.env.companies or self.currency_id.name != 'SAR':
            raise AccessError(_('Use an allowed SAR company.'))
        if not self.profession_id.active:
            raise UserError(_('Choose an active pricing profession.'))
        if self.calculation_date < rate.effective_from or (rate.effective_to and self.calculation_date > rate.effective_to):
            raise UserError(_('The rate version does not cover the calculation date.'))
        if self.profession_id.general_labor and self.country_id.code in ('IN', 'BD', 'NP') and self.gross > 800:
            if not self.env.user.has_group('manpower_pricing.group_adjustment') and not self.env.su:
                raise UserError(_('General Laborer gross salary is capped at SAR 800 for this nationality.'))
        if any(dec(self[f]) < 0 for f in ('housing', 'transport', 'overtime', 'hard_work', 'other', 'basic', 'food')):
            raise UserError(_('Salary components cannot be negative.'))
        tax = self.tax_id
        tax.check_access('read')
        if (not tax.active or tax.company_id != self.company_id or tax.amount_type != 'percent'
                or money(tax.amount) != Decimal('15.00') or tax.price_include or tax.type_tax_use != 'sale'):
            raise UserError(_('Select an active, price-excluded 15% sales VAT for this company.'))
        country_rate = rate.country_ids.filtered(lambda c: c.country_id == self.country_id)
        ticket = country_rate.ticket_total if country_rate else rate.default_ticket
        recruitment = country_rate.recruitment_total if country_rate else 0
        data = {f: self[f] for f in ('request_type', 'quantity', 'months', 'gross', 'basic', 'housing', 'leave_days',
                                     'driving', 'saudization', 'client_eos', 'client_vacation', 'client_ticket',
                                     'client_recruitment', 'profit', 'discount', 'manual_unit', 'baladia', 'fee_adjustment')}
        data.update(ticket_total=ticket, recruitment_total=recruitment)
        rates = {f: rate[f] for f in RATE_DEFAULTS}
        try:
            result = calculate(data, rates)
        except (ValueError, ArithmeticError) as err:
            raise UserError(_(str(err))) from err
        taxes = tax.compute_all(float(result['unit']), currency=self.currency_id,
                                quantity=self.quantity, rounding_method='round_per_line')
        monthly = money(taxes['total_excluded'])
        inclusive = money(taxes['total_included'])
        contract_taxes = tax.compute_all(float(result['unit']), currency=self.currency_id,
                                        quantity=self.quantity*self.months, rounding_method='round_per_line')
        warnings = [_('Internal test estimate using Naas approved v1.0 rules. No quotation, approval or invoice is created.')]
        if self.request_type != 'transfer' and not self.client_recruitment and not recruitment:
            warnings.append(_('Country recruitment fee is 0.00 SAR. Review the cost breakdown.'))
        if result['requires_approval']:
            warnings.append(_('Below-cost or negative-markup scenario: executive approval would be required. Phase 1 cannot approve it.'))
        snapshot = dict(fee_adjustment_audit={'amount': self.fee_adjustment, 'reason': self.adjustment_reason, 'user_id': self.adjustment_user_id.id, 'date': self.adjustment_date}, inputs=data, rates=rates, rate_id=rate.id, rate_name=rate.name, rate_source=rate.source,
                        profession=self.profession_id.name, general_labor=self.profession_id.general_labor,
                        country=self.country_id.code, salary_mode=self.salary_mode, insurance_tier=self.insurance_tier,
                        salary_components={f: self[f] for f in ('gross', 'basic', 'food', 'housing', 'transport', 'overtime', 'hard_work', 'other')},
                        company=self.company_id.name, currency=self.currency_id.name, calculation_date=self.calculation_date,
                        tax={'id': tax.id, 'name': tax.name, 'percent': tax.amount, 'rounding': 'round_per_line'},
                        result=result)
        run = self.env['manpower.pricing.run'].with_context(_pricing_token=_TOKEN).create({
            'worksheet_id': self.id, 'company_id': self.company_id.id, 'rate_id': rate.id,
            'name': '%s / %s' % (self.name, len(self.run_ids) + 1), 'snapshot': _json(snapshot),
            'unit_price': float(result['unit']), 'monthly_total': float(monthly),
            'tax_total': float(inclusive-monthly), 'monthly_inclusive': float(inclusive),
            'contract_total': float(money(contract_taxes['total_excluded'])),
            'contract_inclusive': float(money(contract_taxes['total_included'])),
            'profit_base': float(result['profit_base']), 'markup': float(result['markup']),
            'raw_unit': float(result['raw_unit']), 'estimated_cost': float(result['estimated_cost']),
            'effective_salary': float(result['effective_salary']), 'ceiling_adjustment': float(result['ceiling_adjustment']),
            'margin_percent': float(result['margin_percent']), 'warnings': '\n'.join(warnings),
            'requires_approval': result['requires_approval'],
            'component_ids': [Command.create(dict(code=r['code'], raw=format(r['raw'], '.6f').rstrip('0').rstrip('.'),
                system_amount=float(r['system']), effective_amount=float(r['effective']),
                category=r['category'], exclusion=r['exclusion'], basis=r['basis'])) for r in result['components']]})
        self.with_context(_pricing_token=_TOKEN).write({'state': 'calculated', 'last_run_id': run.id})
        return {'type': 'ir.actions.act_window', 'res_model': 'manpower.pricing.run',
                'res_id': run.id, 'view_mode': 'form', 'target': 'current'}


class ImmutableCalculation(models.AbstractModel):
    _name = 'manpower.pricing.immutable'
    _description = 'Immutable Pricing Result'

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_pricing_token') is not _TOKEN:
            raise AccessError(_('Use Calculate to generate pricing history.'))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Calculation history cannot be edited.'))

    def unlink(self):
        raise AccessError(_('Calculation history cannot be deleted.'))


class CalculationRun(models.Model):
    _name = 'manpower.pricing.run'
    _inherit = 'manpower.pricing.immutable'
    _description = 'Pricing Calculation History'
    _order = 'id desc'
    _check_company_auto = True
    name = fields.Char(required=True)
    worksheet_id = fields.Many2one('manpower.pricing.worksheet', required=True, ondelete='restrict', check_company=True)
    company_id = fields.Many2one('res.company', required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    rate_id = fields.Many2one('manpower.pricing.rate', required=True, ondelete='restrict', check_company=True)
    engine_version = fields.Char(default=VERSION, readonly=True)
    snapshot = fields.Text(required=True)
    warnings = fields.Text()
    component_ids = fields.One2many('manpower.pricing.component', 'run_id')
    unit_price = fields.Monetary(string='Monthly Unit Price Excluding VAT')
    monthly_total = fields.Monetary(string='Monthly Line Excluding VAT')
    tax_total = fields.Monetary(string='Monthly Line VAT')
    monthly_inclusive = fields.Monetary(string='Monthly Line Including VAT')
    contract_total = fields.Monetary(string='Contract Estimate Excluding VAT')
    contract_inclusive = fields.Monetary(string='Contract Estimate Including VAT')
    profit_base = fields.Monetary()
    markup = fields.Monetary(string='Calculated Markup Amount')
    raw_unit = fields.Monetary()
    estimated_cost = fields.Monetary(string='Estimated Monthly Cost Per Worker')
    effective_salary = fields.Monetary()
    ceiling_adjustment = fields.Monetary()
    margin_percent = fields.Float(digits=(16, 2), string='Estimated Margin Percent')
    requires_approval = fields.Boolean(string='Would Require Executive Approval')


class CostComponent(models.Model):
    _name = 'manpower.pricing.component'
    _inherit = 'manpower.pricing.immutable'
    _description = 'Pricing Cost Component'
    _order = 'id'
    run_id = fields.Many2one('manpower.pricing.run', required=True, ondelete='restrict')
    company_id = fields.Many2one(related='run_id.company_id', store=True)
    currency_id = fields.Many2one(related='run_id.currency_id')
    code = fields.Selection([
        ('salary', 'Effective Pricing Salary'), ('visa', 'Entry Visa'), ('transfer', 'Sponsorship Transfer'),
        ('iqama', 'Iqama'), ('hrdf', 'HRDF'), ('eos', 'End of Service'), ('vacation', 'Vacation'),
        ('ticket', 'Flight Ticket'), ('driving', 'Driving Licence'), ('gosi', 'GOSI'),
        ('recruitment', 'Recruitment'), ('medical', 'Medical'), ('insurance', 'Insurance'),
        ('baladia', 'Baladia Health Card'), ('fee_adjustment', 'Authorized Fee Adjustment'),
        ('bank', 'Bank'), ('stamp', 'Stamp'), ('linkage', 'Linkage'), ('overhead', 'Overhead'),
        ('saudization', 'Saudization'), ('om_coverage', 'O&M Coverage'),
        ('om_commission', 'O&M Commission')], string='Component')
    raw = fields.Char(string='Before Rounding')
    system_amount = fields.Monetary(string='Rounded System Amount')
    effective_amount = fields.Monetary()
    category = fields.Selection([('salary', 'Salary'), ('exempt', 'Internal Statutory Category'),
                                 ('operating', 'Operating'), ('after_profit', 'Outside Markup Base')])
    exclusion = fields.Selection([('client', 'Client Responsibility'), ('transfer', 'Transfer Rule')])
    basis = fields.Char(string='Calculation Basis')
