"""PDF report rendering fixes from the report-generation review (phase 1).

Each test pins one defect the review found in the ReportLab output:

- R2   a finding's status is printed (meta row and summary table)
- R4   ordered lists keep their numbers (and start number); nested lists indent
- R5   code blocks keep their leading spaces and still split across pages
- R6   non-Latin text is drawn with fonts that have the glyphs
- R11  no blank page between the risk overview and the attack graph
- R12  a field label is never left alone at the bottom of a page
- R16  the document has a title, author and creator
- R19  the contents list every finding, linked
- the findings summary table: one row per finding with its page

The PDFs are built uncompressed and read back with a small extractor that
maps the embedded fonts' ToUnicode tables (TrueType subsets) and the CJK
CID fonts' UCS-2 encoding back to text, page by page.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from tests.report_factories import _engagement, _finding, _section, _tc
from utils.reports import PDFReportGenerator


@pytest.fixture(autouse=True)
def _uncompressed(monkeypatch):
    from reportlab import rl_config
    monkeypatch.setattr(rl_config, "pageCompression", 0)


# ── PDF text extraction ─────────────────────────────────────────────────

def _unescape(raw: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(raw):
        c = raw[i]
        if c == 0x5C and i + 1 < len(raw):                 # backslash
            n = raw[i + 1]
            if 0x30 <= n <= 0x37:
                j = i + 1
                while j < len(raw) and j < i + 4 and 0x30 <= raw[j] <= 0x37:
                    j += 1
                out.append(int(raw[i + 1:j], 8) & 0xFF)
                i = j
                continue
            out.append({ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def _objects(pdf: bytes) -> dict:
    return {int(n): body for n, body in re.findall(rb"(\d+) 0 obj(.*?)endobj", pdf, re.S)}


def _font_decoders(objs: dict) -> dict:
    """Resource name (F3+0) → bytes → str."""
    dec = {}
    for body in objs.values():
        if b"/Type /Font" not in body:
            continue
        m = re.search(rb"/Name /(\S+)", body)
        if not m:
            continue
        name = m.group(1).decode()
        tu = re.search(rb"/ToUnicode (\d+) 0 R", body)
        if tu:
            cmap = {int(a, 16): chr(int(b, 16)) for a, b in
                    re.findall(rb"<([0-9A-Fa-f]{2})> <([0-9A-Fa-f]{4})>", objs[int(tu.group(1))])}
            dec[name] = lambda b, cmap=cmap: "".join(cmap.get(x, "\ufffd") for x in b)
        elif b"UCS2" in body:
            dec[name] = lambda b: b.decode("utf-16-be", "replace")
        else:
            dec[name] = lambda b: b.decode("latin-1")
    return dec


def pdf_pages(pdf: bytes) -> list[str]:
    """Text of each page, in order (one string per Tj, joined by spaces)."""
    objs = _objects(pdf)
    dec = _font_decoders(objs)
    pages = []
    page_objs = [b for b in objs.values() if re.search(rb"/Type /Page\b(?!s)", b) or
                 (b"/Contents" in b and b"/MediaBox" in b)]
    for body in page_objs:
        c = re.search(rb"/Contents (\d+) 0 R", body)
        if not c:
            continue
        stream = re.search(rb"stream\r?\n(.*?)endstream", objs[int(c.group(1))], re.S).group(1)
        font, parts = None, []
        for m in re.finditer(rb"/(F[\d+]+) [\d.]+ Tf|\(((?:\\.|[^\\)])*)\) Tj", stream, re.S):
            if m.group(1):
                font = m.group(1).decode()
            elif font:
                parts.append(dec.get(font, lambda b: b.decode("latin-1"))(_unescape(m.group(2))))
        pages.append(" ".join(parts))
    return pages


def _render(findings=(), sections=None, testcases=(), theme=None, eng=None) -> bytes:
    sections = sections or [_section(SectionType.FINDINGS, "Findings")]
    out = PDFReportGenerator(eng or _engagement(), sections, list(findings), list(testcases), [],
                             theme=theme).generate()
    return out.getvalue() if hasattr(out, "getvalue") else out


def _text_section(title, content):
    return SimpleNamespace(section_type=SectionType.TEXT, title=title, content=content, page_break_before=False,
                           classification_level=None, classification_suffix=None)


# ── R4: lists ───────────────────────────────────────────────────────────

def test_ordered_list_prints_its_numbers_from_the_start_number():
    pdf = _render(sections=[_text_section("Steps", "3. first step\n4. second step\n9. third step")])
    body = " ".join(pdf_pages(pdf))
    assert re.search(r"3\.\s+first step", body)
    assert re.search(r"4\.\s+second step", body)
    # Later literal numbers are ignored, as in Markdown: the third item is 5.
    assert re.search(r"5\.\s+third step", body)
    assert "\u2022" not in body, "an ordered list printed bullets"


def test_nested_lists_indent_and_number_on_their_own():
    from reportlab.lib.styles import ParagraphStyle
    from utils.reports.pdf.text import _md_to_flowables
    fls = _md_to_flowables("1. top\n   - child\n     1. grandchild\n     2. grandchild two\n2. next top",
                           ParagraphStyle("b", fontSize=9))
    items = [(f.bulletText, f.style.leftIndent, f.text) for f in fls]
    assert [b for b, _, _ in items] == ["1.", "\u25e6", "1.", "2.", "2."]
    top, child, grand = items[0][1], items[1][1], items[2][1]
    assert top < child < grand, items
    assert items[4][1] == top


def test_task_list_prints_check_boxes_and_strikethrough_is_struck():
    from reportlab.lib.styles import ParagraphStyle
    from utils.reports.pdf.text import _md_inline_to_rl, _md_to_flowables
    fls = _md_to_flowables("- [x] done\n- [ ] open", ParagraphStyle("b", fontSize=9))
    assert [f.bulletText for f in fls] == ["\u2611", "\u2610"]
    assert _md_inline_to_rl("~~old~~ new") == "<strike>old</strike> new"
    assert _md_inline_to_rl("<s>gone</s>") == "<strike>gone</strike>"


# ── R5: code blocks ─────────────────────────────────────────────────────

_CODE = "```python\ndef f(x):\n    if x:\n        return 1\n    return 0\n```"


def test_code_block_keeps_leading_spaces():
    body = " ".join(pdf_pages(_render([_finding("Code", technical_details=_CODE)])))
    assert "        return 1" in body
    assert "    if x:" in body


def test_long_code_line_wraps_without_losing_indentation():
    from reportlab.lib.styles import ParagraphStyle
    from utils.reports.pdf.text import CodeBlock
    block = CodeBlock("    key: " + "v" * 300, ParagraphStyle("c", fontName="Courier", fontSize=8, leading=11))
    block.wrap(300, 1000)
    lines = block._inner.text.split("\n") if hasattr(block._inner, "text") else None
    assert block.height > 30, "the long line wrapped onto several lines"
    if lines:
        assert all(line.startswith("    ") for line in lines)


def test_code_block_taller_than_a_page_splits():
    code = "```\n" + "\n".join(f"  line {i:03d}" for i in range(200)) + "\n```"
    pages = pdf_pages(_render([_finding("Huge", technical_details=code)]))
    body = " ".join(pages)
    assert "  line 000" in body and "  line 199" in body
    first = next(i for i, p in enumerate(pages) if "line 000" in p)
    last = next(i for i, p in enumerate(pages) if "line 199" in p)
    assert last > first


# ── R6: non-Latin text ──────────────────────────────────────────────────

_INTL = "Łódź Київ 東京"


def test_non_latin_text_is_drawn_and_extractable():
    pdf = _render([_finding(f"Weak creds {_INTL}", description=f"Seen in {_INTL}.")],
                  eng=SimpleNamespace(name=f"Op {_INTL}", client_name="ACME", default_classification_level=None,
                                      default_classification_suffix=None, ceiling_classification_level=None))
    body = " ".join(pdf_pages(pdf))
    for word in ("Łódź", "Київ", "東京"):
        assert word in body, word
    assert b"LiberationSans" in pdf, "the bundled Unicode font is embedded"
    assert b"/BaseFont /HeiseiKakuGo-W5" in pdf, "CJK goes to a CID font"
    assert "\ufffd" not in body


def test_every_character_goes_to_a_font_that_has_its_glyph():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from utils.reports.pdf.fonts import SANS, text_runs
    sample = "Zażółć gęślą jaźń Привіт Ελλάδα ✓ ✗ ⋯ → ☐ 東京都でテスト 서울 北京"
    for font, chunk in text_runs(sample, SANS):
        f = pdfmetrics.getFont(font)
        if isinstance(f, UnicodeCIDFont):
            assert all(ord(c) > 0x2E80 or c.isspace() for c in chunk), (font, chunk)
            continue
        cmap = f.face.charToGlyph
        missing = [c for c in chunk if ord(c) not in cmap]
        assert not missing, (font, missing)


@pytest.mark.parametrize("theme_font,family", [("Helvetica", b"LiberationSans"),
                                               ("Times-Roman", b"LiberationSerif"),
                                               ("Courier", b"LiberationMono")])
def test_theme_font_maps_to_its_bundled_family(theme_font, family):
    pdf = _render([_finding("Łódź")], theme=SimpleNamespace(font_family=theme_font))
    assert family in pdf
    assert "Łódź" in " ".join(pdf_pages(pdf))


# ── R11: no blank page ──────────────────────────────────────────────────

def test_attack_graph_follows_the_overview_without_a_blank_page():
    asset = SimpleNamespace(id="a1", name="web01", asset_type="SERVER")
    f1 = _finding("SQLi", "CRITICAL", assets=[asset])
    t1 = _tc("Probe", is_executed=True, is_successful=True, findings=[f1], assets=[asset])
    f1.testcases = [t1]
    pages = pdf_pages(_render([f1], testcases=[t1], sections=[
        _section(SectionType.FINDINGS, "Findings"), _section(SectionType.TESTCASES, "Tests")]))
    overview = next(i for i, p in enumerate(pages) if "RISK OVERVIEW" in p and "CONTENTS" not in p)
    graph = next(i for i, p in enumerate(pages) if "ATTACK GRAPH" in p and i > overview)
    assert graph == overview + 1, "a page between the overview and the graph"


# ── R12: labels kept with their content ─────────────────────────────────

def test_a_label_is_never_alone_at_a_page_bottom():
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Spacer
    import io
    from utils.reports.pdf.fonts import Paragraph
    from utils.reports.pdf.page import _OutlineDocTemplate
    from utils.reports.pdf.text import keep_with_next
    st = getSampleStyleSheet()["Normal"]
    buf = io.BytesIO()
    doc = _OutlineDocTemplate(buf, rightMargin=54, leftMargin=54, topMargin=60, bottomMargin=52)
    # Fill the page so ~20pt remain: room for the label, not for its text.
    filler = doc.height - 12 - 20
    doc.multiBuild([Spacer(1, filler), keep_with_next(Paragraph("DESCRIPTION", st)),
                    Paragraph("first line of the field " * 20, st)])
    pages = pdf_pages(buf.getvalue())
    label_page = next(i for i, p in enumerate(pages) if "DESCRIPTION" in p)
    text_page = next(i for i, p in enumerate(pages) if "first line" in p)
    assert label_page == text_page


def test_finding_field_labels_are_kept_with_next():
    gen = PDFReportGenerator(_engagement(), [_section(SectionType.FINDINGS, "Findings")],
                             [_finding("A", description="d", impact="i")], [], [])
    head, body = gen._finding_card(gen.doc.findings[0])
    labels = [f for f in body if getattr(f, "_rw_keep_next", False)]
    assert {lbl.text for lbl in labels} >= {"AFFECTED ASSETS", "DESCRIPTION", "IMPACT"}


# ── R16: metadata ───────────────────────────────────────────────────────

def test_pdf_has_title_author_and_creator():
    gen = PDFReportGenerator(_engagement(), [_section(SectionType.FINDINGS, "Findings")], [_finding("A")], [], [])
    gen.author = "Jane Operator"
    out = gen.generate()
    pdf = out.getvalue() if hasattr(out, "getvalue") else out
    # PDFDocEncoding writes the em dash as \204.
    assert b"/Title (Op \\204 Red Team Assessment Report)" in pdf
    assert b"/Subject (Red Team Assessment Report for ACME)" in pdf
    assert b"/Author (Jane Operator)" in pdf
    assert re.search(rb"/Creator \(RedWire \d", pdf)
    assert b"(anonymous)" not in pdf


# ── R19 + summary table + R2 ────────────────────────────────────────────

def _three():
    return [_finding("Domain admin via ADCS", "CRITICAL", cvss_score=9.9, status="OPEN"),
            _finding("Weak VPN password", "HIGH", cvss_score=8.1, status="RISK_ACCEPTED"),
            _finding("TLS 1.0 enabled", "LOW", cvss_score=3.7, status="REMEDIATED")]


def _page_objects(pdf: bytes) -> list[int]:
    """Page object numbers in page order (ReportLab writes one /Kids array)."""
    kids = re.search(rb"/Kids \[([^\]]*)\]", pdf).group(1)
    return [int(n) for n in re.findall(rb"(\d+) 0 R", kids)]


def _link_targets(pdf: bytes, page_index: int) -> set[int]:
    """Page objects the link annotations on one page jump to."""
    objs = _objects(pdf)
    page = objs[_page_objects(pdf)[page_index]]
    annots = re.search(rb"/Annots \[([^\]]*)\]", page)
    targets = set()
    for n in re.findall(rb"(\d+) 0 R", annots.group(1) if annots else b""):
        m = re.search(rb"/Dest \[ (\d+) 0 R", objs[int(n)])
        if m:
            targets.add(int(m.group(1)))
    return targets


def test_contents_lists_every_finding_and_links_it():
    pdf = _render(_three())
    pages = pdf_pages(pdf)
    toc_i = next(i for i, p in enumerate(pages) if "TABLE OF CONTENTS" in p)
    toc = pages[toc_i].replace("  ", " ")
    page_objs = _page_objects(pdf)
    targets = _link_targets(pdf, toc_i)
    for ref, title in (("F01", "Domain admin via ADCS"), ("F02", "Weak VPN password"), ("F03", "TLS 1.0 enabled")):
        assert f"{ref} {title}" in toc, (ref, toc)
        detail = next(i for i, p in enumerate(pages) if re.search(rf"{ref}\s+{re.escape(title)}", p)
                      and "CRITICALITY" in p)
        assert page_objs[detail] in targets, f"the contents entry for {ref} links to its page"
    # And the PDF outline (bookmarks) lists them.
    assert pdf.count(b"/Title (F0") >= 3


def test_summary_table_has_a_row_per_finding_with_status_and_page():
    pages = pdf_pages(_render(_three()))
    summary_page = next(p for p in pages if "Findings Summary" in p)
    for ref, status in (("F01", "Open"), ("F02", "Risk Accepted"), ("F03", "Fix Pending Retest")):
        m = re.search(rf"{ref} .*? {status} (\d+)", summary_page)
        assert m, (ref, summary_page)
        page_no = int(m.group(1))
        # The printed page is the one the finding's detail card starts on.
        detail_pages = [i + 1 for i, p in enumerate(pages) if re.search(rf"{ref}\s+\S", p) and "CRITICALITY" in p]
        assert page_no in detail_pages, (ref, page_no, detail_pages)


def test_meta_row_shows_status():
    body = " ".join(pdf_pages(_render(_three())))
    assert re.search(r"CRITICALITY\s+STATUS", body)
    assert "Risk Accepted" in body and "Fix Pending Retest" in body


def test_text_only_layout_has_no_summary_table():
    body = " ".join(pdf_pages(_render(_three(), sections=[_text_section("Intro", "Hello")])))
    assert "Findings Summary" not in body and "Weak VPN password" not in body


# ── Portion marking on the new parts ────────────────────────────────────

def _marked(**profile):
    from tests.report_factories import _profile
    gen = PDFReportGenerator(
        _engagement(default="U"), [_section(SectionType.FINDINGS, "Findings")],
        [_finding("Secret thing", "CRITICAL", classification_level="S"), _finding("Plain thing", "LOW")],
        [], [], marking_profile=_profile(**profile))
    out = gen.generate()
    return out.getvalue() if hasattr(out, "getvalue") else out


def test_marked_report_marks_the_summary_rows_and_the_title():
    pdf = _marked(table_mark_anchors=["TOP_RIGHT"])
    summary = next(p for p in pdf_pages(pdf) if "Findings Summary" in p)
    assert re.search(r"F01 \(S\) Secret thing", summary)
    assert re.search(r"F02 \(U\) Plain thing", summary)
    # The table carries its highest mark like every other table.
    assert re.search(r"Findings Summary \(S\) REF", summary), summary
    assert b"/Title (SECRET \\204 Op" in pdf


def test_per_row_marked_summary_has_a_mark_column():
    pdf = _marked(table_per_row_marks=True)
    summary = next(p for p in pdf_pages(pdf) if "Findings Summary" in p)
    assert re.search(r"MARK REF TITLE", summary)
    assert re.search(r"\(S\) F01 Secret thing", summary)


# ── R17: an image inside a sentence ─────────────────────────────────────

def test_image_inside_a_sentence_becomes_its_own_block():
    import io
    from PIL import Image as PILImage
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Image
    from utils.reports.pdf.text import _md_to_flowables
    buf = io.BytesIO()
    PILImage.new("RGB", (20, 10), "red").save(buf, "PNG")
    fls = _md_to_flowables("Before ![shot](/api/markdown-images/abc) after.", ParagraphStyle("b", fontSize=9),
                           image_resolver=lambda src: buf.getvalue())
    kinds = [type(f).__name__ for f in fls]
    assert any(isinstance(f, Image) for f in fls), kinds
    texts = [f.text for f in fls if hasattr(f, "text")]
    assert texts[0] == "Before" and texts[-1] == "after."
    # Unresolvable: the text stays one paragraph with a placeholder.
    fls = _md_to_flowables("Before ![shot](/x) after.", ParagraphStyle("b", fontSize=9))
    assert len(fls) == 1 and "[Image: shot]" in fls[0].text
