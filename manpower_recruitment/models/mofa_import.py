import base64
import io
import logging
import os
import re
import sys
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from .mofa_table_parser import parse_issued_table
# Odoo 19 on the official Windows installer runs Python 3.12 and therefore
# uses PyPDF2 2.12.x for odoo.tools.pdf. That backend loses rows in the
# Chrome-generated MOFA Visa Details PDF used by this module. We vendor a
# modern pure-Python pypdf build so PDF extraction is identical across
# Windows local installs and Odoo.sh/Linux.
_VENDOR_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'vendor')
if _VENDOR_DIR not in sys.path:
    sys.path.insert(0, _VENDOR_DIR)

try:
    from pypdf import PdfReader as ModernPdfReader
    from pypdf import __version__ as MODERN_PDF_VERSION
except Exception:  # defensive fallback if the vendored library cannot load
    ModernPdfReader = None
    MODERN_PDF_VERSION = False

from odoo.tools.pdf import PdfReader as OdooPdfReader


_logger = logging.getLogger(__name__)

_BIDI_CONTROLS = re.compile(r'[\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_WS = re.compile(r'\s+')
_DATE_RE = re.compile(r'\b(20\d{2})/(\d{2})/(\d{2})\b')
_DATE_LOOSE_RE = re.compile(r'(20\d{2})/(\d{2})/(\d{2})')
_ARABIC_CHAR_RE = re.compile(r'[\u0600-\u06FF]')
_TEN_DIGIT_RE = re.compile(r'(?<!\d)(\d{10})(?!\d)')
_PASSPORT_RE = re.compile(r'\b[A-Z0-9]{6,15}\b')


class ManpowerMofaImport(models.Model):
    _name = 'manpower.mofa.import'
    _description = 'MOFA Visa PDF Import'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Import Reference', default='New', copy=False, readonly=True, tracking=True)
    pdf_file = fields.Binary(string='MOFA Visa Details PDF', required=True, attachment=True)
    pdf_filename = fields.Char(string='File Name')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('parsed', 'Ready to Import'),
        ('done', 'Imported'),
    ], string='Status', default='draft', required=True, tracking=True)

    detected_main_visa_number = fields.Char(string='Detected Main Visa Number', readonly=True, tracking=True)
    main_visa_id = fields.Many2one(
        'manpower.main.visa', string='Main Visa', ondelete='restrict', tracking=True,
        help='Matched from the Main Visa number detected in the MOFA PDF. You can select the correct Main Visa manually if no automatic match is found.',
    )
    line_ids = fields.One2many('manpower.mofa.import.line', 'import_id', string='Issued Visa Lines', copy=False)
    detected_worker_count = fields.Integer(string='Detected Workers', compute='_compute_counts')
    created_count = fields.Integer(string='Created', readonly=True, copy=False)
    updated_count = fields.Integer(string='Updated', readonly=True, copy=False)
    skipped_count = fields.Integer(string='Skipped', readonly=True, copy=False)
    error_count = fields.Integer(string='Errors', readonly=True, copy=False)
    warning_message = fields.Text(string='Warnings', readonly=True, copy=False)
    warning_message_display = fields.Text(
        string='Warnings', compute='_compute_warning_message_display', readonly=True,
    )
    imported_by_id = fields.Many2one('res.users', string='Imported By', readonly=True, copy=False)
    imported_at = fields.Datetime(string='Imported At', readonly=True, copy=False)

    @api.depends('line_ids')
    def _compute_counts(self):
        for record in self:
            record.detected_worker_count = len(record.line_ids)

    @api.depends(
        'state', 'warning_message', 'detected_main_visa_number', 'main_visa_id',
        'line_ids.agency_name', 'line_ids.agency_match_type',
        'line_ids.agency_match_score', 'line_ids.agency_id',
    )
    @api.depends_context('lang')
    def _compute_warning_message_display(self):
        """Render warnings deterministically in the active UI language.

        Odoo's normal translated labels and chatter messages use the request
        language correctly.  A non-stored computed Text field, however, can be
        evaluated from a cached record environment whose translator language
        is not always the web client's active language.  Use the explicit
        context/user language here so Arabic warnings never fall back to the
        stored English audit text.
        """
        for record in self:
            lang = (record.env.context.get('lang') or record.env.user.lang or '').lower()
            is_arabic = lang.startswith('ar')

            warnings = []
            if record.detected_main_visa_number and not record.main_visa_id:
                if is_arabic:
                    warnings.append(
                        'تم اكتشاف التأشيرة الرئيسية رقم %s، ولكن لا يوجد سجل تأشيرة رئيسية مطابق. '
                        'استخدم زر مراجعة التأشيرة الرئيسية المفقودة، أو اختر سجلًا موجودًا قبل الاستيراد.'
                        % record.detected_main_visa_number
                    )
                else:
                    warnings.append(
                        'Main Visa %s was detected but no matching Main Visa record exists. '
                        'Use Review Missing Main Visa, or select an existing record before importing.'
                        % record.detected_main_visa_number
                    )

            for line in record.line_ids:
                if line.agency_match_type == 'similar' and line.agency_id:
                    if is_arabic:
                        warnings.append(
                            'الوكالة "%s" مشابهة للوكالة "%s" بنسبة (%.1f%%). '
                            'يُرجى مراجعة اختيار الوكالة قبل الاستيراد.'
                            % (line.agency_name or '', line.agency_id.name or '', line.agency_match_score)
                        )
                    else:
                        warnings.append(
                            'Agency "%s" is similar to "%s" (%.1f%%). '
                            'Review the agency choice before importing.'
                            % (line.agency_name or '', line.agency_id.name or '', line.agency_match_score)
                        )
                elif line.agency_match_type == 'new':
                    if is_arabic:
                        warnings.append(
                            'لم يتم العثور على الوكالة "%s"، وسيتم إنشاء وكالة جديدة '
                            'ما لم تحدد وكالة موجودة.' % (line.agency_name or '')
                        )
                    else:
                        warnings.append(
                            'Agency "%s" was not found and will be created unless you select an existing agency.'
                            % (line.agency_name or '')
                        )

            # If the record is already imported, structured lines still provide
            # a language-aware warning display.  Fall back to the stored audit
            # text only for legacy records that no longer have warning lines.
            if warnings:
                record.warning_message_display = '\n'.join(dict.fromkeys(warnings))
            else:
                record.warning_message_display = record.warning_message or False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('manpower.mofa.import') or 'New'
        return super().create(vals_list)

    def write(self, vals):
        reset_records = self.env['manpower.mofa.import']
        if 'pdf_file' in vals:
            reset_records = self.filtered(lambda r: r.state != 'done')
            if reset_records:
                vals = dict(vals)
                vals.update({
                    'state': 'draft',
                    'detected_main_visa_number': False,
                    'main_visa_id': False,
                    'warning_message': False,
                    'created_count': 0,
                    'updated_count': 0,
                    'skipped_count': 0,
                    'error_count': 0,
                })
        result = super().write(vals)
        if reset_records:
            reset_records.line_ids.unlink()
        return result

    @staticmethod
    def _clean_text(value):
        value = _BIDI_CONTROLS.sub('', value or '')
        value = unicodedata.normalize('NFKC', value)
        return _WS.sub(' ', value).strip()

    @classmethod
    def _latin_text(cls, value):
        value = cls._clean_text(value)
        parts = re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*|&", value)
        return ' '.join(parts).strip()

    @staticmethod
    def _extract_tm_xy(tm, cm):
        # Chrome-generated PDFs normally expose useful coordinates directly in tm.
        # Fall back to the current transformation matrix when needed.
        x = float(tm[4] or 0.0)
        y = float(tm[5] or 0.0)
        if not x and not y and cm:
            x = float(cm[4] or 0.0)
            y = float(cm[5] or 0.0)
        return x, y

    def _page_spans(self, page):
        spans = []

        def visitor(text, cm, tm, font_dict, font_size):
            clean = self._clean_text(text)
            if not clean:
                return
            x, y = self._extract_tm_xy(tm, cm)
            spans.append({
                'text': clean,
                'x': x,
                'y': y,
                'font_size': float(font_size or 0.0),
            })

        try:
            page.extract_text(visitor_text=visitor)
        except TypeError:
            # Very old compatible PDF backend: parsing can still use plain text,
            # but issued-row coordinate extraction requires a current Odoo 19 PDF backend.
            return []
        return spans

    def _extract_page_text(self, page):
        """Return page text across Odoo's supported PyPDF/PyPDF2 backends."""
        text = ''
        try:
            text = page.extract_text() or ''
        except Exception:
            # Older PyPDF2 exposes the legacy camelCase API.
            try:
                text = page.extractText() or ''
            except Exception:
                text = ''
        return unicodedata.normalize('NFKC', _BIDI_CONTROLS.sub('', text))

    def _detect_main_visa_number(self, first_page):
        text = self._clean_text(self._extract_page_text(first_page))
        numbers = _TEN_DIGIT_RE.findall(text)
        if not numbers:
            return False
        # In the MOFA Visa Details printout the first 10-digit value on page 1 is
        # رقم الصادر, which is the Main Visa number in the approved workflow.
        return numbers[0]

    def _extract_issued_rows_from_page(self, page):
        """Extract issued-visa rows using PDF text coordinates when supported.

        Chrome-generated MOFA PDFs expose each table cell as positioned text.  Odoo
        19 can however run with different PyPDF backends depending on Python
        version, so this method is only the preferred path; _parse_pdf() also has a
        coordinate-free fallback.
        """
        spans = self._page_spans(page)
        if not spans:
            return []

        width = float(page.mediabox.width)
        if not width:
            return []

        # Page 3 "Issued Visas / التأشيرات الصادرة" layout, left -> right:
        # Agency | Individual Visa No. | Passport | Visa Date | Name | ...
        candidates = []
        for span in spans:
            ratio = span['x'] / width
            match = _TEN_DIGIT_RE.search(span['text'])
            if match and 0.20 <= ratio <= 0.32:
                candidates.append({**span, 'visa_number': match.group(1)})

        if not candidates:
            return []

        # In this Chrome printout the transformed Y coordinate increases as rows
        # move down the page.  Ascending order therefore follows visual row order.
        candidates.sort(key=lambda item: item['y'])
        rows = []

        for index, candidate in enumerate(candidates):
            y = candidate['y']
            if index == 0:
                next_y = candidates[index + 1]['y'] if len(candidates) > 1 else y + 32.0
                lower = y - max(abs(next_y - y) / 2.0, 16.0)
            else:
                lower = (candidates[index - 1]['y'] + y) / 2.0

            if index == len(candidates) - 1:
                prev_y = candidates[index - 1]['y'] if index else y - 32.0
                upper = y + max(abs(y - prev_y) / 2.0, 16.0)
            else:
                upper = (y + candidates[index + 1]['y']) / 2.0

            band = [span for span in spans if lower <= span['y'] <= upper]

            def column_text(x_min, x_max, latin=False):
                selected = [span for span in band if x_min <= (span['x'] / width) < x_max]
                # Same transformed coordinate system: ascending Y is top-to-bottom.
                selected.sort(key=lambda span: (span['y'], span['x']))
                values = []
                for span in selected:
                    value = self._latin_text(span['text']) if latin else self._clean_text(span['text'])
                    if value:
                        values.append(value)
                return self._clean_text(' '.join(values))

            agency_name = column_text(0.00, 0.225, latin=True)
            passport_text = column_text(0.35, 0.46, latin=True).upper()
            date_text = column_text(0.50, 0.59, latin=False)
            worker_name = column_text(0.60, 0.86, latin=True).upper()

            passport_candidates = [
                token for token in _PASSPORT_RE.findall(passport_text)
                if any(ch.isalpha() for ch in token) and any(ch.isdigit() for ch in token)
            ]
            passport_number = passport_candidates[0] if passport_candidates else False
            date_match = _DATE_LOOSE_RE.search(date_text)
            visa_date = False
            if date_match:
                try:
                    visa_date = datetime.strptime(date_match.group(0), '%Y/%m/%d').date()
                except ValueError:
                    visa_date = False

            if not passport_number or not visa_date or not worker_name or not agency_name:
                continue

            rows.append({
                'name': worker_name,
                'passport_number': passport_number,
                'individual_visa_number': candidate['visa_number'],
                'visa_date': visa_date,
                'agency_name': agency_name,
            })

        return rows

    def _extract_candidate_names(self, page):
        """Collect candidate names from page 1 to improve fallback name spacing."""
        text = self._extract_page_text(page)
        names = []
        for raw_line in text.splitlines():
            last_arabic_end = -1
            for match in _ARABIC_CHAR_RE.finditer(raw_line):
                last_arabic_end = match.end()
            segment = raw_line[last_arabic_end:] if last_arabic_end >= 0 else raw_line
            segment = re.sub(r'^[^A-Za-z]+', '', segment)
            name = self._latin_text(segment).upper()
            if not name or any(ch.isdigit() for ch in name):
                continue
            if name.startswith(('HTTP', 'PERSON', 'PM')):
                continue
            if sum(ch.isalpha() for ch in name) >= 6:
                names.append(name)
        return names

    @staticmethod
    def _compact_latin(value):
        return re.sub(r'[^A-Z0-9]', '', (value or '').upper())

    def _extract_issued_rows_by_visa_signatures(self, page, candidate_names=None):
        """Extract issued workers directly from page-3 visa signatures.

        This parser deliberately does *not* depend on page-1 candidate extraction,
        PDF coordinates, Arabic glyph order, or line boundaries.  The stable part
        of every row in the MOFA Issued Visas table is:

            worker name -> Gregorian date -> passport -> 10-digit visa -> agency

        Some PDF backends insert whitespace inside cells, so the date, passport
        and visa patterns tolerate arbitrary whitespace.  Worker name and agency
        are taken from the immediately adjacent Latin runs.
        """
        text = self._extract_page_text(page)
        if not text:
            return []

        candidate_names = candidate_names or []
        rows = []

        # A worker visa is exactly 10 digits.  Allow whitespace between digits so
        # older PyPDF2 builds cannot make a valid row disappear by splitting a
        # text object. Page 3 has no other 10-digit values in the issued table.
        visa_pattern = re.compile(r'(?P<visa>\d(?:\s*\d){9})(?!\d)')
        date_pattern = re.compile(r'20\d{2}\s*/\s*\d{2}\s*/\s*\d{2}')

        for visa_match in visa_pattern.finditer(text):
            visa_number = re.sub(r'\s+', '', visa_match.group('visa'))

            # Passport and date immediately precede the worker visa number.
            lookbehind_start = max(0, visa_match.start() - 320)
            before = text[lookbehind_start:visa_match.start()]
            dates = list(date_pattern.finditer(before))
            if not dates:
                continue
            date_match = dates[-1]

            between_date_and_visa = before[date_match.end():]
            passport_match = re.search(
                r'(?P<passport>[A-Za-z0-9](?:\s*[A-Za-z0-9]){5,14})\s*$',
                between_date_and_visa,
            )
            if not passport_match:
                continue
            passport_number = re.sub(r'\s+', '', passport_match.group('passport')).upper()
            if not (6 <= len(passport_number) <= 15):
                continue
            if not (any(ch.isalpha() for ch in passport_number) and any(ch.isdigit() for ch in passport_number)):
                continue

            # The final Latin run before the date is the worker name. Arabic
            # cells naturally terminate this regex without us having to identify
            # Arabic presentation-form code points.
            before_date = before[:date_match.start()]
            name_match = re.search(
                r"(?P<name>[A-Za-z][A-Za-z\s\-']{4,180})\s*$",
                before_date,
            )
            if not name_match:
                continue
            worker_name = self._latin_text(name_match.group('name')).upper()
            if not worker_name or any(ch.isdigit() for ch in worker_name):
                continue

            # If page 1 supplied a cleaner version of the same name, reuse its
            # spacing. Detection itself does not depend on this list.
            worker_key = self._compact_latin(worker_name)
            for candidate_name in candidate_names:
                if self._compact_latin(candidate_name) == worker_key:
                    worker_name = candidate_name
                    break

            # Agency is the leading Latin run immediately after the visa number.
            # It may wrap over multiple lines and may contain '&'. A following
            # Arabic row or the numeric print footer naturally ends the run.
            after = text[visa_match.end():visa_match.end() + 220]
            agency_match = re.match(
                r'\s*(?P<agency>[A-Za-z][A-Za-z&\s]{2,140})',
                after,
            )
            if not agency_match:
                continue
            agency_name = self._latin_text(agency_match.group('agency')).upper()
            if not agency_name:
                continue

            date_value = re.sub(r'\s+', '', date_match.group(0))
            try:
                visa_date = datetime.strptime(date_value, '%Y/%m/%d').date()
            except ValueError:
                continue

            rows.append({
                'name': worker_name,
                'passport_number': passport_number,
                'individual_visa_number': visa_number,
                'visa_date': visa_date,
                'agency_name': agency_name,
            })

        return rows

    def _extract_issued_rows_by_candidate_names(self, page, candidate_names=None):
        """Recover issued rows by anchoring on candidate names from page 1.

        Some PyPDF2 versions used by Odoo on Windows flatten several cells or
        reorder same-date rows in ways that make date-window parsing lose a row.
        Page 1 of the MOFA printout contains the assigned candidate names, while
        page 3 contains those names immediately before the Gregorian visa date.
        We therefore compact only ASCII letters/digits for matching, retain a
        map back to the original text, and parse the date/passport/visa/agency
        following each matched name.  A row is accepted only when the full
        issued-visa signature is present, so page-1 candidates without an issued
        visa are not created accidentally.
        """
        text = self._extract_page_text(page)
        candidate_names = candidate_names or []
        if not text or not candidate_names:
            return []

        compact_chars = []
        original_indexes = []
        for index, char in enumerate(text):
            if char.isascii() and char.isalnum():
                compact_chars.append(char.upper())
                original_indexes.append(index)
        compact_text = ''.join(compact_chars)
        if not compact_text:
            return []

        rows = []
        for candidate_name in candidate_names:
            candidate_key = self._compact_latin(candidate_name)
            if not candidate_key:
                continue

            search_from = 0
            while True:
                compact_pos = compact_text.find(candidate_key, search_from)
                if compact_pos < 0:
                    break
                compact_end = compact_pos + len(candidate_key) - 1
                if compact_end >= len(original_indexes):
                    break

                original_end = original_indexes[compact_end] + 1
                # The remaining cells of one MOFA issued-visa row are short.
                # Keep the window bounded so we do not accidentally associate a
                # candidate with identifiers from a later row.
                window = text[original_end:original_end + 300]
                date_match = _DATE_LOOSE_RE.search(window)
                if not date_match or date_match.start() > 90:
                    search_from = compact_pos + 1
                    continue

                after_date = window[date_match.end():]
                identifier_match = re.search(
                    r"(?P<passport>[A-Z0-9]{6,15})\s*(?P<visa>\d{10})",
                    after_date,
                    flags=re.IGNORECASE,
                )
                if identifier_match:
                    passport_number = identifier_match.group('passport').upper()
                    visa_number = identifier_match.group('visa')
                    agency_raw = after_date[identifier_match.end():]
                else:
                    # Older PyPDF2 may insert whitespace inside the identifier
                    # cells. Flatten only the short identifier prefix.
                    leading = after_date[:120]
                    flattened = re.sub(r'\s+', '', leading)
                    identifier_match = re.search(
                        r"(?P<passport>[A-Z0-9]{6,15}?)(?P<visa>\d{10})",
                        flattened,
                        flags=re.IGNORECASE,
                    )
                    if not identifier_match:
                        search_from = compact_pos + 1
                        continue
                    passport_number = identifier_match.group('passport').upper()
                    visa_number = identifier_match.group('visa')
                    visa_pos = after_date.find(visa_number)
                    agency_raw = after_date[visa_pos + len(visa_number):] if visa_pos >= 0 else ''

                if not (any(ch.isalpha() for ch in passport_number) and any(ch.isdigit() for ch in passport_number)):
                    search_from = compact_pos + 1
                    continue

                # The agency ends when the next Arabic row starts, or at a print
                # footer.  Keep newlines because MOFA wraps long agency names.
                arabic_after = _ARABIC_CHAR_RE.search(agency_raw)
                if arabic_after:
                    agency_raw = agency_raw[:arabic_after.start()]
                agency_raw = re.split(
                    r"(?:\n|\s)+(?:\d{1,2}/\d{1,2}/\d{2},?|https?://)",
                    agency_raw,
                    maxsplit=1,
                    flags=re.IGNORECASE,
                )[0]
                agency_name = self._latin_text(agency_raw).upper()
                if not agency_name:
                    search_from = compact_pos + 1
                    continue

                try:
                    visa_date = datetime.strptime(date_match.group(0), '%Y/%m/%d').date()
                except ValueError:
                    search_from = compact_pos + 1
                    continue

                rows.append({
                    'name': candidate_name,
                    'passport_number': passport_number,
                    'individual_visa_number': visa_number,
                    'visa_date': visa_date,
                    'agency_name': agency_name,
                })
                # One issued row per candidate name is enough.
                break

        return rows

    def _extract_issued_rows_from_plain_text(self, page, candidate_names=None):
        """Backend-tolerant parser for the MOFA Issued Visas table.

        Odoo 19 can use PyPDF2 2.x or pypdf depending on Python/platform.  They
        extract this Chrome-generated Arabic PDF differently: some concatenate
        adjacent cells, while others insert spaces/newlines.  Therefore we use
        the Gregorian visa date as the stable row anchor and parse the Latin
        cells around it without depending on exact whitespace or coordinates.
        """
        text = self._extract_page_text(page)
        if not text:
            return []

        rows = []
        candidate_names = candidate_names or []
        date_matches = list(_DATE_LOOSE_RE.finditer(text))

        for index, date_match in enumerate(date_matches):
            # We only want issued-worker rows. Authorization dates on page 2 do
            # not have a passport + 10-digit worker visa directly after them,
            # so the validation below naturally rejects those rows.
            next_date_start = date_matches[index + 1].start() if index + 1 < len(date_matches) else len(text)

            # Worker name is the Latin text immediately before the visa date,
            # after the last Arabic table cell of that row.
            before_date = text[:date_match.start()]
            arabic_matches = list(_ARABIC_CHAR_RE.finditer(before_date))
            if not arabic_matches:
                continue
            worker_raw = before_date[arabic_matches[-1].end():]
            # Limit the fragment so a malformed extractor cannot pull a previous
            # row/header into the name.
            worker_raw = worker_raw[-220:]
            worker_name = self._latin_text(worker_raw).upper()
            if not worker_name or any(ch.isdigit() for ch in worker_name):
                continue

            # The worker identifiers and agency follow the date.  Allow any
            # amount of whitespace/newlines between cells (PyPDF2 2.x often adds
            # them), but keep the row window bounded before the next visa date.
            after_date = text[date_match.end():next_date_start]
            identifier_match = re.search(
                r"(?P<passport>[A-Z0-9]{6,15})\s*(?P<visa>\d{10})",
                after_date,
                flags=re.IGNORECASE,
            )
            if not identifier_match:
                # Some extractors place a space inside a cell. Flatten only the
                # leading identifier area and retry before giving up.
                leading = after_date[:100]
                flattened = re.sub(r'\s+', '', leading)
                identifier_match = re.search(
                    r"(?P<passport>[A-Z0-9]{6,15}?)(?P<visa>\d{10})",
                    flattened,
                    flags=re.IGNORECASE,
                )
                if not identifier_match:
                    continue
                passport_number = identifier_match.group('passport').upper()
                visa_number = identifier_match.group('visa')
                # Find the visa number in the original row fragment to recover
                # the agency text that follows it.
                visa_pos = after_date.find(visa_number)
                agency_raw = after_date[visa_pos + len(visa_number):] if visa_pos >= 0 else ''
            else:
                passport_number = identifier_match.group('passport').upper()
                visa_number = identifier_match.group('visa')
                agency_raw = after_date[identifier_match.end():]

            if not (any(ch.isalpha() for ch in passport_number) and any(ch.isdigit() for ch in passport_number)):
                continue

            # Agency is Latin text after the worker visa number and before the
            # next Arabic row prefix / footer. Newlines inside agency names are
            # intentionally accepted.
            arabic_after = _ARABIC_CHAR_RE.search(agency_raw)
            if arabic_after:
                agency_raw = agency_raw[:arabic_after.start()]
            # Remove Chrome print footer if this is the final row on the page.
            agency_raw = re.split(
                r"(?:\n|\s)+(?:\d{1,2}/\d{1,2}/\d{2},?|https?://)",
                agency_raw,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            agency_name = self._latin_text(agency_raw).upper()
            if not agency_name:
                continue

            worker_key = self._compact_latin(worker_name)
            for candidate_name in candidate_names:
                if self._compact_latin(candidate_name) == worker_key:
                    worker_name = candidate_name
                    break

            try:
                visa_date = datetime.strptime(date_match.group(0), '%Y/%m/%d').date()
            except ValueError:
                continue

            rows.append({
                'name': worker_name,
                'passport_number': passport_number,
                'individual_visa_number': visa_number,
                'visa_date': visa_date,
                'agency_name': agency_name,
            })

        return rows

    def _parse_pdf(self):
        self.ensure_one()
        if not self.pdf_file:
            raise UserError(_('Please upload the MOFA Visa Details PDF first.'))
        try:
            raw = base64.b64decode(self.pdf_file)
            reader_cls = ModernPdfReader or OdooPdfReader
            reader = reader_cls(io.BytesIO(raw), strict=False)
        except Exception as exc:
            raise UserError(_('The uploaded file could not be read as a PDF: %s') % exc) from exc

        if not reader.pages:
            raise UserError(_('The uploaded PDF has no pages.'))

        main_visa_number = self._detect_main_visa_number(reader.pages[0])
        if not main_visa_number:
            raise UserError(_('Could not detect the Main Visa number from page 1 of the MOFA PDF.'))

        candidate_names = self._extract_candidate_names(reader.pages[0])
        issued_rows = []
        parser_counts = []
        for page_no, page in enumerate(reader.pages[1:], start=2):
            try:
                table_rows = parse_issued_table(page)
            except (ValueError, TypeError) as exc:
                raise UserError(self.env._('An issued visa row could not be read safely. Check page %(page)s: %(error)s', page=page_no, error=str(exc))) from exc
            if table_rows is not None:
                issued_rows.extend(table_rows)
                parser_counts.append((page_no, len(table_rows), 0, 0, 0))
                continue
            positioned_rows = self._extract_issued_rows_from_page(page)
            plain_rows = self._extract_issued_rows_from_plain_text(page, candidate_names=candidate_names)
            candidate_rows = self._extract_issued_rows_by_candidate_names(page, candidate_names=candidate_names)
            signature_rows = self._extract_issued_rows_by_visa_signatures(page, candidate_names=candidate_names)
            parser_counts.append((
                page_no, len(positioned_rows), len(plain_rows),
                len(candidate_rows), len(signature_rows),
            ))

            # Merge every successful strategy.  The signature parser is included
            # even when page-1 candidate extraction fails, so worker detection is
            # driven directly by the Issued Visas table on page 3.
            page_unique = {}
            for row in positioned_rows + plain_rows + candidate_rows + signature_rows:
                key = (row['passport_number'], row['individual_visa_number'])
                page_unique.setdefault(key, row)
            issued_rows.extend(page_unique.values())

        _logger.info(
            'MOFA parser %s: engine=%s main visa=%s parser counts=%s',
            self.name,
            ('pypdf %s' % MODERN_PDF_VERSION) if ModernPdfReader else 'odoo.tools.pdf fallback',
            main_visa_number,
            parser_counts,
        )

        # Deduplicate rows in case PDF extraction exposes the same text object twice.
        unique = {}
        for row in issued_rows:
            key = (row['passport_number'], row['individual_visa_number'])
            unique.setdefault(key, row)
        issued_rows = list(unique.values())

        if not issued_rows:
            diagnostics = ', '.join(
                'page %s: positioned=%s, text=%s, candidate=%s, signature=%s' % values
                for values in parser_counts
            ) or 'no pages scanned'
            last_page_text = self._clean_text(self._extract_page_text(reader.pages[-1]))
            sample = last_page_text[:700] if last_page_text else '[no extractable text]'
            _logger.warning('MOFA parser failed. %s. Last page sample: %r', diagnostics, sample)
            raise UserError(_(
                'No issued-worker rows could be extracted from the MOFA PDF.\n\n'
                'Parser diagnostics: %(diagnostics)s\n'
                'Extracted page sample: %(sample)s'
            ) % {
                'diagnostics': diagnostics,
                'sample': sample,
            })

        return main_visa_number, issued_rows

    @staticmethod
    def _normalize_agency_name(name):
        value = unicodedata.normalize('NFKC', name or '').upper()
        value = value.replace('&', ' AND ')
        value = re.sub(r'[^A-Z0-9]+', ' ', value)
        return _WS.sub(' ', value).strip()

    def _match_agency(self, source_name):
        Agency = self.env['manpower.recruitment.agency']
        normalized = self._normalize_agency_name(source_name)
        if not normalized:
            return False, 'new', 0.0

        agencies = Agency.search([])
        compact = self._compact_latin(normalized)
        exact = agencies.filtered(
            lambda agency: (
                self._normalize_agency_name(agency.name) == normalized
                or self._compact_latin(self._normalize_agency_name(agency.name)) == compact
            )
        )[:1]
        if exact:
            return exact, 'exact', 100.0

        best = False
        best_score = 0.0
        for agency in agencies:
            candidate = self._normalize_agency_name(agency.name)
            if not candidate:
                continue
            score = SequenceMatcher(None, normalized, candidate).ratio() * 100.0
            if score > best_score:
                best = agency
                best_score = score

        if best and best_score >= 70.0:
            return best, 'similar', round(best_score, 1)
        return False, 'new', round(best_score, 1)

    def action_parse_pdf(self):
        for record in self:
            if record.state == 'done':
                raise UserError(_('An imported MOFA document cannot be parsed again. Create a new import record instead.'))

            main_visa_number, rows = record._parse_pdf()
            main_visa = self.env['manpower.main.visa'].search([
                ('visa_number', '=', main_visa_number)
            ], limit=1)

            record.line_ids.unlink()
            warnings = []
            line_values = []
            Worker = self.env['manpower.incoming.worker']

            for row in rows:
                agency, match_type, score = record._match_agency(row['agency_name'])
                existing_worker = Worker.search([
                    '|',
                    ('passport_number', '=', Worker._normalize_passport(row['passport_number'])),
                    ('individual_visa_number', '=', row['individual_visa_number']),
                ], limit=1)

                if match_type == 'similar':
                    warnings.append(record.env._(
                        'Agency "%s" is similar to "%s" (%.1f%%). Review the agency choice before importing.',
                        row['agency_name'], agency.name, score,
                    ))
                elif match_type == 'new':
                    warnings.append(record.env._(
                        'Agency "%s" was not found and will be created unless you select an existing agency.',
                        row['agency_name'],
                    ))

                line_values.append({
                    'import_id': record.id,
                    'worker_name': row['name'],
                    'passport_number': row['passport_number'],
                    'individual_visa_number': row['individual_visa_number'],
                    'visa_date': row['visa_date'],
                    'nationality_text': row.get('nationality_text'),
                    'source_job_title': row.get('job_title'),
                    'source_origin': row.get('origin'),
                    'agency_name': row['agency_name'],
                    'agency_match_type': match_type,
                    'agency_match_score': score,
                    'agency_id': agency.id if agency else False,
                    'create_new_agency': match_type == 'new',
                    'existing_worker_id': existing_worker.id if existing_worker else False,
                })

            self.env['manpower.mofa.import.line'].create(line_values)
            if not main_visa:
                warnings.insert(0, record.env._(
                    'Main Visa %s was detected but no matching Main Visa record exists. '
                    'Select the correct Main Visa before importing.',
                    main_visa_number,
                ))

            record.write({
                'detected_main_visa_number': main_visa_number,
                'main_visa_id': main_visa.id if main_visa else False,
                'warning_message': '\n'.join(dict.fromkeys(warnings)),
                'state': 'parsed',
                'created_count': 0,
                'updated_count': 0,
                'skipped_count': 0,
                'error_count': 0,
            })
            record.message_post(body=record.env._('MOFA PDF parsed successfully. %s issued worker(s) detected.', len(rows)))
            record.action_match_allocations()
        return True

    def _find_exact_agency(self, source_name):
        normalized = self._normalize_agency_name(source_name)
        if not normalized:
            return self.env['manpower.recruitment.agency']
        compact = self._compact_latin(normalized)
        for agency in self.env['manpower.recruitment.agency'].search([]):
            agency_normalized = self._normalize_agency_name(agency.name)
            if agency_normalized == normalized or self._compact_latin(agency_normalized) == compact:
                return agency
        return self.env['manpower.recruitment.agency']

    def _resolve_line_agency(self, line, agency_cache):
        normalized = self._normalize_agency_name(line.agency_name)
        if not normalized:
            raise ValidationError(_('Agency Name could not be extracted from the MOFA PDF for %s.') % line.worker_name)
        if normalized in agency_cache:
            return agency_cache[normalized]

        if line.create_new_agency:
            # If another row from the same PDF already created the agency, reuse it.
            agency = self._find_exact_agency(line.agency_name)
            if not agency:
                agency = self.env['manpower.recruitment.agency'].create({'name': line.agency_name})
        elif line.agency_id:
            agency = line.agency_id
        else:
            # No match and HR did not explicitly choose an agency: create as documented.
            agency = self._find_exact_agency(line.agency_name)
            if not agency:
                agency = self.env['manpower.recruitment.agency'].create({'name': line.agency_name})

        agency_cache[normalized] = agency
        return agency

    def action_import_workers(self):
        for record in self:
            if record.state != 'parsed':
                raise UserError(_('Parse and review the MOFA PDF before importing.'))
            if not record.main_visa_id:
                raise UserError(_('Please select the Main Visa before importing.'))
            if record.detected_main_visa_number and record.main_visa_id.visa_number != record.detected_main_visa_number:
                raise ValidationError(_(
                    'The selected Main Visa (%s) does not match the Main Visa detected in the PDF (%s).'
                ) % (record.main_visa_id.visa_number, record.detected_main_visa_number))
            if not record.line_ids:
                raise UserError(_('There are no issued-worker lines to import.'))

            Worker = self.env['manpower.incoming.worker']
            agency_cache = {}
            created = updated = skipped = errors = 0
            result_errors = []
            lang = (record.env.context.get('lang') or record.env.user.lang or '').lower()
            is_arabic = lang.startswith('ar')

            for line in record.line_ids:
                try:
                    with self.env.cr.savepoint():
                        allocation = line._validated_allocation()
                        agency = record._resolve_line_agency(line, agency_cache)
                        normalized_passport = Worker._normalize_passport(line.passport_number)
                        worker = Worker.search([('passport_number', '=', normalized_passport)], limit=1)
                        if not worker:
                            worker = Worker.search([('individual_visa_number', '=', line.individual_visa_number)], limit=1)

                        vals = {
                            'name': line.worker_name,
                            'passport_number': normalized_passport,
                            'nationality_id': allocation.nationality_id.id,
                            'job_title': line.source_job_title or allocation.job_title,
                            'allocation_id': allocation.id,
                            'visa_origin': line.source_origin or allocation.origin,
                            'individual_visa_number': line.individual_visa_number,
                            'visa_date': line.visa_date,
                            'main_visa_id': record.main_visa_id.id,
                            'agency_id': agency.id,
                        }

                        if worker:
                            if worker.nationality_id != allocation.nationality_id:
                                raise ValidationError(record.env._('Existing worker nationality differs. Review and correct the worker before importing.'))
                            changed = any(
                                (worker[field].id if worker._fields[field].type == 'many2one' else worker[field]) != value
                                for field, value in vals.items()
                            )
                            if changed:
                                worker.write(vals)
                                updated += 1
                                result = 'updated'
                                message = ('تم تحديث العامل القادم الموجود من استيراد ملف وزارة الخارجية %s.' % record.name if is_arabic else 'Existing Incoming Worker updated from MOFA PDF import %s.' % record.name)
                            else:
                                skipped += 1
                                result = 'skipped'
                                message = ('العامل القادم مطابق بالفعل لملف وزارة الخارجية؛ لم تكن هناك تغييرات مطلوبة.' if is_arabic else 'Incoming Worker already matched the MOFA PDF; no changes were required.')
                        else:
                            vals['status'] = 'pending_arrival'
                            worker = Worker.create(vals)
                            created += 1
                            result = 'created'
                            message = ('تم إنشاء عامل قادم من استيراد ملف وزارة الخارجية %s.' % record.name if is_arabic else 'Incoming Worker created from MOFA PDF import %s.' % record.name)

                        worker.message_post(body=message)
                        line.write({
                            'worker_id': worker.id,
                            'agency_id': agency.id,
                            'result_state': result,
                            'result_message': message,
                        })
                except Exception as exc:
                    errors += 1
                    result_errors.append('%s / %s: %s' % (line.worker_name, line.passport_number, exc))
                    line.write({
                        'result_state': 'error',
                        'result_message': str(exc),
                    })

            # Preserve the original source document permanently on the Main Visa chatter.
            attachment = self.env['ir.attachment'].create({
                'name': record.pdf_filename or ('%s.pdf' % record.name),
                'type': 'binary',
                'datas': record.pdf_file,
                'mimetype': 'application/pdf',
                'res_model': 'manpower.main.visa',
                'res_id': record.main_visa_id.id,
            })

            if is_arabic:
                summary = (
                    'اكتمل استيراد وزارة الخارجية %(ref)s: تم إنشاء %(created)s، '
                    'وتحديث %(updated)s، وبدون تغيير %(skipped)s، والأخطاء %(errors)s.'
                ) % {
                    'ref': record.name,
                    'created': created,
                    'updated': updated,
                    'skipped': skipped,
                    'errors': errors,
                }
            else:
                summary = (
                    'MOFA import %(ref)s completed: %(created)s created, %(updated)s updated, '
                    '%(skipped)s unchanged, %(errors)s error(s).'
                ) % {
                    'ref': record.name,
                    'created': created,
                    'updated': updated,
                    'skipped': skipped,
                    'errors': errors,
                }
            record.main_visa_id.message_post(body=summary, attachment_ids=[attachment.id])
            record.message_post(body=summary)
            if result_errors:
                record.message_post(body='<br/>'.join(result_errors))

            record.write({
                'created_count': created,
                'updated_count': updated,
                'skipped_count': skipped,
                'error_count': errors,
                'imported_by_id': self.env.user.id,
                'imported_at': fields.Datetime.now(),
                'state': 'parsed' if errors else 'done',
                'warning_message': '\n'.join(result_errors) if result_errors else False,
            })
        return True

    def action_view_imported_workers(self):
        self.ensure_one()
        worker_ids = self.line_ids.mapped('worker_id').ids
        return {
            'type': 'ir.actions.act_window',
            'name': _('Incoming Workers'),
            'res_model': 'manpower.incoming.worker',
            'view_mode': 'list,form',
            'domain': [('id', 'in', worker_ids)],
        }


class ManpowerMofaImportLine(models.Model):
    _name = 'manpower.mofa.import.line'
    _description = 'MOFA Visa PDF Import Line'
    _order = 'visa_date desc, id'

    import_id = fields.Many2one('manpower.mofa.import', required=True, ondelete='cascade', index=True)
    worker_name = fields.Char(string='Worker Name', required=True, readonly=True)
    passport_number = fields.Char(string='Passport Number', required=True, readonly=True)
    individual_visa_number = fields.Char(string='Individual Visa Number', required=True, readonly=True)
    visa_date = fields.Date(string='Visa Date', required=True, readonly=True)
    agency_name = fields.Char(string='Agency Name from MOFA', readonly=True)
    agency_match_type = fields.Selection([
        ('exact', 'Exact Match'),
        ('similar', 'Similar Match - Review'),
        ('new', 'New Agency'),
    ], string='Agency Match', readonly=True)
    agency_match_score = fields.Float(string='Match %', readonly=True)
    agency_id = fields.Many2one('manpower.recruitment.agency', string='Recruitment Agency', ondelete='restrict')
    create_new_agency = fields.Boolean(
        string='Create New Agency',
        help='When enabled, a new Recruitment Agency is created using the Agency Name from MOFA instead of the selected similar agency.',
    )
    existing_worker_id = fields.Many2one('manpower.incoming.worker', string='Existing Worker', readonly=True)
    worker_id = fields.Many2one('manpower.incoming.worker', string='Imported Worker', readonly=True)
    result_state = fields.Selection([
        ('created', 'Created'),
        ('updated', 'Updated'),
        ('skipped', 'Unchanged'),
        ('error', 'Error'),
    ], string='Result', readonly=True)
    result_message = fields.Char(string='Result Message', readonly=True)
    result_message_display = fields.Char(
        string='Result Message', compute='_compute_result_message_display', readonly=True,
    )

    @api.depends('result_state', 'result_message', 'import_id.name')
    @api.depends_context('lang')
    def _compute_result_message_display(self):
        """Display standard import results in the active interface language.

        The stored ``result_message`` is retained as an audit value, while this
        computed field makes existing import records immediately follow the
        user's current UI language.
        """
        for line in self:
            lang = (line.env.context.get('lang') or line.env.user.lang or '').lower()
            is_arabic = lang.startswith('ar')
            ref = line.import_id.name or ''
            if line.result_state == 'created':
                line.result_message_display = (
                    'تم إنشاء عامل قادم من استيراد ملف وزارة الخارجية %s.' % ref
                    if is_arabic else
                    'Incoming Worker created from MOFA PDF import %s.' % ref
                )
            elif line.result_state == 'updated':
                line.result_message_display = (
                    'تم تحديث العامل القادم الموجود من استيراد ملف وزارة الخارجية %s.' % ref
                    if is_arabic else
                    'Existing Incoming Worker updated from MOFA PDF import %s.' % ref
                )
            elif line.result_state == 'skipped':
                line.result_message_display = (
                    'العامل القادم مطابق بالفعل لملف وزارة الخارجية؛ لم تكن هناك تغييرات مطلوبة.'
                    if is_arabic else
                    'Incoming Worker already matched the MOFA PDF; no changes were required.'
                )
            else:
                line.result_message_display = line.result_message or False
