"""A block's body (``sections[].body``) → real Word content.

The parts come from ``utils/reports/portable.py``: the block built as the
PDF builds it (same data, options, disclosure rule and marks), turned into
paragraphs, figure tiles, tables and figures here, in the render process.
Like the markdown converter, nothing is copied into the output as XML:
every piece of text goes through python-docx, which escapes it.

Figures (the attack path, the fixes' attack graph, the risk overview's
charts) are ``svg.py`` SVG, built from numbers and escaped labels only.
Word shows PNG everywhere, so each is drawn to a PDF page by WeasyPrint
(fonts from the bundled catalogue through the paged engine's fetcher, which
fetches nothing else) and rasterised with pypdfium2, both already used by
the PDF engine. The figure's text alternative goes into the picture's alt
text (``descr``).

Look and feel follow the converter: the template's ``Markdown Table`` /
``Markdown Body`` / ``Heading 2`` / ``Caption`` styles when it has them,
direct formatting otherwise.
"""
from __future__ import annotations

import io
import logging
import re
from typing import Optional

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor

from utils.reports.word.markdown_docx import _Ctx, _set_shading

logger = logging.getLogger(__name__)

MUTED = '64748B'
INK = '0F172A'
HEAD_FILL = 'E2E8F0'
GROUP_FILL = 'F1F5F9'
TILE_FILL = 'F8FAFC'
RULE = 'CBD5E1'
_HEX = re.compile(r'[0-9A-Fa-f]{6}')
_SIZE = re.compile(r'width="([0-9.]+)pt" height="([0-9.]+)pt"')
_RW_FAMILY = re.compile(r"'(RW [A-Za-z ]+)'")
# Rasterising scale (72 dpi × 2.5 = 180 dpi): sharp in print, small files.
RASTER_SCALE = 2.5
_EMU_PER_PT = 12700


def _hex(value: Optional[str], fallback: str = INK) -> str:
    v = str(value or '').lstrip('#')
    return v.upper() if _HEX.fullmatch(v) else fallback


def svg_png(svg: str) -> Optional[tuple[bytes, float, float]]:
    """``(png, width_pt, height_pt)`` of an ``svg.py`` figure, or None."""
    m = _SIZE.search(svg[:800])
    if not m:
        return None
    w, h = float(m.group(1)), float(m.group(2))
    if not (0 < w < 5000 and 0 < h < 5000):
        return None
    from weasyprint import HTML
    from weasyprint.text.fonts import FontConfiguration
    import pypdfium2 as pdfium
    from utils.reports.font_catalog import FAMILIES, font_face_css, needs_cjk
    from utils.reports.paged.fetcher import BASE_URL, JobFetcher
    families = sorted({f for f in _RW_FAMILY.findall(svg) if f in FAMILIES})
    css = font_face_css(families, cjk=needs_cjk(svg))
    page = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{css}\n'
            f'@page{{size:{w:.2f}pt {h:.2f}pt;margin:0}}html,body{{margin:0;padding:0;background:#fff}}'
            f'svg{{display:block}}</style></head><body>{svg}</body></html>')
    pdf = HTML(string=page, base_url=BASE_URL, url_fetcher=JobFetcher()).write_pdf(font_config=FontConfiguration())
    doc = pdfium.PdfDocument(pdf)
    try:
        image = doc[0].render(scale=RASTER_SCALE).to_pil()
        out = io.BytesIO()
        image.convert('RGB').save(out, 'PNG', optimize=True)
    finally:
        doc.close()
    return out.getvalue(), w, h


