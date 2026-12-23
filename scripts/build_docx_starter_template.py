#!/usr/bin/env python3
"""Build the starter Word report template (backend/report_templates/docx/starter.docx).

The starter is what Word reports use when no template is chosen and no
default is set, and what "Download starter template" hands out as a base to
customise. It shows every construct the authoring guide describes: a cover,
a table-of-contents field, a classification header and footer, and the
layout's sections in the layout's order: text sections, a severity summary
table and the findings loop with evidence, the test case and cleanup
tables, and every other block's body (key facts, detection results,
document control ...).

It needs python-docx, which the backend image has. From the repo root:

    docker compose -f docker-compose.dev.yml exec -T -w /app backend \\
        python - < scripts/build_docx_starter_template.py

(run that way it writes /app/report_templates/docx/starter.docx, i.e.
backend/report_templates/docx/starter.docx), or with a local python-docx:

    python scripts/build_docx_starter_template.py [--out PATH]

Then check it renders: the backend test suite validates it
(tests/test_docx_templates.py::test_starter_validates_and_renders).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ACCENT = RGBColor(0xDC, 0x26, 0x26)
INK = RGBColor(0x0F, 0x17, 0x2A)
MUTED = RGBColor(0x64, 0x74, 0x8B)
HEAD_FILL = '1E293B'


def _default_out() -> Path:
    for candidate in (Path('report_templates'), Path('backend/report_templates')):
        if candidate.is_dir():
            return candidate / 'docx' / 'starter.docx'
    return Path(__file__).resolve().parents[1] / 'backend' / 'report_templates' / 'docx' / 'starter.docx'


def _shade(cell, fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), fill)
    tcPr.append(shd)


def _field(paragraph, instr: str, placeholder: str = '') -> None:
    """A complex field (TOC, PAGE) Word computes when it updates fields."""
    def fld(kind):
        r = paragraph.add_run()
        el = OxmlElement('w:fldChar')
        el.set(qn('w:fldCharType'), kind)
        r._r.append(el)
        return r
    fld('begin')
    r = paragraph.add_run()
    it = OxmlElement('w:instrText')
    it.set(qn('xml:space'), 'preserve')
    it.text = f' {instr} '
    r._r.append(it)
    fld('separate')
    if placeholder:
        paragraph.add_run(placeholder)
    fld('end')


def _tag(doc, text: str) -> None:
    """A paragraph holding only a docxtpl paragraph tag ({%p ... %})."""
    doc.add_paragraph(text)


def _p(doc_or_cell, text: str = '', style: str | None = None, *, bold=False, size=None, color=None,
       align=None, italic=False):
    p = doc_or_cell.add_paragraph(style=style) if style else doc_or_cell.add_paragraph()
    if text:
        r = p.add_run(text)
        r.bold = bold or None
        r.italic = italic or None
        if size:
            r.font.size = Pt(size)
        if color is not None:
            r.font.color.rgb = color
    if align is not None:
        p.alignment = align
    return p


def _cell(cell, text: str, *, bold=False, color=None, align=None):
    p = cell.paragraphs[0]
    r = p.add_run(text)
    r.bold = bold or None
    if color is not None:
        r.font.color.rgb = color
    if align is not None:
        p.alignment = align
    return p


def _header_row(table, labels):
    for cell, label in zip(table.rows[0].cells, labels):
        _shade(cell, HEAD_FILL)
        _cell(cell, label, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))


def _loop_table(doc, labels, row_cells, loop: str, widths=None):
    """Header row, then one row per item: {%tr for %} / data / {%tr endfor %}."""
    t = doc.add_table(rows=4, cols=len(labels))
    t.style = 'Markdown Table'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _header_row(t, labels)
    _cell(t.rows[1].cells[0], f'{{%tr {loop} %}}')
    for cell, text in zip(t.rows[2].cells, row_cells):
        if isinstance(text, tuple):
            text, kw = text
            _cell(cell, text, **kw)
        else:
            _cell(cell, text)
    _cell(t.rows[3].cells[0], '{%tr endfor %}')
    if widths:
        for row in t.rows:
            for cell, w in zip(row.cells, widths):
                cell.width = Inches(w)
    return t


def _styles(doc) -> None:
    st = doc.styles
    normal = st['Normal']
    normal.font.name = 'Calibri'
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(6)
    for name, size in (('Heading 1', 18), ('Heading 2', 14), ('Heading 3', 12)):
        s = st[name]
        s.font.name = 'Calibri'
        s.font.size = Pt(size)
        s.font.color.rgb = INK
    st['Title'].font.color.rgb = INK
    # The converter's hooks: when a template defines these, markdown content
    # uses them instead of direct formatting (see the authoring guide).
    code = st.add_style('Markdown Code', WD_STYLE_TYPE.PARAGRAPH)
    code.base_style = normal
    code.font.name = 'Consolas'
    code.font.size = Pt(9)
    code.paragraph_format.space_before = Pt(4)
    code.paragraph_format.space_after = Pt(6)
    pPr = code.element.get_or_add_pPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), 'F1F5F9')
    pPr.append(shd)
    table = st.add_style('Markdown Table', WD_STYLE_TYPE.TABLE)
    table.base_style = st['Table Grid']


def build(out: Path) -> None:
    doc = Document()
    _styles(doc)
    section = doc.sections[0]
    section.orientation = WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    for side in ('left_margin', 'right_margin', 'top_margin', 'bottom_margin'):
        setattr(section, side, Inches(1))

    # Header and footer: the classification banner on every page.
    hp = section.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = hp.add_run('{% if marking.banner %}{{ marking.banner }}{% endif %}')
    hr.bold = True
    hr.font.color.rgb = ACCENT
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run('{% if marking.banner %}{{ marking.banner }}{% endif %}')
    fr.bold = True
    fr.font.color.rgb = ACCENT
    pg = section.footer.add_paragraph()
    pg.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = pg.add_run('{{ report.title }} · Page ')
    run.font.size = Pt(8)
    run.font.color.rgb = MUTED
    _field(pg, 'PAGE', '1')

    # ── Cover ────────────────────────────────────────────────────────────────
    for _ in range(5):
        doc.add_paragraph()
    _p(doc, '{{ report.title }}', 'Title')
    _tag(doc, '{%p if report.subtitle %}')
    _p(doc, '{{ report.subtitle }}', 'Subtitle')
    _tag(doc, '{%p endif %}')
    _p(doc, 'Prepared for {{ client.name }}', size=14, color=INK, bold=True)
    _p(doc, '{{ engagement.name }}', size=12, color=MUTED)
    _p(doc, '{{ report.date }}', size=11, color=MUTED)
    _p(doc, "{% if report.version %}Version {{ report.version }}{% endif %}"
            "{% if report.version and report.ref %} · {% endif %}"
            "{% if report.ref %}Reference {{ report.ref }}{% endif %}", size=10, color=MUTED)
    _tag(doc, '{%p if marking.distribution_statement %}')
    _p(doc, '{{ marking.distribution_statement }}', italic=True, size=9, color=MUTED)
    _tag(doc, '{%p endif %}')
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ── Table of contents ────────────────────────────────────────────────────
    _p(doc, 'Contents', 'TOC Heading')
    _field(doc.add_paragraph(), 'TOC \\o "1-3" \\h \\z \\u',
           'Right-click here and choose Update Field to build the table of contents.')
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ── The layout's sections, in the layout's order ────────────────────────
    # Text sections print their content; a Findings, Test Cases or Cleanup
    # section prints that part of the report where the layout puts it, under
    # the section's own title.
    _tag(doc, '{%p for s in sections %}')
    _tag(doc, '{%p if s.page_break_before and not loop.first %}')
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    _tag(doc, '{%p endif %}')
    _tag(doc, "{%p if s.kind == 'TEXT' %}")
    _p(doc, '{% if s.heading_mark %}{{ s.heading_mark }} {% endif %}{{ s.title }}', 'Heading 1')
    _tag(doc, '{{p s.content }}')

    # ── Findings: summary tables, then each finding ─────────────────────────
    _tag(doc, "{%p elif s.kind == 'FINDINGS' %}")
    _p(doc, "{% if s.heading_mark %}{{ s.heading_mark }} {% endif %}{{ s.title or 'Findings' }}", 'Heading 1')
    _tag(doc, '{%p if findings %}')
    _p(doc, 'The assessment identified {{ counts.findings }} finding{% if counts.findings != 1 %}s{% endif %}.'
            '{% if marking.default_mark %} {{ marking.default_mark }}{% endif %}')
    _loop_table(doc, ['Severity', 'Findings'],
                [('{% cellbg row.color %}{{ row.label }}', {'bold': True, 'color': RGBColor(0xFF, 0xFF, 0xFF)}),
                 '{{ row.count }}'],
                'for row in counts.severity_rows', widths=[2.0, 1.2])
    doc.add_paragraph()
    _loop_table(doc, ['Ref', 'Finding', 'Severity', 'Status'],
                ['{{ f.ref }}', '{% if f.mark %}{{ f.mark }} {% endif %}{{ f.title }}',
                 ('{% cellbg f.severity_color %}{{ f.severity_label }}',
                  {'bold': True, 'color': RGBColor(0xFF, 0xFF, 0xFF)}),
                 '{{ f.status_label }}'],
                'for f in findings', widths=[0.6, 3.6, 1.0, 1.3])
    _tag(doc, '{%p for f in findings %}')
    _p(doc, '{% if f.mark %}{{ f.mark }} {% endif %}{{ f.ref }}: {{ f.title }}', 'Heading 2')
    meta = doc.add_table(rows=5, cols=2)
    meta.style = 'Markdown Table'
    rows = [('Severity', ('{% cellbg f.severity_color %}{{ f.severity_label }}',
                          {'bold': True, 'color': RGBColor(0xFF, 0xFF, 0xFF)})),
            ('Status', '{{ f.status_label }}'),
            ('{{ f.score.label }}', "{{ f.score.text or 'Not scored' }}"),
            ('Category', "{{ f.category or '—' }}"),
            ('Affected assets', "{{ f.asset_names or '—' }}")]
    for row, (label, value) in zip(meta.rows, rows):
        _shade(row.cells[0], 'F1F5F9')
        _cell(row.cells[0], label, bold=True)
        if isinstance(value, tuple):
            _cell(row.cells[1], value[0], **value[1])
        else:
            _cell(row.cells[1], value)
        row.cells[0].width, row.cells[1].width = Inches(1.6), Inches(4.9)
    # Finding history: "Previously reported as F04 in ..." (findings[].previously).
    _tag(doc, '{%p for line in f.previously %}')
    _p(doc, '{% if f.mark %}{{ f.mark }} {% endif %}{{ line }}', italic=True, color=MUTED)
    _tag(doc, '{%p endfor %}')
    _tag(doc, '{%p if f.custom_fields %}')
    _loop_table(doc, ['Field', 'Value'], ['{{ cf.label }}', '{{ cf.value }}'],
                'for cf in f.custom_fields', widths=[1.6, 4.9])
    _tag(doc, '{%p endif %}')
    _tag(doc, '{%p for fld in f.fields %}')
    _p(doc, '{{ fld.label }}', 'Heading 3')
    _tag(doc, '{{p fld }}')
    _tag(doc, '{%p endfor %}')
    _tag(doc, '{%p if f.evidence %}')
    _p(doc, 'Evidence', 'Heading 3')
    _tag(doc, '{%p for e in f.evidence %}')
    _tag(doc, '{%p if e.image %}')
    _p(doc, '{{ e.image }}', align=WD_ALIGN_PARAGRAPH.CENTER)
    _tag(doc, '{%p endif %}')
    _p(doc, 'Figure {{ f.ref }}.{{ loop.index }}: {{ e.caption }}{% if e.mark %} {{ e.mark }}{% endif %}'
            '{% if not e.image %} (attached file {{ e.filename }}){% endif %}', 'Caption')
    _tag(doc, '{%p endfor %}')
    _tag(doc, '{%p endif %}')
    _tag(doc, '{%p endfor %}')
    _tag(doc, '{%p else %}')
    _p(doc, 'No findings recorded.')
    _tag(doc, '{%p endif %}')

    # ── Test cases ──────────────────────────────────────────────────────────
    _tag(doc, "{%p elif s.kind == 'TESTCASES' %}")
    _p(doc, "{% if s.heading_mark %}{{ s.heading_mark }} {% endif %}{{ s.title or 'Test Cases' }}", 'Heading 1')
    _tag(doc, '{%p if testcases %}')
    _p(doc, '{{ counts.testcases.total }} test case{% if counts.testcases.total != 1 %}s{% endif %}, '
            '{{ counts.testcases.executed }} executed: '
            '{{ counts.testcases.passed }} attack{% if counts.testcases.passed != 1 %}s{% endif %} succeeded, '
            '{{ counts.testcases.failed }} blocked.'
            '{% if counts.shows_detection %} Detection: {{ counts.testcases.detected }} detected, '
            '{{ counts.testcases.partial }} partially detected, {{ counts.testcases.missed }} missed.{% endif %}')
    _loop_table(doc, ['#', 'Test case', 'Result', 'Detection', 'Findings'],
                ['{{ t.number }}', '{% if t.mark %}{{ t.mark }} {% endif %}{{ t.title }}', '{{ t.status_label }}',
                 '{{ t.detection }}', "{{ t.finding_refs or '—' }}"],
                'for t in testcases', widths=[0.6, 3.0, 1.0, 1.1, 0.8])
    # Test case evidence (the test cases block's evidence option: empty
    # lists when it is "none"), numbered per test case as finding evidence.
    _tag(doc, '{%p for t in testcases if t.evidence %}')
    _p(doc, '{% if t.mark %}{{ t.mark }} {% endif %}{{ t.number }} {{ t.title }}: evidence', 'Heading 3')
    _tag(doc, '{%p for e in t.evidence %}')
    _tag(doc, '{%p if e.image %}')
    _p(doc, '{{ e.image }}', align=WD_ALIGN_PARAGRAPH.CENTER)
    _tag(doc, '{%p endif %}')
    _p(doc, 'Figure T{{ t.number }}.{{ loop.index }}: {{ e.caption }}{% if e.mark %} {{ e.mark }}{% endif %}'
            '{% if not e.image %} (attached file {{ e.filename }}){% endif %}', 'Caption')
    _tag(doc, '{%p endfor %}')
    _tag(doc, '{%p endfor %}')
    _tag(doc, '{%p else %}')
    _p(doc, 'No test cases recorded.')
    _tag(doc, '{%p endif %}')

    # ── Cleanup ─────────────────────────────────────────────────────────────
    _tag(doc, "{%p elif s.kind == 'CLEANUP_ARTIFACTS' %}")
    _p(doc, "{% if s.heading_mark %}{{ s.heading_mark }} {% endif %}{{ s.title or 'Cleanup' }}", 'Heading 1')
    _tag(doc, '{%p if cleanup %}')
    _loop_table(doc, ['Artifact', 'Type', 'Location', 'Status', 'Findings'],
                ['{% if c.mark %}{{ c.mark }} {% endif %}{{ c.title }}', '{{ c.type }}', "{{ c.location or '—' }}",
                 '{{ c.status }}', "{{ c.finding_refs|join(', ') or '—' }}"],
                'for c in cleanup', widths=[2.0, 1.2, 1.4, 0.9, 1.0])
    _tag(doc, '{%p else %}')
    _p(doc, 'No cleanup artifacts recorded.')
    _tag(doc, '{%p endif %}')

    # ── Every other block (key facts, risk overview, attack narrative,
    # detection results, retest results, document control ...): its body
    # holds what the PDF prints, as Word tables, figures and text.
    _tag(doc, "{%p elif s.kind == 'BLOCK' %}")
    _tag(doc, '{%p if s.title %}')
    _p(doc, '{% if s.heading_mark %}{{ s.heading_mark }} {% endif %}{{ s.title }}', 'Heading 1')
    _tag(doc, '{%p endif %}')
    _tag(doc, '{{p s.body }}')
    _tag(doc, '{%p endif %}')
    _tag(doc, '{%p endfor %}')

    doc.core_properties.title = 'RedWire report'
    doc.core_properties.author = 'RedWire'
    doc.core_properties.comments = 'Starter Word template. See Help → Word report templates.'
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    print(f'wrote {out}')


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--out', type=Path, default=None)
    args = ap.parse_args()
    build(args.out or _default_out())


if __name__ == '__main__':
    main()
