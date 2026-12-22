"""PDF report — test case and cleanup artifact sections."""
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Indenter, KeepTogether, Spacer, Table, TableStyle
from utils.reports.common import _escape_xml, _t
from utils.reports.content import TESTCASE_STATUS_LABELS, testcase_summary_line
from utils.reports.pdf.fonts import Paragraph
from utils.reports.pdf.text import _bold_font, keep_with_next


class SectionsMixin:
    """Test case and cleanup artifact sections."""

    # ── Table section renderers ───────────────────────────────────

    # Test-case status → (label, hex), from the client's side: an attack that
    # succeeded is the problem (red), one that was blocked is the defence
    # working (green). Darker shades read well on white paper.
    _TC_STATUS = {
        'pass': (TESTCASE_STATUS_LABELS['pass'], '#DC2626'),
        'fail': (TESTCASE_STATUS_LABELS['fail'], '#16A34A'),
        'exec': (TESTCASE_STATUS_LABELS['exec'], '#2563EB'),
        'none': (TESTCASE_STATUS_LABELS['none'], '#64748B'),
    }

    def _detail_block(self, elements, header, meta_rows, md_fields, mark, indent, key):
        """One test case / cleanup artifact: title bar + a small table of short
        values (kept together), then each markdown field as a label and
        top-level flowables, the way findings render theirs. Markdown can
        hold tables, code blocks and images; nested inside a table cell they
        can't split across a page (reportlab raised AttributeError: 'Table'
        object has no attribute 'height', or LayoutError), so they flow on
        the page instead. `md_fields` is [(label, markdown)]."""
        font_b = _bold_font(self._theme_font())
        muted = _t(self.theme, 'muted_text_color')
        head = [header]
        if meta_rows:
            meta_t = Table(meta_rows, colWidths=self._cols(1.3 * inch, 5.2 * inch))
            meta_t.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                ('LEFTPADDING', (0, 0), (0, -1), indent),
                ('LEFTPADDING', (1, 0), (1, -1), 8),
                ('ROWBACKGROUNDS', (0, 0), (-1, -1), [None, colors.HexColor('#F8FAFC')]),
                ('LINEBELOW', (0, 0), (-1, -2), 0.25, colors.HexColor('#E2E8F0')),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
            ]))
            head.append(meta_t)

        body = []
        for label, md in md_fields:
            if not md:
                continue
            cs = ParagraphStyle(name=f'DBM_{key}_{label}', parent=self.styles['BodyText2'],
                                fontSize=9, spaceAfter=2)
            fls = self._md_flowables(
                str(md), cs, mark, max_chars=50000,
                max_image_width=4.5 * inch, max_image_height=3.0 * inch)
            if not fls:
                continue
            # Each label stays with its field's first lines (never stranded).
            body.append(keep_with_next(Paragraph(label, ParagraphStyle(
                name=f'DBL_{key}_{label}', parent=self.styles['Label'],
                fontName=font_b, fontSize=8, leading=10,
                textColor=colors.HexColor(muted), spaceBefore=10, spaceAfter=3))))
            body.extend(fls)

        above, below = self._table_mark_flowables([mark])
        # The head stays together with the first field's label and first
        # block; the rest of the field bodies flow across pages.
        # Field bodies sit under the title's indent (a child test case's
        # fields line up with its title).
        if body:
            elements.append(KeepTogether(above + head + [Indenter(left=indent)] + body[:2]))
            elements.extend(body[2:])
            elements.append(Indenter(left=-indent))
        else:
            elements.append(KeepTogether(above + head))
        elements.extend(below)

    def _render_testcases_section(self, elements, section):
        """Hierarchical test plan: one detail block per test case (parent → child),
        with a pass/fail status chip and markdown-rendered steps / expected /
        actual / notes and the findings each test discovered — modeled on the
        cleanup-artifact detail renderer."""
        elements.append(self._section_header_table(section.title.upper(), section))
        elements.append(Spacer(1, 16))

        if not self.testcases:
            elements.append(Paragraph('No test cases recorded.', self.styles['BodyText2']))
            elements.append(Spacer(1, 12))
            return

        font   = self._theme_font()
        font_b = _bold_font(font)
        dark   = _t(self.theme, 'secondary_color')
        muted  = _t(self.theme, 'muted_text_color')

        # summary line
        elements.append(Paragraph(
            testcase_summary_line(self.doc.testcase_summary)
            + (f' · {self.doc.detection_summary}' if self.doc.shows_detection else ''),
            ParagraphStyle(name='TCSummary', parent=self.styles['BodyText2'], fontSize=9.5,
                           textColor=colors.HexColor(muted), spaceAfter=14)))

        for item in self.doc.testcases:
            t, depth, num = item.src, item.depth, item.number
            det_rows = []

            def _label(label):
                return Paragraph(label, ParagraphStyle(
                    name=f'TCL_{t.id}_{label}', parent=self.styles['Label'],
                    fontSize=8, fontName=font_b, textColor=colors.HexColor(muted)))

            def _add(label, val):
                if not val:
                    return
                det_rows.append([_label(label), Paragraph(_escape_xml(str(val)[:800]), ParagraphStyle(
                    name=f'TCV_{t.id}_{label}', parent=self.styles['BodyText2'], fontSize=9))])

            if item.category:
                _add('CATEGORY', item.category)
            if self.doc.shows_detection:
                _add('DETECTION', item.detection)
            if item.assets:
                _add('ASSETS', ', '.join(item.assets))
            if item.findings:
                fnames = ', '.join(
                    f'{_escape_xml(f.title)} ({f.severity.title()})' for f in item.findings)
                det_rows.append([_label('DISCOVERED FINDINGS'), Paragraph(fnames, ParagraphStyle(
                    name=f'TCF_{t.id}', parent=self.styles['BodyText2'], fontSize=9))])

            sc_label, sc_hex = self._TC_STATUS[item.status]
            indent = 14 + depth * 16
            title_p = Paragraph(f'{num}&nbsp;&nbsp;{self._mark_prefix(item.mark)}{_escape_xml(item.title)}',
                ParagraphStyle(name=f'TCTitle_{t.id}', parent=self.styles['FindingTitle'], fontSize=10))
            status_p = Paragraph(f'<b>{sc_label}</b>', ParagraphStyle(
                name=f'TCStatus_{t.id}', parent=self.styles['Normal'], fontSize=9, fontName=font_b,
                textColor=colors.HexColor(sc_hex), alignment=2))
            header = Table([[title_p, status_p]], colWidths=self._cols(5.0 * inch, 1.5 * inch))
            header.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(dark)),
                ('LEFTPADDING', (0, 0), (0, 0), indent),
                ('RIGHTPADDING', (1, 0), (1, 0), 12),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LINEBEFORE', (0, 0), (0, 0), 4, colors.HexColor(sc_hex)),
            ]))

            self._detail_block(
                elements, header, det_rows,
                [(fld.label.upper(), fld.markdown) for fld in item.fields],
                item.mark, indent, f'tc{t.id}')
            # Its evidence (a test cases block prints it), as under a finding.
            if item.evidence:
                self._render_evidence(elements, item)
            elements.append(Spacer(1, 10))
        elements.append(Spacer(1, 10))

    def _render_cleanup_artifacts_section(self, elements, section):
        elements.append(self._section_header_table(section.title.upper(), section))
        elements.append(Spacer(1, 16))

        if not self.cleanup_artifacts:
            elements.append(Paragraph('No cleanup artifacts recorded.', self.styles['BodyText2']))
            elements.append(Spacer(1, 12))
            return

        font   = self._theme_font()
        font_b = _bold_font(font)
        dark   = _t(self.theme, 'secondary_color')
        head_bg, head_fg = self._table_header_colors()

        header_style = ParagraphStyle(
            name='CAHeader', parent=self.styles['Normal'],
            fontSize=9, fontName=font_b, textColor=head_fg,
        )
        cell_style = ParagraphStyle(
            name='CACell', parent=self.styles['Normal'],
            fontSize=9, fontName=font, textColor=colors.HexColor(_t(self.theme, 'body_text_color')),
        )

        per_row = bool(self.marking and self.marking.per_row)
        zebra, alt_bg, grid = self._table_style_tokens()

        header_cells = [
            Paragraph('ARTIFACT', header_style),
            Paragraph('TYPE', header_style),
            Paragraph('STATUS', header_style),
            Paragraph('LOCATION', header_style),
        ]
        if per_row:
            header_cells = [self._row_mark_cell(header=True)] + header_cells
        rows = [header_cells]

        for ca in self.doc.cleanup:
            # Without a MARK column the row's mark prefixes its title cell,
            # as in the findings summary (marking doc, table rows).
            prefix = '' if per_row else self._mark_prefix(ca.mark)
            cells = [
                Paragraph(prefix + _escape_xml(ca.title[:60]), cell_style),
                Paragraph(_escape_xml(ca.artifact_type), cell_style),
                Paragraph(_escape_xml(ca.status), cell_style),
                Paragraph(_escape_xml((ca.location or 'N/A')[:50]), cell_style),
            ]
            if per_row:
                cells = [self._row_mark_cell(ca.mark)] + cells
            rows.append(cells)

        if per_row:
            col_widths = self._cols(0.55 * inch, 1.95 * inch, 1.2 * inch, 1.15 * inch, 1.65 * inch)
        else:
            col_widths = self._cols(2.3 * inch, 1.3 * inch, 1.2 * inch, 1.7 * inch)

        t = Table(rows, colWidths=col_widths, repeatRows=1)
        style = [
            ('BACKGROUND', (0, 0), (-1, 0), head_bg),
            ('TEXTCOLOR', (0, 0), (-1, 0), head_fg),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 7),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('LINEBELOW', (0, 0), (-1, -1), 0.25, grid),
        ]
        if zebra:
            style.append(('ROWBACKGROUNDS', (0, 1), (-1, -1), [None, alt_bg]))
        t.setStyle(TableStyle(style))

        above, below = self._table_mark_flowables([ca.mark for ca in self.doc.cleanup])
        for fl in above:
            elements.append(fl)
        elements.append(t)
        for fl in below:
            elements.append(fl)

        # Detailed entries
        elements.append(Spacer(1, 24))
        for idx, ca in enumerate(self.doc.cleanup, 1):
            det_rows = []

            def _label(label):
                return Paragraph(label, ParagraphStyle(
                    name=f'CAL_{idx}_{label}', parent=self.styles['Label'],
                    fontSize=8, fontName=font_b,
                    textColor=colors.HexColor(_t(self.theme, 'muted_text_color')),
                ))

            def _add(label, val):
                """Plain row — short scalar values."""
                if not val:
                    return
                det_rows.append([
                    _label(label),
                    Paragraph(_escape_xml(str(val)[:600]), ParagraphStyle(
                        name=f'CAV_{idx}_{label}', parent=self.styles['BodyText2'],
                        fontSize=9,
                    )),
                ])

            _add('TYPE', ca.artifact_type)
            _add('STATUS', ca.status)
            if ca.location:
                _add('LOCATION', ca.location)
            if ca.assets:
                _add('ASSETS', ', '.join(ca.assets))

            md_fields = [(fld.label.upper(), fld.markdown) for fld in ca.fields]
            if det_rows or any(md for _, md in md_fields):
                header = Table(
                    [[Paragraph(f'{idx}. {self._mark_prefix(ca.mark)}{_escape_xml(ca.title)}', ParagraphStyle(
                        name=f'CATitle_{idx}', parent=self.styles['FindingTitle'],
                        fontSize=10,
                    ))]],
                    colWidths=[self._content_width()],
                )
                header.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(dark)),
                    ('LEFTPADDING', (0, 0), (-1, -1), 14),
                    ('TOPPADDING', (0, 0), (-1, -1), 8),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                    ('LINEBEFORE', (0, 0), (0, 0), 4, colors.HexColor(_t(self.theme, 'primary_color'))),
                ]))
                self._detail_block(elements, header, det_rows, md_fields, ca.mark, 14, f'ca{idx}')
                elements.append(Spacer(1, 12))
