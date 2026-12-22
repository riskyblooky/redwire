"""Findings spreadsheet (.xlsx): one row per finding the report includes.

The rows come from the shared content model (``build_report_document``), so
the spreadsheet holds exactly the findings a PDF generated with the same
request would (the layout's Findings section, the selection, excluded
statuses), in the same order, with the same F-numbers and the client-facing
status label. Markdown fields are written as plain text.

Every text cell is guarded against formula injection: a value starting with
``= + - @`` or a tab / carriage return is written with a leading ``'`` so a
spreadsheet program shows it as text instead of evaluating it.
"""
from __future__ import annotations

import html
import io
import re
from typing import Optional

from utils.reports.common import _DEFAULTS
from utils.reports.content import _score_label, build_report_document

# Excel's limit for one cell; longer text is cut with a note.
_CELL_MAX = 32767
_FORMULA_START = ('=', '+', '-', '@', '\t', '\r')

# (header, width in characters)
_COLUMNS = [
    ('Ref', 8), ('Title', 40), ('Severity', 11), ('Score', 10), ('Vector', 36), ('Status', 14),
    ('Affected assets', 30), ('Description', 60), ('Impact', 50), ('Remediation', 50),
    ('How to confirm the fix', 45), ('References', 40), ('Discovered', 12),
]

_DATE_COLUMN = next(i for i, (name, _w) in enumerate(_COLUMNS, 1) if name == 'Discovered')

_SEV_FILL = {  # src/lib/severity.ts HEX
    'CRITICAL': 'EF4444', 'HIGH': 'F97316', 'MEDIUM': 'EAB308', 'LOW': '60A5FA', 'INFO': '94A3B8',
}


def _rgb(color, fallback: str) -> str:
    c = str(color or '').lstrip('#')
    return c.upper() if re.fullmatch(r'[0-9A-Fa-f]{6}', c) else fallback


def safe_cell(value) -> Optional[str]:
    """Text for a cell: control characters Excel rejects removed, cut to the
    cell limit, and a leading ``'`` when it would otherwise start a formula."""
    if value is None:
        return None
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    text = ILLEGAL_CHARACTERS_RE.sub('', str(value))
    if len(text) > _CELL_MAX - 20:
        text = text[:_CELL_MAX - 20] + ' … (truncated)'
    if text.startswith(_FORMULA_START):
        text = "'" + text
    return text


_MD_IMAGE = re.compile(r'!\[([^\]]*)\]\([^)]*\)')
_MD_LINK = re.compile(r'\[([^\]]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
_HTML_IMG = re.compile(r'<img\b[^>]*?(?:alt="([^"]*)")?[^>]*>', re.IGNORECASE)
_HTML_BR = re.compile(r'<br\s*/?>|</p>|</li>|</h\d>', re.IGNORECASE)
_HTML_TAG = re.compile(r'<[^>]+>')
_MD_HEADING = re.compile(r'^\s{0,3}#{1,6}\s*', re.MULTILINE)
_MD_FENCE = re.compile(r'^\s*(```|~~~).*$', re.MULTILINE)
_MD_EMPHASIS = re.compile(r'(\*\*|__|~~)(.+?)\1')
_MD_ITALIC = re.compile(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])')
_MD_CODE = re.compile(r'`([^`]*)`')
_MD_ESCAPE = re.compile(r'\\([\\`*_{}\[\]()#+\-.!|>~])')
_MD_QUOTE = re.compile(r'^\s*>\s?', re.MULTILINE)


def markdown_to_text(md: Optional[str]) -> str:
    """Markdown (as the editor stores it) as readable plain text: images
    become "[image: alt]", links "text (url)", emphasis and HTML are
    dropped, list markers kept."""
    if not md:
        return ''
    t = str(md).replace('\r\n', '\n')
    t = _MD_IMAGE.sub(lambda m: f'[image: {m.group(1)}]' if m.group(1) else '[image]', t)
    t = _HTML_IMG.sub(lambda m: f'[image: {m.group(1)}]' if m.group(1) else '[image]', t)
    t = _MD_LINK.sub(lambda m: m.group(1) if m.group(1) == m.group(2) else f'{m.group(1)} ({m.group(2)})', t)
    t = _HTML_BR.sub('\n', t)
    t = _HTML_TAG.sub('', t)
    t = _MD_FENCE.sub('', t)
    t = _MD_HEADING.sub('', t)
    t = _MD_QUOTE.sub('', t)
    t = _MD_EMPHASIS.sub(r'\2', t)
    t = _MD_ITALIC.sub(r'\1', t)
    t = _MD_CODE.sub(r'\1', t)
    t = _MD_ESCAPE.sub(r'\1', t)
    t = html.unescape(t)
    t = re.sub(r'[ \t]+\n', '\n', t)
    return re.sub(r'\n{3,}', '\n\n', t).strip()


