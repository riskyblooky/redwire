"""PDF page plumbing: page sizes, logo decoding, outline-aware doc template, numbered canvas."""
import logging
import base64
import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import SimpleDocTemplate
from typing import Optional
from utils.reports.common import _escape_xml
from utils.reports.pdf.fonts import fallback_markup, pdf_font
from utils.reports.pdf.text import guard_keep_with_next

logger = logging.getLogger(__name__)


def _decode_logo(logo_base64: str) -> Optional[io.BytesIO]:
    if not logo_base64:
        return None
    try:
        if ',' in logo_base64:
            logo_base64 = logo_base64.split(',', 1)[1]
        data = base64.b64decode(logo_base64)
        return io.BytesIO(data)
    except Exception:
        logger.warning("report logo is not valid base64 image data", exc_info=True)
        return None


def _get_page_size(name: str):
    if name and name.lower() == 'a4':
        return A4
    return letter


# ═══════════════════════════════════════════════════════════════════
# PDF Report Generator
# ═══════════════════════════════════════════════════════════════════

class _OutlineDocTemplate(SimpleDocTemplate):
    """SimpleDocTemplate that registers a PDF outline (bookmark) entry for any
    flowable tagged with `_outline_label`, so the reader's navigation pane is
    populated. Optional `_outline_level` nests entries and `_outline_key`
    names the bookmark (a stable key other flowables can link to). A
    flowable tagged `_finding_ref` also reports the page it landed on
    (the findings summary table prints it)."""

    def afterFlowable(self, flowable):
        label = getattr(flowable, '_outline_label', None)
        if not label:
            return
        level = getattr(flowable, '_outline_level', 0)
        key = getattr(flowable, '_outline_key', None) or f'sec-{id(flowable)}'
        try:
            # Land on the heading itself, not the top of its page.
            top = getattr(self.frame, '_y', None)
            if top is not None:
                self.canv.bookmarkPage(key, fit='XYZ', left=0, top=top + getattr(flowable, 'height', 0) + 8)
            else:
                self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(label, key, level=level, closed=False)
            # Feed the TableOfContents (resolved over multiBuild passes). Its
            # entries are paragraph markup, so the label is escaped.
            self.notify('TOCEntry', (level, fallback_markup(_escape_xml(label)), self.page, key))
            ref = getattr(flowable, '_finding_ref', None)
            if ref:
                self.notify('FindingPage', (ref, self.page, key))
        except Exception:
            logger.warning("PDF report: outline entry %r not added", label, exc_info=True)

    def multiBuild(self, story, **kw):
        # Keep labels and headings with the first lines of what follows them.
        return super().multiBuild(guard_keep_with_next(story), **kw)


def _make_numbered_canvas(font_name: str, color_hex: str, skip_first: bool):
    """Canvas subclass that stamps 'Page X of Y' once the total page count is
    known (second save pass). `skip_first` omits the number on the cover."""
    font_name = pdf_font(font_name)
    class NumberedCanvas(pdfcanvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_states = []

        def showPage(self):
            self._saved_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved_states)
            for idx, state in enumerate(self._saved_states):
                self.__dict__.update(state)
                if not (skip_first and idx == 0):
                    self._draw_page_number(idx + 1, total)
                pdfcanvas.Canvas.showPage(self)
            pdfcanvas.Canvas.save(self)

        def _draw_page_number(self, page_num, total):
            W = self._pagesize[0]
            self.saveState()
            self.setFont(font_name, 8)
            self.setFillColor(colors.HexColor(color_hex))
            self.drawRightString(W - 54, 24, f'Page {page_num} of {total}')
            self.restoreState()

    return NumberedCanvas