class _Writer:
    def __init__(self, conv, container, tones: dict):
        self.conv = conv
        self.container = container
        self.ctx = _Ctx(container)
        self.tones = {k: _hex(v, MUTED) for k, v in (tones or {}).items()}
        self.last = False

    # ── small pieces ───────────────────────────────────────────────────────
    def tone(self, name: str) -> Optional[str]:
        return self.tones.get(name or '')

    @staticmethod
    def run(p, text: str, *, bold=False, italic=False, size=None, color=None):
        r = p.add_run(text)
        if bold:
            r.bold = True
        if italic:
            r.italic = True
        if size:
            r.font.size = Pt(size)
        if color:
            r.font.color.rgb = RGBColor.from_string(color)
        return r

    def mark(self, p, m: Optional[dict], size=None, color: Optional[str] = None) -> None:
        """A portion mark before the text it marks, as the starter prints
        marks (``{{ f.mark }} {{ f.title }}``): plain text."""
        if m and m.get('token'):
            self.run(p, m['token'] + ' ', size=size, color=color)

    def para(self, container=None, style: Optional[str] = None):
        ctx = self.ctx if container is None else _Ctx(container)
        return self.conv._para(ctx, style)

    # ── parts ──────────────────────────────────────────────────────────────
    def part(self, p: dict) -> None:
        fn = getattr(self, f"_{p.get('t')}", None)
        if fn is not None:
            fn(p)

    def _p(self, p: dict) -> None:
        para = self.para()
        # An intro line stays with what it introduces (and so its heading).
        para.paragraph_format.keep_with_next = not self.last
        s = p.get('s') or ''
        if s == 'muted':
            self.run(para, p.get('text') or '', size=9, color=MUTED)
        else:
            self.run(para, p.get('text') or '', bold=s == 'lead')

    def _h(self, p: dict) -> None:
        style = 'Heading 2' if self.conv._has('Heading 2') else None
        para = self.para(style=style)
        para.paragraph_format.keep_with_next = True
        self.mark(para, p.get('mark'))
        color = self.tone(p.get('tone'))
        self.run(para, p.get('text') or '', bold=style is None, size=None if style else 12, color=color)

    def _md(self, p: dict) -> None:
        self.conv.markdown_into(self.container, p.get('md') or '')

    def _strip(self, m: Optional[dict]) -> None:
        """A table's or figure's mark on a line of its own above it."""
        if m and m.get('token'):
            para = self.para()
            para.paragraph_format.keep_with_next = True
            para.paragraph_format.space_after = Pt(2)
            self.mark(para, m, size=8, color=MUTED)

    def _table(self, p: dict) -> None:
        cols = p.get('cols') or []
        rows = p.get('rows') or []
        if not cols:
            return
        t = self.new_table(1 + len(rows), len(cols))
        self.header(t.rows[0], [c.get('label') or '' for c in cols], p.get('mark'))
        for r_i, row in enumerate(rows, 1):
            tr = t.rows[r_i]
            if 'group' in row:
                cell = tr.cells[0].merge(tr.cells[-1]) if len(cols) > 1 else tr.cells[0]
                _set_shading(cell._tc.get_or_add_tcPr(), GROUP_FILL)
                para = cell.paragraphs[0]
                self.run(para, row.get('group') or '', bold=True, size=9)
                if row.get('sub'):
                    r = self.run(para, '  ' + row['sub'], size=8, color=MUTED)
                    self.conv._code_font(r)
                continue
            for c_i, c in enumerate(row.get('cells') or []):
                if c_i < len(cols):
                    self.cell(tr.cells[c_i], c or {}, cols[c_i])
        self.widths(t, cols, rows, p.get('mark'))
        if p.get('caption'):
            para = self.para()
            self.run(para, p['caption'], size=8, color=MUTED, italic=True)
        else:
            self.spacer()

    def _kv(self, p: dict) -> None:
        rows = p.get('rows') or []
        if not rows:
            return
        t = self.new_table(len(rows), 2)
        for i, (label, value) in enumerate(rows):
            a, b = t.rows[i].cells
            _set_shading(a._tc.get_or_add_tcPr(), GROUP_FILL)
            pa = a.paragraphs[0]
            if i == 0:
                self.mark(pa, p.get('mark'), size=8)
            self.run(pa, label, bold=True)
            self.run(b.paragraphs[0], value or '')
        self.set_widths(t, [0.3, 0.7])
        self.spacer()

    def _tiles(self, p: dict) -> None:
        items = p.get('items') or []
        if not items:
            return
        self._strip(p.get('mark'))
        t = self.new_table(1, len(items), style=False)
        for cell, it in zip(t.rows[0].cells, items):
            _set_shading(cell._tc.get_or_add_tcPr(), TILE_FILL)
            p1 = cell.paragraphs[0]
            p1.paragraph_format.space_after = Pt(0)
            self.run(p1, str(it.get('value') or ''), bold=True, size=20, color=self.tone(it.get('tone')) or INK)
            p2 = cell.add_paragraph()
            p2.paragraph_format.space_after = Pt(2)
            # Small capitals as formatting: the text stays as written.
            self.run(p2, str(it.get('label') or ''), size=7.5, color=MUTED, bold=True).font.all_caps = True
            if it.get('note'):
                self.run(cell.add_paragraph(), it['note'], size=8, color=MUTED)
            for para in cell.paragraphs:
                para.paragraph_format.keep_with_next = True
        self.borders(t, color='FFFFFF', size=12)
        self.spacer()

    def _heatmap(self, p: dict) -> None:
        cols = p.get('cols') or []
        rows = p.get('rows') or []
        if not cols:
            return
        t = self.new_table(1 + len(rows), len(cols))
        self.header(t.rows[0], cols, p.get('mark'), size=8)
        for r_i, row in enumerate(rows, 1):
            for c_i, c in enumerate(row[:len(cols)]):
                cell = t.rows[r_i].cells[c_i]
                if not c:
                    continue
                assessed = c.get('tone') != 'out-not_assessed'
                fill = self.tone(c.get('tone')) if assessed else GROUP_FILL
                _set_shading(cell._tc.get_or_add_tcPr(), fill or GROUP_FILL)
                fg = 'FFFFFF' if assessed else INK
                para = cell.paragraphs[0]
                self.mark(para, c.get('mark'), size=7, color=fg)
                r = self.run(para, c.get('id') or '', bold=True, size=8, color=fg)
                self.conv._code_font(r)
                r.font.size = Pt(8)
                if c.get('name'):
                    self.run(cell.add_paragraph(), c['name'], size=8, color=fg)
                self.run(cell.add_paragraph(), c.get('label') or '', size=7, italic=True, color=fg)
        self.set_widths(t, [1 / len(cols)] * len(cols))
        para = self.para()
        for tone, label in p.get('legend') or []:
            self.run(para, '■ ', color=self.tone(tone) or MUTED, size=9)
            self.run(para, f'{label}   ', size=8, color=MUTED)

    def _figure(self, p: dict) -> None:
        svg = str(p.get('svg') or '')
        alt = p.get('alt') or p.get('caption') or 'Figure'
        drawn = None
        try:
            drawn = svg_png(svg) if svg else None
        except Exception:
            logger.warning('Word report: a figure could not be drawn; its description is printed', exc_info=True)
        self._strip(p.get('mark'))
        para = self.para()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if drawn:
            png, w_pt, h_pt = drawn
            w, h = int(w_pt * _EMU_PER_PT), int(h_pt * _EMU_PER_PT)
            ratio = min(1.0, self.conv.max_width / w, self.conv.max_height / h)
            run = para.add_run()
            run.add_picture(io.BytesIO(png), width=Emu(int(w * ratio)), height=Emu(int(h * ratio)))
            for pr in run._r.xpath('.//wp:docPr'):
                pr.set('descr', alt[:2000])
                pr.set('title', alt[:200])
        else:
            self.run(para, f'[figure: {alt}]', italic=True, color=MUTED)
        caption = p.get('caption') or ''
        if caption:
            cap = self.para(style='Caption' if self.conv._has('Caption') else None)
            if self.conv._has('Caption'):
                self.run(cap, caption)
            else:
                self.run(cap, caption, italic=True, size=9, color=MUTED)

    # ── tables ─────────────────────────────────────────────────────────────
    def new_table(self, rows: int, cols: int, style: bool = True):
        t = self.container.add_table(rows, cols, Emu(self.conv.max_width))
        if style and self.conv._has('Markdown Table'):
            t.style = 'Markdown Table'
        elif style and self.conv._has('Table Grid'):
            t.style = 'Table Grid'
        elif style:
            self.borders(t)
        t.autofit = False
        return t

    @staticmethod
    def borders(t, color: str = RULE, size: int = 4) -> None:
        tblPr = t._tbl.tblPr
        for old in tblPr.findall(qn('w:tblBorders')):
            tblPr.remove(old)
        borders = OxmlElement('w:tblBorders')
        for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            b = OxmlElement(f'w:{side}')
            b.set(qn('w:val'), 'single')
            b.set(qn('w:sz'), str(size))
            b.set(qn('w:space'), '0')
            b.set(qn('w:color'), color)
            borders.append(b)
        tblPr.append(borders)

    def header(self, tr, labels: list, mark: Optional[dict], size=None) -> None:
        trPr = tr._tr.get_or_add_trPr()
        rep = OxmlElement('w:tblHeader')
        rep.set(qn('w:val'), 'true')
        trPr.append(rep)
        for i, (cell, label) in enumerate(zip(tr.cells, labels)):
            _set_shading(cell._tc.get_or_add_tcPr(), HEAD_FILL)
            para = cell.paragraphs[0]
            if i == 0:
                self.mark(para, mark, size=size)
            self.run(para, label, bold=True, size=size)

    def cell(self, cell, c: dict, col: dict) -> None:
        para = cell.paragraphs[0]
        if col.get('num') or c.get('num'):
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        self.mark(para, c.get('mark'))
        if c.get('code'):
            r = para.add_run(c['code'])
            self.conv._code_font(r)
            if c.get('text'):
                para.add_run(' ')
        tone = c.get('tone') or ''
        text = c.get('text') or ''
        if tone.startswith('sev-') and text:
            _set_shading(cell._tc.get_or_add_tcPr(), self.tone(tone) or MUTED)
            self.run(para, text, bold=True, color='FFFFFF')
        elif tone and text:
            self.run(para, text, bold=True, color=self.tone(tone))
        elif c.get('muted'):
            self.run(para, text, italic=True, color=MUTED)
        elif text:
            self.run(para, text)
        for line in c.get('sub') or []:
            if line:
                sp = cell.add_paragraph()
                sp.paragraph_format.space_after = Pt(0)
                self.run(sp, line, size=8.5, color=MUTED)
        if c.get('md'):
            self.conv.markdown_into(cell, c['md'])

    def widths(self, t, cols: list, rows: list, mark: Optional[dict] = None) -> None:
        """Column widths from the text in each, in characters: every column
        at least as wide as its longest word (and its heading), the rest of
        the page shared by how much more each would like."""
        def tok(m):
            return len(m['token']) + 1 if m and m.get('token') else 0
        low, want = [], []
        for i, c in enumerate(cols):
            head = len(str(c.get('label') or '')) * 1.15 + (tok(mark) if i == 0 else 0) + 1
            low.append(head)
            want.append(head)
        for row in rows:
            for i, c in enumerate(row.get('cells') or []):
                if i >= len(cols) or not c:
                    continue
                text = ' '.join(x for x in (str(c.get('code') or ''), str(c.get('text') or '')) if x)
                lines = [text] + [str(x) for x in c.get('sub') or []]
                words = [w for ln in lines for w in ln.split()]
                low[i] = max(low[i], max((len(w) for w in words), default=0) + tok(c.get('mark')) + 1)
                want[i] = max(want[i], max(len(ln) for ln in lines) + tok(c.get('mark')) + 1,
                              40 if c.get('md') else 0)
        avail = self.conv.max_width / 914400 * 12.5          # characters across the page, roughly
        want = [min(max(w, lo), 60) for w, lo in zip(want, low)]
        if sum(want) <= avail:
            sizes = want
        else:
            spare = max(0.0, avail - sum(low))
            extra = [w - lo for w, lo in zip(want, low)]
            total = sum(extra) or 1
            sizes = [lo + spare * e / total for lo, e in zip(low, extra)]
        total = sum(sizes) or 1
        self.set_widths(t, [x / total for x in sizes])

    def set_widths(self, t, fractions: list) -> None:
        full = self.conv.max_width
        grid = t._tbl.tblGrid
        for gc, f in zip(grid.findall(qn('w:gridCol')), fractions):
            gc.set(qn('w:w'), str(int(full * f / 635)))      # EMU → twips
        for row in t.rows:
            cells = row.cells
            if len({id(c._tc) for c in cells}) < len(cells):     # a merged group row
                cells[0].width = Emu(full)
                continue
            for cell, f in zip(cells, fractions):
                cell.width = Emu(int(full * f))

    def spacer(self) -> None:
        para = self.para()
        para.paragraph_format.space_after = Pt(4)


def write(conv, container, parts: list, tones: dict) -> None:
    w = _Writer(conv, container, tones)
    parts = [p for p in parts or [] if isinstance(p, dict)]
    for i, p in enumerate(parts):
        w.last = i == len(parts) - 1
        w.part(p)
