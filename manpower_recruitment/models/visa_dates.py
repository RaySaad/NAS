"""Umm al-Qura conversion; ISO-like input preserves calendar identity."""
from datetime import date
import re
from ..vendor.hijridate import Hijri, Gregorian


def hijri_to_gregorian(value):
    value = str(value).strip().translate(str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789'))
    if not re.fullmatch(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}', value):
        raise ValueError('Use YYYY/MM/DD for the Hijri date.')
    year, month, day = map(int, re.split('[-/]', value))
    converted = Hijri(year, month, day).to_gregorian()
    return date(converted.year, converted.month, converted.day)


def gregorian_to_hijri(value):
    if isinstance(value, str):
        value = date.fromisoformat(value)
    converted = Gregorian(value.year, value.month, value.day).to_hijri()
    return '%04d/%02d/%02d' % (converted.year, converted.month, converted.day)
