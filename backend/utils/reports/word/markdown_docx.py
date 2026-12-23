"""Author markdown → real Word content (paragraphs, runs, tables, pictures).

The markdown is rendered with the same parser and settings as the HTML
report (``richtext.markdown_without_raw_html``: GFM tables, fenced code,
strikethrough, task lists, footnotes, raw HTML switched off), and the
resulting element tree is walked into python-docx objects. Nothing from the
markdown is copied into the output as XML: every piece of text goes through
python-docx, which escapes it, so content can't inject WordprocessingML.

Output is built in one scratch docxtpl ``Subdoc`` per render (sharing the
template's main part, so pictures and hyperlinks land in the document) and
serialized as the body XML that ``{{p field }}`` puts in place of its
paragraph.

Look and feel: if the template defines a style with one of these names it is
used, otherwise direct formatting stands in:

  Markdown Body, Markdown Heading 1-6, Markdown Code, Markdown Quote
  (paragraph styles), Markdown Table (table style), Hyperlink (character).

Images: app-hosted markdown images (``/api/markdown-images/<id>``) and
``data:image/...`` URIs are embedded, scaled down to the page width; a remote
image is never fetched: its alt text is shown, linked to the URL.
"""

from __future__ import annotations

import base64
import io
import logging
import re
from typing import Callable, Optional

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Pt
from lxml import etree

logger = logging.getLogger(__name__)

_EMU_PER_INCH = 914400
_TWIPS_PER_INCH = 1440
_INDENT = 360                    # twips per list / quote level
_MAX_DEPTH = 16                  # deeper nesting is flattened
_DATA_IMAGE_MAX = 10 * 1024 * 1024
_BULLETS = ('•', '◦', '▪')
_HEADING_PT = (16, 14, 13, 12, 11, 11)
_CODE_FONT = 'Consolas'
_CODE_FILL = 'F1F5F9'
_QUOTE_RULE = '94A3B8'
_LINK_COLOR = '0563C1'

_BLOCK_TAGS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'pre', 'blockquote', 'table',
               'hr', 'div', 'dl', 'dt', 'dd'}
_DROP = {'script', 'style', 'iframe', 'object', 'embed', 'template', 'noscript', 'svg', 'math',
         'textarea', 'title', 'head'}
_MD_IMAGE = re.compile(r'/markdown-images/([0-9A-Za-z-]{8,64})')
_DATA_URI = re.compile(r'^data:image/(png|jpe?g|gif|bmp);base64,([A-Za-z0-9+/=\s]+)$', re.I)


def markdown_image_key(image_id: str) -> str:
    return f'md:{image_id}'


def image_size(blob: bytes, max_w: int, max_h: int) -> Optional[tuple[bytes, int, int]]:
    """(blob, width, height) in EMU, scaled down to fit ``max_w`` × ``max_h``
    and never enlarged (pixels at 96 dpi); None when it isn't an image Word
    can show. A WebP / other PIL-readable image is converted to PNG."""
    from docx.image.image import Image as DocxImage
    try:
        img = DocxImage.from_blob(blob)
        px_w, px_h = img.px_width, img.px_height
    except Exception:  # silent: not a type Word reads natively; try converting it below
        try:
            from PIL import Image as PILImage
            with PILImage.open(io.BytesIO(blob)) as im:
                im.load()
                if im.mode not in ('RGB', 'RGBA'):
                    im = im.convert('RGBA')
                out = io.BytesIO()
                im.save(out, 'PNG')
            blob = out.getvalue()
            img = DocxImage.from_blob(blob)
            px_w, px_h = img.px_width, img.px_height
        except Exception:
            logger.info('Word report: an image could not be read; it is left out')
            return None
    if px_w <= 0 or px_h <= 0:
        return None
    w = px_w * _EMU_PER_INCH // 96
    h = px_h * _EMU_PER_INCH // 96
    ratio = min(max_w / w, max_h / h, 1.0)
    return blob, max(1, int(w * ratio)), max(1, int(h * ratio))


def _set_shading(pr, fill: str) -> None:
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), fill)
    pr.append(shd)


