"""PDF report — paragraph styles derived from the report theme."""
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from utils.reports.common import _t
from utils.reports.pdf.fonts import MONO, pdf_font, register_fonts
from utils.reports.pdf.page import _get_page_size
from utils.reports.pdf.text import _bold_font

# Left + right page margins (generator.py builds the doc with 54pt each)
# plus the frame's default 6pt padding on each side.
_H_MARGINS = 120


class StylesMixin:
    """Paragraph styles derived from the report theme."""

    def _theme_font(self) -> str:
        """The theme's body font, as the bundled Unicode face."""
        return pdf_font(_t(self.theme, 'font_family'))

    def _content_width(self) -> float:
        """Width of the page's text frame, in points."""
        return _get_page_size(_t(self.theme, 'page_size'))[0] - _H_MARGINS

    def _cols(self, *widths) -> list:
        """Column widths laid out for a 6.5in text block, scaled to the real
        frame width so tables and title bars line up with the text."""
        k = self._content_width() / (6.5 * inch)
        return [w * k for w in widths]

    # ── Styles ────────────────────────────────────────────────────

    def _setup_custom_styles(self):
        register_fonts()
        font       = self._theme_font()
        font_bold  = _bold_font(font)
        # The sample sheet's styles name the standard fonts (Latin-1 only);
        # move each to the theme's bundled family, keeping bold and mono.
        for st in self.styles.byName.values():
            fn = getattr(st, 'fontName', '') or ''
            if fn.startswith('Courier'):
                st.fontName = MONO
            else:
                st.fontName = font_bold if 'Bold' in fn else font
            if getattr(st, 'bulletFontName', None):
                st.bulletFontName = font
        heading_c  = _t(self.theme, 'header_text_color')
        body_c     = _t(self.theme, 'body_text_color')
        muted_c    = _t(self.theme, 'muted_text_color')
        body_size  = _t(self.theme, 'font_size_body')
        h_size     = _t(self.theme, 'font_size_heading')

        add = self.styles.add

        add(ParagraphStyle(
            name='ReportTitle',
            parent=self.styles['Heading1'],
            fontSize=32, spaceAfter=14, spaceBefore=0,
            fontName=font_bold,
            textColor=colors.white,
            alignment=1, leading=38,
        ))
        add(ParagraphStyle(
            name='CoverSubtitle',
            parent=self.styles['Normal'],
            fontSize=14, spaceAfter=6,
            fontName=font_bold,
            textColor=colors.HexColor('#94A3B8'),
            alignment=1,
        ))
        add(ParagraphStyle(
            name='CoverMeta',
            parent=self.styles['Normal'],
            fontSize=10, spaceAfter=4,
            fontName=font,
            textColor=colors.HexColor('#CBD5E1'),
            alignment=1,
        ))
        add(ParagraphStyle(
            name='CoverClassification',
            parent=self.styles['Normal'],
            fontSize=9, spaceAfter=0,
            fontName=font_bold,
            textColor=colors.HexColor('#DC2626'),
            alignment=1,
            letterSpacing=2,
        ))
        add(ParagraphStyle(
            name='SectionTitle',
            parent=self.styles['Heading1'],
            fontSize=h_size, spaceBefore=6, spaceAfter=12,
            fontName=font_bold,
            textColor=colors.white,
            leading=h_size + 6,
        ))
        add(ParagraphStyle(
            name='SubSectionTitle',
            parent=self.styles['Heading2'],
            fontSize=13, spaceBefore=18, spaceAfter=8,
            fontName=font_bold,
            textColor=colors.HexColor(heading_c),
            leading=18,
        ))
        add(ParagraphStyle(
            name='FindingTitle',
            parent=self.styles['Heading2'],
            fontSize=12, spaceBefore=0, spaceAfter=4,
            fontName=font_bold,
            textColor=colors.white,
            leading=16,
        ))
        add(ParagraphStyle(
            name='Label',
            parent=self.styles['Normal'],
            fontSize=body_size - 1,
            fontName=font_bold,
            textColor=colors.HexColor(muted_c),
            spaceAfter=2,
        ))
        add(ParagraphStyle(
            name='BodyText2',
            parent=self.styles['Normal'],
            fontSize=body_size,
            leading=body_size + 5,
            spaceAfter=6,
            fontName=font,
            textColor=colors.HexColor(body_c),
        ))
        add(ParagraphStyle(
            name='Caption',
            parent=self.styles['Normal'],
            fontSize=8, fontName=font,
            textColor=colors.HexColor(muted_c),
            alignment=1,
        ))
        add(ParagraphStyle(
            name='TOCEntry',
            parent=self.styles['Normal'],
            fontSize=body_size, fontName=font,
            textColor=colors.HexColor(body_c),
            spaceAfter=6,
            leftIndent=0,
        ))
        add(ParagraphStyle(
            name='Small',
            parent=self.styles['Normal'],
            fontSize=8, fontName=font,
            textColor=colors.HexColor(muted_c),
        ))
