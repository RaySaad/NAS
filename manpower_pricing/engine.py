"""Deterministic, side-effect-free monthly estimate. No payroll or invoice writes."""
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING

VERSION = 'naas-approved-1.0-build-0.2'


def dec(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError('Amounts must be finite numbers.')
    return number


def money(value):
    return dec(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def calculate(inputs, rates):
    """Return Decimal results and component provenance; caller supplies validated master data."""
    kind = inputs['request_type']
    if kind not in ('normal', 'om', 'transfer', 'lump'):
        raise ValueError('Unknown request type.')
    quantity, months = dec(inputs['quantity']), dec(inputs['months'])
    if quantity <= 0 or months <= 0 or quantity != int(quantity) or months != int(months):
        raise ValueError('Quantity and duration must be positive whole numbers.')
    gross = money(inputs['gross'])
    basic, housing = money(inputs['basic']), money(inputs['housing'])
    if gross <= 0 or basic < 0 or housing < 0 or basic + housing > gross:
        raise ValueError('Invalid salary breakdown.')
    effective = max(gross, dec(rates['salary_floor']))
    profit, discount = dec(inputs['profit']), dec(inputs['discount'])
    if not 0 <= profit <= 100 or not 0 <= discount <= 100:
        raise ValueError('Percentages must be between zero and 100.')
    if not 0 <= dec(inputs['leave_days']) <= 365:
        raise ValueError('Annual leave days must be between zero and 365.')
    rows = []

    def add(code, raw, category, exclusion='', basis=''):
        rounded = money(raw)
        if rounded < 0:
            raise ValueError('Costs cannot be negative.')
        rows.append(dict(code=code, raw=dec(raw), system=rounded,
                         effective=Decimal('0.00') if exclusion else rounded,
                         category=category, exclusion=exclusion, basis=basis))

    def excluded(code):
        return 'client' if inputs.get('client_' + code) else ''

    add('salary', effective, 'salary', basis='max(gross, salary_floor)')
    add('transfer' if kind == 'transfer' else 'visa', dec(rates['visa_total']) / 24,
        'exempt', basis='total / 24')
    for code in ('iqama', 'hrdf'):
        add(code, rates[code], 'exempt', basis='fixed monthly amount')
    add('eos', effective / 24, 'exempt', excluded('eos'), 'effective salary / 24')
    add('vacation', effective / 30 * dec(inputs['leave_days']) / 12,
        'exempt', excluded('vacation'), 'effective salary / 30 * leave days / 12')
    add('ticket', dec(inputs['ticket_total']) / 24, 'exempt',
        'transfer' if kind == 'transfer' else excluded('ticket'), 'country total / 24')
    if inputs.get('driving'):
        driving = (dec(rates['driving_total']) / 24 if effective <= dec(rates['driving_threshold'])
                   else dec(rates['driving_high']))
        add('driving', driving, 'exempt', basis='effective-salary tier')
    add('gosi', (basic + housing) * dec(rates['gosi_percent']) / 100,
        'operating', basis='(basic + housing) * percent / 100')
    add('recruitment', dec(inputs['recruitment_total']) / 24, 'operating',
        'transfer' if kind == 'transfer' else excluded('recruitment'), 'country total / 24')
    for code in ('medical', 'insurance', 'bank', 'stamp', 'linkage', 'overhead'):
        add(code, rates[code], 'operating', basis='fixed monthly amount')
    if inputs.get('baladia'):
        add('baladia', rates.get('baladia', 100), 'operating', basis='fixed monthly amount')
    adjustment = money(inputs.get('fee_adjustment', 0))
    if adjustment:
        rows.append(dict(code='fee_adjustment', raw=adjustment, system=adjustment,
                         effective=adjustment, category='operating', exclusion='', basis='authorized fee adjustment'))
    if kind == 'om':
        add('om_coverage', rates['om_coverage'], 'after_profit', basis='O&M replaces ordinary Saudization')
        add('om_commission', rates['om_commission'], 'after_profit', basis='O&M monthly commission')
    elif inputs.get('saudization'):
        add('saudization', rates['saudization'], 'after_profit', basis='ordinary monthly charge')
    totals = {cat: sum((r['effective'] for r in rows if r['category'] == cat), Decimal('0.00'))
              for cat in ('salary', 'exempt', 'operating', 'after_profit')}
    base = totals['salary'] + totals['exempt'] + totals['operating']
    if base < 0:
        raise ValueError('Adjusted cost base cannot be negative.')
    markup = money(base * (profit - discount) / 100)
    cost = base + totals['after_profit']
    raw = cost + markup
    if kind == 'lump':
        unit = money(inputs['manual_unit'])
        if unit <= 0:
            raise ValueError('Enter a positive lump-sum monthly unit price.')
        raw = unit
    else:
        unit = raw.to_integral_value(rounding=ROUND_CEILING).quantize(Decimal('0.01'))
    if unit <= 0:
        raise ValueError('The calculated unit price must be positive.')
    return dict(version=VERSION, components=rows, effective_salary=effective,
                exempt=totals['exempt'], operating=totals['operating'],
                after_profit=totals['after_profit'], profit_base=base,
                markup=markup, raw_unit=raw, unit=unit, ceiling_adjustment=unit-raw,
                monthly=money(unit*quantity), contract=money(unit*quantity*months),
                estimated_cost=cost, margin_amount=unit-cost,
                margin_percent=money((unit-cost)/unit*100),
                requires_approval=(discount > profit or unit < cost))
