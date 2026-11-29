"""Positioned extraction of MOFA's eight-column issued-visa table."""
import re
import unicodedata
from datetime import datetime


def clean(value):
    value = unicodedata.normalize('NFKC', value or '')
    return ' '.join(re.sub('[\u200e\u200f\u202a-\u202e\u2066-\u2069]', '', value).split())


def _parse_english_table(spans):
    """Read the known left-to-right English MOFA table in content-stream order.

    Chrome/pypdf can report invalid coordinates for the first fragment of a
    cell. Keep those fragments in stream order; use positioned origin/name
    fragments and complete identifier cells as row boundaries. Never use the
    Latin agency column as the worker name (which may be Arabic).
    """
    keys = [re.sub(r'\s+', '', t).casefold() for t, _, _ in spans]
    if 'fullname' not in keys or 'passportnumber' not in keys:
        return None
    start = keys.index('fullname')
    # The final header consists of Delegated / Agency / Name.
    try:
        end = next(i for i in range(start + 1, len(keys))
                   if keys[i:i + 3] == ['delegated', 'agency', 'name']) + 3
    except StopIteration as exc:
        raise ValueError('Unsupported English issued-visa header') from exc
    header_y = spans[end - 1][2]
    if not .78 < spans[end - 1][1] < .92:
        raise ValueError('Unsupported English issued-visa column positions')
    body = spans[end:]
    # A mission starts each row at the far left, below the table heading.
    starts = [i for i, (t, x, y) in enumerate(body)
              if .06 <= x <= .12 and 30 < y < header_y - 5
              and re.search(r'[\u0600-\u06ff]', t)]
    rows = []
    for n, begin in enumerate(starts):
        band = body[begin:starts[n + 1] if n + 1 < len(starts) else len(body)]
        dates = [i for i, (t, _, _) in enumerate(band) if re.fullmatch(r'20\d{2}/\d{2}/\d{2}', t)]
        if len(dates) != 1:
            raise ValueError('English issued row must contain one visa date')
        d = dates[0]
        if len(band) < d + 4:
            raise ValueError('Incomplete English issued-visa identifiers')
        passport, visa = band[d + 1][0].replace(' ', '').upper(), band[d + 2][0]
        if not re.fullmatch(r'[A-Z0-9]{6,15}', passport) or not re.fullmatch(r'\d{10}', visa):
            raise ValueError('Invalid English issued-visa identifiers')
        name_indexes = [i for i in range(1, d) if .35 <= band[i][1] < .50]
        if not name_indexes or name_indexes != list(range(name_indexes[0], d)):
            raise ValueError('Unclear worker name boundary in English issued row')
        name_start = name_indexes[0]
        if name_start < 3:
            raise ValueError('Incomplete nationality or profession in English issued row')
        # Nationality is the single cell immediately before the positioned name.
        nationality = band[name_start - 1][0]
        if not (band[name_start - 1][1] < .06 or .25 <= band[name_start - 1][1] < .35):
            raise ValueError('Unclear nationality boundary in English issued row')
        job = clean(' '.join(t for t, _, _ in band[1:name_start - 1]))
        name = clean(' '.join(t for t, _, _ in band[name_start:d]))
        agency_parts = []
        for t, x, y in band[d + 3:]:
            if re.search(r'https?://|\d|Visa platform', t, re.I):
                break  # browser print footer
            agency_parts.append(t)
        agency = clean(' '.join(agency_parts))
        if not all((nationality, job, name, agency)):
            raise ValueError('Incomplete English issued-visa row')
        rows.append(dict(name=name, passport_number=passport,
                         individual_visa_number=visa,
                         visa_date=datetime.strptime(band[d][0], '%Y/%m/%d').date(),
                         agency_name=agency, nationality_text=nationality,
                         job_title=job, origin=band[0][0]))
    # Reject partial extraction rather than handing this layout to unsafe Latin
    # name heuristics. Every identifier in the issued table must be accounted for.
    visas = [t for t, _, _ in body if re.fullmatch(r'\d{10}', t)]
    if not rows or len(rows) != len(visas) or len(set(visas)) != len(visas):
        raise ValueError('English issued-visa rows are incomplete or duplicated')
    return rows


def parse_issued_table(page):
    spans = []
    width = float(page.mediabox.width)

    def visit(value, cm, tm, font, size):
        value = clean(value)
        if value:
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            spans.append((value, x / width, y))

    page.extract_text(visitor_text=visit)
    english_rows = _parse_english_table(spans)
    if english_rows is not None:
        return english_rows
    headers = {text.replace(' ', ''): (x, y) for text, x, y in spans
               if text.replace(' ', '') in ('رقمالجواز', 'الجنسية', 'المهنة')}
    if len(headers) != 3:
        return None
    header_y = headers['رقمالجواز'][1]
    if any(abs(y - header_y) > 3 for x, y in headers.values()):
        return None
    # MOFA print columns resize with their contents. The second known layout
    # wraps the visa-number heading onto two lines, so don't require one span.
    passport_x = headers['رقمالجواز'][0]
    if .34 < passport_x < .40 and .69 < headers['الجنسية'][0] < .76:
        edges = (.23, .35, .445, .54, .70, .78, .865, 1.05)
    elif .40 < passport_x < .46 and .72 < headers['الجنسية'][0] < .79 and .79 < headers['المهنة'][0] < .85:
        edges = (.30, .405, .50, .595, .735, .805, .865, 1.05)
    else:
        return None
    anchors = sorted([(text, x, y) for text, x, y in spans
                      if y < header_y - 5 and edges[0] <= x < edges[1] and re.fullmatch(r'\d{10}', text)],
                     key=lambda v: -v[2])
    rows = []
    for i, (visa, x, y) in enumerate(anchors):
        upper = (anchors[i-1][2] + y) / 2 if i else min(header_y - 10, y + 20)
        lower = (anchors[i+1][2] + y) / 2 if i+1 < len(anchors) else y - 20
        band = [(t, sx, sy) for t, sx, sy in spans if lower < sy < upper]

        def cell(lo, hi):
            selected = [(t, sx, sy) for t, sx, sy in band if lo <= sx < hi]
            selected.sort(key=lambda v: (-round(v[2], 1), v[1]))
            return clean(' '.join(t for t, _, _ in selected))

        passport = cell(edges[1], edges[2]).replace(' ', '').upper()
        date_text = cell(edges[2], edges[3])
        row = {'name': cell(edges[3], edges[4]), 'passport_number': passport,
               'individual_visa_number': visa, 'agency_name': cell(-1, edges[0]),
               'nationality_text': cell(edges[4], edges[5]), 'job_title': cell(edges[5], edges[6]),
               'origin': cell(edges[6], edges[7])}
        if not re.fullmatch(r'[A-Z0-9]{5,20}', passport):
            raise ValueError('Unclear passport in issued visa %s' % visa)
        row['visa_date'] = datetime.strptime(date_text, '%Y/%m/%d').date()
        if not all(row[k] for k in ('name', 'nationality_text', 'job_title', 'origin')):
            raise ValueError('Incomplete identity in issued visa %s' % visa)
        rows.append(row)
    return rows