def _border(ppr, side: str, color: str, size: int = 12, space: int = 4) -> None:
    bdr = ppr.find(qn('w:pBdr'))
    if bdr is None:
        bdr = OxmlElement('w:pBdr')
        ppr.append(bdr)
    el = OxmlElement(f'w:{side}')
    el.set(qn('w:val'), 'single')
    el.set(qn('w:sz'), str(size))
    el.set(qn('w:space'), str(space))
    el.set(qn('w:color'), color)
    bdr.append(el)


class _Ctx:
    __slots__ = ('container', 'indent', 'quote', 'depth')

    def __init__(self, container, indent=0, quote=0, depth=0):
        self.container, self.indent, self.quote, self.depth = container, indent, quote, depth

    def nested(self, **kw):
        c = _Ctx(self.container, self.indent, self.quote, self.depth + 1)
        for k, v in kw.items():
            setattr(c, k, v)
        return c


class MarkdownConverter:
    """Converts markdown strings into body XML for one template render."""

    def __init__(self, tpl, images: dict, max_width: int, max_height: int):
        self.tpl = tpl
        self.images = images            # key -> bytes, fetched before the render
        self.max_width = max_width
        self.max_height = max_height
        self._subdoc = None
        self._seq = 0
        self._styles = {s.name for s in tpl.docx.styles}

    # ── entry point ───────────────────────────────────────────────────────
    def to_xml(self, text: str) -> str:
        from utils.reports.richtext import markdown_without_raw_html as _markdown_without_raw_html
        import lxml.html

        if self._subdoc is None:
            self._subdoc = self.tpl.new_subdoc()
        doc = self._subdoc.subdocx
        body = doc._body
        body.clear_content()
        self._seq += 1
        try:
            html = _markdown_without_raw_html(text or '', f'w{self._seq}')
            if html.strip():
                root = lxml.html.fragment_fromstring(html, create_parent='div')
                self._blocks(root, _Ctx(body))
        except Exception:
            # A converter bug must not fail the report: fall back to the
            # text, one paragraph per markdown paragraph.
            logger.warning('Word report: markdown conversion failed; using plain text', exc_info=True)
            body.clear_content()
            for chunk in re.split(r'\n\s*\n', text or ''):
                if chunk.strip():
                    body.add_paragraph().add_run(chunk.strip())
        out = []
        for child in body._element:
            if child.tag == qn('w:sectPr'):
                continue
            out.append(etree.tostring(child, encoding='unicode'))
        return ''.join(out)

    def parts_to_xml(self, parts: list, tones: dict) -> str:
        """A block body's parts (``word/blocks_docx.py``) as body XML."""
        from utils.reports.word import blocks_docx
        if self._subdoc is None:
            self._subdoc = self.tpl.new_subdoc()
        body = self._subdoc.subdocx._body
        body.clear_content()
        try:
            blocks_docx.write(self, body, parts, tones)
        except Exception:
            # A writer bug must not fail the report: the block's text only.
            logger.warning('Word report: a block could not be converted; using plain text', exc_info=True)
            body.clear_content()
            for p in parts or []:
                if isinstance(p, dict) and (p.get('text') or p.get('md')):
                    body.add_paragraph().add_run(str(p.get('text') or p.get('md')))
        out = []
        for child in body._element:
            if child.tag == qn('w:sectPr'):
                continue
            out.append(etree.tostring(child, encoding='unicode'))
        return ''.join(out)

    def markdown_into(self, container, text: str) -> None:
        """Author markdown appended to ``container`` (a body or a cell)."""
        from utils.reports.richtext import markdown_without_raw_html as _markdown_without_raw_html
        import lxml.html
        self._seq += 1
        html = _markdown_without_raw_html(text or '', f'w{self._seq}')
        if html.strip():
            root = lxml.html.fragment_fromstring(html, create_parent='div')
            self._blocks(root, _Ctx(container))

    # ── helpers ───────────────────────────────────────────────────────────
    def _has(self, style: str) -> bool:
        return style in self._styles

    def _para(self, ctx: _Ctx, style: Optional[str] = None, hanging: int = 0):
        p = ctx.container.add_paragraph()
        if style and self._has(style):
            p.style = style
        elif self._has('Markdown Body') and style is None:
            p.style = 'Markdown Body'
        ppr = p._p.get_or_add_pPr()
        left = ctx.indent + (ctx.quote * _INDENT)
        if left or hanging:
            ind = OxmlElement('w:ind')
            ind.set(qn('w:left'), str(left))
            if hanging:
                ind.set(qn('w:hanging'), str(hanging))
            ppr.append(ind)
        if ctx.quote and not (style == 'Markdown Quote' and self._has(style)):
            _border(ppr, 'left', _QUOTE_RULE, 18, 8)
        return p

    # ── blocks ────────────────────────────────────────────────────────────
    def _blocks(self, node, ctx: _Ctx) -> None:
        """Walk ``node``'s children; loose inline content gathers into one
        paragraph until the next block element."""
        loose = [None]

        def loose_para():
            if loose[0] is None:
                loose[0] = self._para(ctx, 'Markdown Quote' if ctx.quote else None)
            return loose[0]

        if (node.text or '').strip():
            self._text(loose_para(), node.text, {})
        for child in node:
            tag = child.tag if isinstance(child.tag, str) else ''
            if tag in _DROP:
                pass
            elif tag in _BLOCK_TAGS:
                loose[0] = None
                self._block(child, ctx)
            elif tag:
                self._inline(loose_para(), child, {})
            if (child.tail or '').strip():
                self._text(loose_para(), child.tail, {})

    def _block(self, el, ctx: _Ctx) -> None:
        tag = el.tag
        if ctx.depth > _MAX_DEPTH:
            p = self._para(ctx)
            self._text(p, el.text_content(), {})
            return
        if tag == 'p':
            p = self._para(ctx, 'Markdown Quote' if ctx.quote else None)
            self._inline_children(p, el, {})
        elif tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            level = int(tag[1])
            style = f'Markdown Heading {level}'
            p = self._para(ctx, style)
            fmt = {}
            if not self._has(style):
                fmt = {'bold': True, 'size': _HEADING_PT[level - 1]}
                p.paragraph_format.keep_with_next = True
                p.paragraph_format.space_before = Pt(8)
                p.paragraph_format.space_after = Pt(4)
            self._inline_children(p, el, fmt)
        elif tag in ('ul', 'ol'):
            self._list(el, ctx, 0)
        elif tag == 'pre':
            self._code_block(el, ctx)
        elif tag == 'blockquote':
            self._blocks(el, ctx.nested(quote=ctx.quote + 1))
        elif tag == 'table':
            self._table(el, ctx)
        elif tag == 'hr':
            p = self._para(ctx)
            _border(p._p.get_or_add_pPr(), 'bottom', 'CBD5E1', 6, 1)
        elif tag == 'dt':
            p = self._para(ctx)
            self._inline_children(p, el, {'bold': True})
        elif tag == 'dd':
            self._blocks(el, ctx.nested(indent=ctx.indent + _INDENT))
        else:  # div, dl
            self._blocks(el, ctx.nested())

    def _code_block(self, el, ctx: _Ctx) -> None:
        text = el.text_content().rstrip('\n')
        styled = self._has('Markdown Code')
        p = self._para(ctx, 'Markdown Code')
        if not styled:
            ppr = p._p.get_or_add_pPr()
            _set_shading(ppr, _CODE_FILL)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
        run = p.add_run(text)
        if not styled:
            self._code_font(run)

    def _list(self, el, ctx: _Ctx, depth: int) -> None:
        ordered = el.tag == 'ol'
        try:
            n = int(el.get('start') or 1)
        except ValueError:
            n = 1
        level_ctx = ctx.nested(indent=ctx.indent + _INDENT)
        for li in el:
            if not isinstance(li.tag, str) or li.tag != 'li':
                continue
            prefix = f'{n}.' if ordered else _BULLETS[depth % len(_BULLETS)]
            self._list_item(li, level_ctx, depth, prefix)
            n += 1

    def _list_item(self, li, ctx: _Ctx, depth: int, prefix: str) -> None:
        first = [None]

        def para():
            if first[0] is None:
                p = self._para(ctx, None, hanging=_INDENT)
                p.add_run(prefix + '\t')
                first[0] = p
            return first[0]

        if (li.text or '').strip():
            self._text(para(), li.text, {})
        for child in li:
            tag = child.tag if isinstance(child.tag, str) else ''
            if tag in ('ul', 'ol'):
                para()  # an empty item still shows its bullet
                self._list(child, ctx, depth + 1)
            elif tag == 'p':
                if first[0] is None:
                    self._inline_children(para(), child, {})
                else:
                    p = self._para(ctx)
                    self._inline_children(p, child, {})
            elif tag in _BLOCK_TAGS:
                para()
                self._block(child, ctx.nested())
            elif tag and tag not in _DROP:
                self._inline(para(), child, {})
            if (child.tail or '').strip():
                self._text(para(), child.tail, {})
        para()

    def _table(self, el, ctx: _Ctx) -> None:
        rows = [tr for tr in el.iter('tr')]
        if not rows:
            return
        ncols = max(len([c for c in tr if isinstance(c.tag, str) and c.tag in ('td', 'th')]) for tr in rows)
        if ncols == 0:
            return
        width = max(_EMU_PER_INCH, self.max_width - ctx.indent * _EMU_PER_INCH // _TWIPS_PER_INCH)
        table = ctx.container.add_table(len(rows), ncols, Emu(width))
        if self._has('Markdown Table'):
            table.style = 'Markdown Table'
        elif self._has('Table Grid'):
            table.style = 'Table Grid'
        else:
            self._table_borders(table)
        for r, tr in enumerate(rows):
            cells = [c for c in tr if isinstance(c.tag, str) and c.tag in ('td', 'th')]
            for c, cell_el in enumerate(cells):
                cell = table.cell(r, c)
                p = cell.paragraphs[0]
                head = cell_el.tag == 'th'
                align = re.search(r'text-align:\s*(left|right|center)', cell_el.get('style') or '')
                if align:
                    p.alignment = {'left': 0, 'center': 1, 'right': 2}[align.group(1)]
                if head:
                    _set_shading(cell._tc.get_or_add_tcPr(), 'E2E8F0')
                self._inline_children(p, cell_el, {'bold': True} if head else {})
        # Space after the table so following text doesn't butt against it.
        self._para(ctx)

    @staticmethod
    def _table_borders(table) -> None:
        tblPr = table._tbl.tblPr
        borders = OxmlElement('w:tblBorders')
        for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            b = OxmlElement(f'w:{side}')
            b.set(qn('w:val'), 'single')
            b.set(qn('w:sz'), '4')
            b.set(qn('w:space'), '0')
            b.set(qn('w:color'), 'CBD5E1')
            borders.append(b)
        tblPr.append(borders)

    # ── inline ────────────────────────────────────────────────────────────
    def _inline_children(self, p, el, fmt: dict) -> None:
        if el.text:
            self._text(p, el.text, fmt)
        for child in el:
            if isinstance(child.tag, str):
                self._inline(p, child, fmt)
            if child.tail:
                self._text(p, child.tail, fmt)

    def _inline(self, p, el, fmt: dict, depth: int = 0) -> None:
        tag = el.tag
        if tag in _DROP:
            return
        if depth > _MAX_DEPTH * 2:
            self._text(p, el.text_content(), fmt)
            return
        f = dict(fmt)
        if tag in ('strong', 'b'):
            f['bold'] = True
        elif tag in ('em', 'i'):
            f['italic'] = True
        elif tag in ('del', 's'):
            f['strike'] = True
        elif tag in ('u', 'ins'):
            f['underline'] = True
        elif tag == 'code':
            f['code'] = True
        elif tag == 'sup':
            f['sup'] = True
        elif tag == 'sub':
            f['sub'] = True
        elif tag == 'br':
            p.add_run().add_break()
            return
        elif tag == 'img':
            self._image(p, el, f)
            return
        elif tag == 'a':
            from utils.reports.html_sanitize import _safe_href
            href = _safe_href(el.get('href') or '')
            if href and not href.startswith('#'):
                f['link'] = href
        elif tag in _BLOCK_TAGS:
            # A block inside inline content (rare): keep its text.
            self._text(p, el.text_content(), f)
            return
        self._inline_children(p, el, f)

    def _text(self, p, text: str, fmt: dict) -> None:
        if not text:
            return
        text = text.replace('\n', ' ') if not fmt.get('keep_newlines') else text
        if fmt.get('link'):
            self._hyperlink(p, fmt['link'], text, fmt)
            return
        run = p.add_run(text)
        self._style_run(run, fmt)

    def _style_run(self, run, fmt: dict) -> None:
        if fmt.get('bold'):
            run.bold = True
        if fmt.get('italic'):
            run.italic = True
        if fmt.get('strike'):
            run.font.strike = True
        if fmt.get('underline'):
            run.underline = True
        if fmt.get('sup'):
            run.font.superscript = True
        if fmt.get('sub'):
            run.font.subscript = True
        if fmt.get('size'):
            run.font.size = Pt(fmt['size'])
        if fmt.get('code'):
            self._code_font(run)
            _set_shading(run._r.get_or_add_rPr(), 'EEF2F7')

    @staticmethod
    def _code_font(run) -> None:
        run.font.name = _CODE_FONT
        rpr = run._r.get_or_add_rPr()
        fonts = rpr.find(qn('w:rFonts'))
        if fonts is not None:
            fonts.set(qn('w:cs'), _CODE_FONT)
            fonts.set(qn('w:eastAsia'), _CODE_FONT)
        run.font.size = Pt(9)

    def _hyperlink(self, p, url: str, text: str, fmt: dict) -> None:
        r_id = self.tpl.build_url_id(url)
        link = OxmlElement('w:hyperlink')
        link.set(qn('r:id'), r_id)
        run = p.add_run(text)
        self._style_run(run, {k: v for k, v in fmt.items() if k != 'link'})
        if self._has('Hyperlink'):
            run.style = 'Hyperlink'
        else:
            run.font.color.rgb = None
            rpr = run._r.get_or_add_rPr()
            color = OxmlElement('w:color')
            color.set(qn('w:val'), _LINK_COLOR)
            rpr.append(color)
            run.underline = True
        p._p.remove(run._r)
        link.append(run._r)
        p._p.append(link)

    def _resolve(self, src: str) -> Optional[bytes]:
        m = _MD_IMAGE.search(src)
        if m:
            return self.images.get(markdown_image_key(m.group(1).rsplit('.', 1)[0]))
        d = _DATA_URI.match(src.strip())
        if d:
            if len(d.group(2)) > _DATA_IMAGE_MAX * 4 // 3:
                return None
            try:
                return base64.b64decode(d.group(2), validate=False)
            except ValueError:
                return None
        return None

    def _image(self, p, el, fmt: dict) -> None:
        src = (el.get('src') or '').strip()
        alt = (el.get('alt') or el.get('title') or '').strip()
        blob = self._resolve(src) if src else None
        sized = image_size(blob, self.max_width, self.max_height) if blob else None
        if sized:
            data, w, h = sized
            p.add_run().add_picture(io.BytesIO(data), width=Emu(w), height=Emu(h))
            return
        # Not embedded: never fetched from a remote host. Show the alt text,
        # linked to the source when it's a web address.
        from utils.reports.html_sanitize import _safe_href
        label = f'[image: {alt}]' if alt else '[image]'
        href = _safe_href(src) if src.lower().startswith(('http:', 'https:')) else None
        self._text(p, label, {**fmt, 'italic': True, **({'link': href} if href else {})})


def page_box(docx_document) -> tuple[int, int]:
    """Usable width and height (EMU) of the template's first section."""
    try:
        s = docx_document.sections[0]
        w = int(s.page_width - s.left_margin - s.right_margin)
        h = int(s.page_height - s.top_margin - s.bottom_margin)
        if w > 0 and h > 0:
            return w, h
    except (IndexError, TypeError, AttributeError):
        pass
    return 6 * _EMU_PER_INCH, 9 * _EMU_PER_INCH


ImageResolver = Callable[[str], Optional[bytes]]
