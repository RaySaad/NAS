"""Muqeem workbook decoding, independent of Odoo for regression testing."""
from collections import Counter
from datetime import date, datetime
from io import BytesIO
import re
import unicodedata
from zipfile import ZipFile, BadZipFile

HEADERS = {
    'رقم الحدود': 'border_number', 'الاسم': 'name',
    'رقم صاحب العمل': 'employer_number', 'الجنس': 'gender',
    'الجنسية': 'nationality', 'تاريخ أول دخول': 'first_entry_date',
    'تاريخ آخر دخول': 'arrival_date', 'آخر منفذ دخول': 'entry_port',
    'تاريخ انتهاء التأشيرة': 'visa_expiry_date',
    'الخروج قبل (ميلادي)': 'exit_before_date',
    'الخروج قبل (هجري)': 'exit_before_hijri', 'نوع التأشيرة': 'visa_type',
    'رقم الجواز': 'passport_number', 'المهنة': 'job_title',
    'تاريخ الميلاد': 'birth_date', 'الحالة': 'muqeem_status',
}
DATE_FIELDS = {'first_entry_date', 'arrival_date', 'visa_expiry_date',
               'exit_before_date', 'birth_date'}


def text(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    value = unicodedata.normalize('NFKC', str(value))
    value = re.sub('[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]', '', value)
    return ' '.join(value.split())


def identity(value):
    return ''.join(text(value).split()).upper()


def arabic_key(value):
    return re.sub('[\u064b-\u065f\u0670\u0640]', '', text(value)).translate(
        str.maketrans('أإآى', 'اااي')).casefold()


def parse_date(value):
    if value in (None, ''):
        return False
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    # The supplied export uses ISO Gregorian dates. Never guess ambiguous dates.
    return date.fromisoformat(text(value)).isoformat()


def parse_workbook(raw):
    from openpyxl import load_workbook
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError('file_size')
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 50 * 1024 * 1024:
                raise ValueError('file_size')
        book = load_workbook(BytesIO(raw), read_only=True, data_only=False)
    except (BadZipFile, KeyError, OSError) as exc:
        raise ValueError('workbook') from exc
    try:
        expected = {arabic_key(k): v for k, v in HEADERS.items()}
        candidates = []
        for sheet in book:
            if sheet.max_row > 10001 or sheet.max_column > 64:
                raise ValueError('file_size')
            for number, cells in enumerate(sheet.iter_rows(), 1):
                keys = [arabic_key(c.value) for c in cells]
                if set(expected).issubset(keys):
                    if any(keys.count(k) != 1 for k in expected):
                        raise ValueError('headers')
                    candidates.append((sheet, number, {i: expected[k] for i, k in enumerate(keys) if k in expected}))
                    break
                if number >= 20:
                    break
        if len(candidates) != 1:
            raise ValueError('headers')
        sheet, header_row, mapping = candidates[0]
        result = []
        for row_number, cells in enumerate(sheet.iter_rows(min_row=header_row + 1), header_row + 1):
            if not any(text(c.value) for c in cells):
                continue
            row = {'row_number': row_number, 'issues': []}
            row['raw'] = {field: text(cells[i].value) for i, field in mapping.items()}
            for i, field in mapping.items():
                cell = cells[i]
                if cell.data_type in ('f', 'e'):
                    row['issues'].append('formula')
                try:
                    row[field] = parse_date(cell.value) if field in DATE_FIELDS else text(cell.value)
                except (ValueError, TypeError):
                    row[field] = False
                    row['issues'].append('date')
            row['passport_number'] = identity(row['passport_number'])
            for field in ('passport_number', 'name', 'nationality', 'border_number', 'arrival_date'):
                if not row[field]:
                    row['issues'].append('required')
            for field in ('border_number', 'employer_number'):
                if row[field] and not row[field].isascii():
                    row[field] = row[field].translate(str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789'))
                if row[field] and not row[field].isdigit():
                    row['issues'].append('identifier')
            if row['first_entry_date'] and row['arrival_date'] and row['first_entry_date'] > row['arrival_date']:
                row['issues'].append('date_order')
            if row['birth_date'] and row['arrival_date'] and row['birth_date'] >= row['arrival_date']:
                row['issues'].append('date_order')
            result.append(row)
        if not result:
            raise ValueError('empty')
        for key in ('passport_number', 'border_number'):
            counts = Counter(r[key] for r in result if r[key])
            for row in result:
                if counts[row[key]] > 1:
                    row['issues'].append('duplicate')
        return result
    finally:
        book.close()