class FindingsSpreadsheetError(ValueError):
    """The request can't make a spreadsheet (the layout has no Findings section)."""


class XLSXReportGenerator:
    """The findings spreadsheet for one generate request."""

    def __init__(self, engagement, sections, findings, testcases, cleanup_artifacts=None, theme=None,
                 marking_profile=None, finding_custom_fields=None, finding_statuses=None,
                 detection_results=None, block_inputs=None):
        self.engagement = engagement
        self.doc = build_report_document(
            engagement, sections, findings, testcases, cleanup_artifacts,
            theme=theme, marking_profile=marking_profile, finding_custom_fields=finding_custom_fields,
            default_title=_DEFAULTS['cover_title'], finding_statuses=finding_statuses,
            detection_results=detection_results,
            **(block_inputs or {}))
        self.author: Optional[str] = None

    def _classification(self, item) -> str:
        m = item.mark
        if not m:
            return ''
        return m.token or ' '.join(p for p in (m.level, m.suffix) if p)

    def generate(self) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        doc = self.doc
        if not doc.includes('FINDINGS'):
            raise FindingsSpreadsheetError(
                'This layout has no Findings section, so the spreadsheet would be empty. '
                'Pick a layout with a Findings section.')

        marked = doc.marking is not None
        columns = list(_COLUMNS)
        label = _score_label([f.src for f in doc.findings]) if doc.findings else 'Score'
        columns[3] = ('CVSS score' if 'CVSS' in label.upper() else f'{label} score'[:40], 10)
        if marked:
            columns.append(('Classification', 16))
        ncols = len(columns)

        wb = Workbook()
        ws = wb.active
        ws.title = 'Findings'
        props = wb.properties
        props.title = safe_cell(f'{doc.title}: {doc.engagement_name}')[:255]
        props.subject = 'Findings'
        props.creator = safe_cell(self.author or 'RedWire')[:255]
        if doc.reference:
            props.identifier = safe_cell(doc.reference)[:255]
        if doc.version:
            props.version = safe_cell(doc.version)[:255]

        wrap_top = Alignment(wrap_text=True, vertical='top')
        row = 1
        top_rows = []
        if doc.banner:  # the overall classification, first
            top_rows.append((doc.banner.text, doc.banner.bg, doc.banner.fg))
        for text, bg, fg in top_rows:
            c = ws.cell(row=row, column=1, value=safe_cell(text))
            c.font = Font(bold=True, color=_rgb(fg, '000000'))
            c.fill = PatternFill('solid', fgColor=_rgb(bg, 'FFFFFF'))
            c.alignment = Alignment(horizontal='center', vertical='center')
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
            row += 1

        header_row = row
        head_font = Font(bold=True, color='FFFFFF')
        head_fill = PatternFill('solid', fgColor='1E293B')
        for i, (name, width) in enumerate(columns, 1):
            c = ws.cell(row=header_row, column=i, value=name)
            c.font, c.fill = head_font, head_fill
            c.alignment = Alignment(vertical='center', wrap_text=True)
            ws.column_dimensions[get_column_letter(i)].width = width

        for f in doc.findings:
            row += 1
            fields = {fl.key: fl.markdown for fl in f.fields}
            score = f.score
            score_val = score['score'] if score.get('numeric') else (score.get('outcome') or None)
            created = getattr(f.src, 'created_at', None)
            values = [
                safe_cell(f.ref), safe_cell(f.title), safe_cell(f.severity.title()),
                score_val if isinstance(score_val, float) else safe_cell(score_val),
                safe_cell(score.get('vector')), safe_cell(f.status_label),
                safe_cell(', '.join(a.name for a in f.assets)),
                safe_cell(markdown_to_text(fields.get('description'))),
                safe_cell(markdown_to_text(fields.get('impact'))),
                safe_cell(markdown_to_text(fields.get('mitigations'))),
                safe_cell(markdown_to_text(fields.get('fix_verification'))),
                safe_cell(markdown_to_text(fields.get('references'))),
                created.date() if created is not None else None,
            ]
            if marked:
                values.append(safe_cell(self._classification(f)))
            for i, v in enumerate(values, 1):
                c = ws.cell(row=row, column=i, value=v if v != '' else None)
                c.alignment = wrap_top
            ws.cell(row=row, column=_DATE_COLUMN).number_format = 'yyyy-mm-dd'
            ws.cell(row=row, column=4).number_format = '0.0'
            sev = _SEV_FILL.get(f.severity)
            if sev:
                ws.cell(row=row, column=3).fill = PatternFill('solid', fgColor=sev)

        ws.freeze_panes = ws.cell(row=header_row + 1, column=2)
        ws.auto_filter.ref = f'A{header_row}:{get_column_letter(ncols)}{max(row, header_row)}'
        ws.print_title_rows = f'{header_row}:{header_row}'

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
