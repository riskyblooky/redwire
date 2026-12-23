"""The blocks that printed in the PDF only, in the interactive HTML report
and the Word report (2.9): each block's own view model, turned into parts
by ``utils/reports/portable.py``, rendered by the viewer's ``partsHTML``
and by ``utils/reports/word/blocks_docx.py``.

Per block and format: the content is there, the disclosure rules hold
(only the findings and test cases the report holds), portion marks are
printed, and the options the PDF honours are honoured."""
from __future__ import annotations

import base64
import io
import json
import re
import zipfile

import pytest
from docx import Document

from tests import ua_fixtures as U

pytestmark = pytest.mark.filterwarnings("ignore")

NEW_KINDS = ("key_facts", "fix_priorities", "detection_results", "attack_coverage", "retest_results",
             "scope_assets", "severity_definitions", "team", "document_control")


# ── helpers ─────────────────────────────────────────────────────────────────

def _kw(layout, marked=True, **over):
    from tests.report_factories import GOLDEN_PROFILES
    findings, testcases, cleanup, chain, extras, storage, md_map = U._world()
    kw = dict(engagement=U._eng("C" if marked else None), sections=layout, findings=findings,
              testcases=testcases, cleanup_artifacts=cleanup, theme=U.theme(), storage=storage,
              markdown_image_map=md_map, chain_edges=chain,
              marking_profile=GOLDEN_PROFILES["ic"] if marked else None, block_inputs={"extras": extras})
    kw.update(over)
    return kw


def _html(layout, **kw) -> tuple[str, dict]:
    from utils.reports import HTMLReportGenerator
    html = HTMLReportGenerator(**_kw(layout, **kw)).generate()
    m = re.search(r"window\.__REPORT__ = (\{.*?\});\n", html)
    return html, json.loads(m.group(1))


def _block_pages(data) -> dict:
    """Title → page, for the pages a block prints as parts."""
    return {p["title"]: p for p in data["pages"] if p.get("parts")}


def _docx(layout, **kw) -> Document:
    from utils.reports.word.generator import DocxReportGenerator
    return Document(io.BytesIO(DocxReportGenerator(**_kw(layout, **kw)).generate()))


def _docx_text(d) -> str:
    """Every paragraph and table cell, in body order (tables nested in
    cells included once)."""
    out = []
    body = d.element.body
    for el in body.iter():
        if el.tag.endswith("}p"):
            out.append("".join(t.text or "" for t in el.iter() if t.tag.endswith("}t")))
    return "\n".join(out)


def _alts(d) -> list[str]:
    return [s._inline.docPr.get("descr") or "" for s in d.inline_shapes]


def _text(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


# ── the registry ────────────────────────────────────────────────────────────

def test_every_kind_prints_in_pdf_word_and_html():
    from utils.reports import blocks
    for kind in NEW_KINDS + ("risk_overview", "attack_narrative"):
        assert blocks.get(kind).formats == ("pdf", "docx", "html"), kind
    narrative = blocks.get("attack_narrative")
    for mode in ("graph", "timeline", "both"):
        assert narrative.formats_of({"mode": mode}) == ("pdf", "docx", "html")


# ── every block, both formats ───────────────────────────────────────────────

@pytest.fixture(scope="module")
def every_block():
    kw = U.all_blocks(True)
    layout = kw["sections"]
    _, data = _html(layout)
    d = _docx(layout)
    return data, d


# title in the layout → text each format must print for it
_EXPECT = {
    "Key facts": ["Findings", "Critical"],
    "Retest results": ["Compared with RW-UA-1 v0.9", "Fixed", "Still open", "SQL injection in search"],
    "Fixes that break the attack paths": ["SQL injection in search", "T3 → F01 → F02 → T1"],
    "Detection results": ["Kerberoast the service", "Detected (1)", "Not Detected (1)"],
    "ATT&CK coverage": ["T1558.003", "Initial Access", "Not detected"],
    "ATT&CK coverage table": ["T1190", "Exploit Public-Facing Application", "F01"],
    "Scope": ["web01", "10.0.0.5", "Domain Controller"],
    "Severity definitions": ["Critical", "9.0 – 10.0", "Informational"],
    "Team": ["Ada Operator", "Lead", "Bo Tester"],
    "Document control": ["RW-UA-1", "Version history", "Ada Operator"],
}


def test_html_prints_each_block_as_a_page(every_block):
    data, _ = every_block
    pages = _block_pages(data)
    for title, needles in _EXPECT.items():
        assert title in pages, title
        text = _text(pages[title]["parts"])
        for n in needles:
            assert n in text, (title, n)
        # In the contents, as its own page.
        assert any(t.get("title") == title for t in data["toc"]), title
    # The narrative's timeline is a page; its graph is the viewer's own.
    tl = pages["Attack narrative: timeline"]
    assert "Phish the helpdesk" in _text(tl["parts"]) and "Times are UTC" in _text(tl["parts"])
    assert not any(p["t"] == "figure" for p in tl["parts"])
    assert data["theme"]["graph"] is True


def test_word_prints_each_block(every_block):
    _, d = every_block
    text = _docx_text(d)
    for title, needles in _EXPECT.items():
        assert title in text, title
        for n in needles:
            assert n in text, (title, n)
    # The narrative prints its path figure and the timeline; the risk
    # overview its donut and exposure chart; fix priorities its path.
    assert "Timeline" in text and "Times are UTC" in text
    alts = _alts(d)
    assert any(a.startswith("Attack path:") for a in alts)
    assert any(a.startswith("Attack paths, findings to fix highlighted") for a in alts)
    assert any(re.match(r"\d+ findings:", a) for a in alts)
    assert any(a.startswith("Exposure by asset") for a in alts)
    # Figures are PNG pictures.
    with zipfile.ZipFile(io.BytesIO(_docx_bytes_of(d))) as z:
        media = [n for n in z.namelist() if n.startswith("word/media/")]
    assert media and all(n.endswith((".png", ".jpeg", ".jpg")) for n in media)


def _docx_bytes_of(d) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_marks_print_in_both_formats(every_block):
    data, d = every_block
    for title in _EXPECT:
        page = _block_pages(data)[title]
        assert page["mark"] == "(U)"                     # the heading's own mark
        assert '"mark": "(C)"' in _text(page["parts"]), title
    text = _docx_text(d)
    assert "(U) Key facts" in text and "(C) SQL injection in search" in text
    assert "(C) Kerberoast the service" in text


def test_unmarked_reports_print_no_marks():
    kw = U.all_blocks(False)
    _, data = _html(kw["sections"], marked=False)
    for page in _block_pages(data).values():
        assert '"mark"' not in _text(page["parts"]), page["title"]
    text = _docx_text(_docx(kw["sections"], marked=False))
    assert "(C)" not in text and "(U)" not in text


def test_html_block_pages_carry_their_highest_level(every_block):
    """The viewer's "at or below" filter drops a page by ``lv``: a block
    page is as high as the highest portion it prints or counts."""
    data, _ = every_block
    pages = _block_pages(data)
    c = pages["Key facts"]["lv"]
    assert c is not None and all(pages[t]["lv"] >= c for t in ("Retest results", "Detection results"))


# ── disclosure ──────────────────────────────────────────────────────────────

def test_only_what_the_report_holds():
    """Critical and high findings only, and no block that brings test cases
    in (test cases, the timeline, detection results, ATT&CK coverage): no
    other finding, and no test case, appears in any block or figure."""
    layout = [U.blk("findings_summary", "Summary", {"severities": ["CRITICAL", "HIGH"]}),
              U.blk("key_facts", "Key facts"), U.blk("retest_results", "Retest"),
              U.blk("fix_priorities", "Fixes"), U.blk("attack_narrative", "Path", {"mode": "graph"})]
    html, data = _html(layout)
    d = _docx(layout)
    text = _docx_text(d) + " ".join(_alts(d))
    payload = _text(data)
    for gone in ("Missing HSTS", "SMB signing not required", "Phish the helpdesk", "Kerberoast the service",
                 "Domain admin"):
        assert gone not in payload, gone
        assert gone not in text, gone
    # The figures' own text too (SVG inside the HTML payload).
    for p in data["pages"]:
        for part in p.get("parts") or []:
            if part["t"] == "figure":
                svg = base64.b64decode(part["src"].split(",", 1)[1]).decode()
                assert "Phish" not in svg and "HSTS" not in svg
    assert "SQL injection in search" in payload and "SQL injection in search" in text


# ── options ─────────────────────────────────────────────────────────────────

def test_hide_when_empty_and_the_empty_message():
    findings_kw = {"block_inputs": {"extras": {"attack_paths": {"edges": []}, "chain": []}}, "chain_edges": []}
    shown = [U.blk("findings_summary", "Summary"), U.blk("fix_priorities", "Fixes")]
    hidden = [U.blk("findings_summary", "Summary"), U.blk("fix_priorities", "Fixes", {"hide_when_empty": True})]
    _, data = _html(shown, **findings_kw)
    assert "No attack paths recorded." in _text(_block_pages(data)["Fixes"]["parts"])
    assert "No attack paths recorded." in _docx_text(_docx(shown, **findings_kw))
    _, data = _html(hidden, **findings_kw)
    assert "Fixes" not in _block_pages(data) and not any(t.get("title") == "Fixes" for t in data["toc"])
    text = _docx_text(_docx(hidden, **findings_kw))
    assert "Fixes" not in text and "No attack paths recorded." not in text


def test_show_title_off_prints_no_heading_in_word():
    layout = [U.blk("team", "Our people", {"show_title": False})]
    text = _docx_text(_docx(layout))
    assert "Our people" not in text and "Ada Operator" in text
    _, data = _html(layout)
    # The viewer names every page in its navigation: by the block's title.
    assert "Our people" in _block_pages(data)
    layout = [U.blk("team", "", {"show_title": False})]
    layout[0].title = ""
    _, data = _html(layout)
    assert "Team" in _block_pages(data)                     # no title: the kind's label


def test_options_shape_the_content():
    layout = [U.blk("detection_results", "Detection", {"outcomes": ["detected"]}),
              U.blk("attack_coverage", "Heat", {"style": "heatmap"}),
              U.blk("attack_coverage", "Table", {"style": "table", "show_refs": False}),
              U.blk("key_facts", "Facts", {"facts": [{"figure": "critical", "label": "Worst"}]}),
              U.blk("test_cases", "Tests")]
    _, data = _html(layout)
    pages = _block_pages(data)
    det = _text(pages["Detection"]["parts"])
    assert "Kerberoast the service" in det and "Domain admin" not in det
    assert [p["t"] for p in pages["Heat"]["parts"]].count("heatmap") == 1
    assert not any(p["t"] == "heatmap" for p in pages["Table"]["parts"])
    assert '"Records"' not in _text(pages["Table"]["parts"])
    facts = pages["Facts"]["parts"][0]["items"]
    assert [f["label"] for f in facts] == ["Worst"]
    text = _docx_text(_docx(layout))
    assert "Worst" in text and "Partially Detected (1)" not in text


def test_attack_narrative_modes():
    graph = [U.blk("findings_summary", "S"), U.blk("attack_narrative", "Story", {"mode": "graph"})]
    timeline = [U.blk("findings_summary", "S"), U.blk("attack_narrative", "Story", {"mode": "timeline"})]
    _, data = _html(graph)
    assert "Story" not in _block_pages(data) and data["theme"]["graph"] is True
    _, data = _html(timeline)
    assert "Story" in _block_pages(data) and data["theme"]["graph"] is False
    d = _docx(graph)
    assert any(a.startswith("Attack path:") for a in _alts(d)) and "Times are UTC" not in _docx_text(d)
    d = _docx(timeline)
    assert not _alts(d) and "Times are UTC" in _docx_text(d)


# ── safety ──────────────────────────────────────────────────────────────────

def test_html_parts_carry_text_not_markup():
    findings, testcases, cleanup, chain, extras, storage, md_map = U._world()
    evil = "<img src=x onerror=alert(1)>"
    extras["team"] = [{"name": evil, "role": "</script><script>alert(2)</script>", "email": ""}]
    layout = [U.blk("team", "Team"), U.blk("document_control", "Control")]
    html, data = _html(layout, block_inputs={"extras": extras})
    # The payload is JSON in a script element: no closing tag can reach it.
    assert evil not in html and "</script><script>" not in html
    assert evil in _text(data)               # kept as text: the viewer escapes it (esc())
    # Every figure is an SVG data: URI the viewer checks before using.
    _, data = _html(U.all_blocks(True)["sections"])
    srcs = [p["src"] for pg in data["pages"] for p in pg.get("parts") or [] if p["t"] == "figure"]
    assert srcs and all(re.fullmatch(r"data:image/svg\+xml;base64,[A-Za-z0-9+/=]+", s) for s in srcs)


def test_viewer_escapes_parts():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "report_templates" / "interactive" / "report.js").read_text()
    body = js[js.index("function partsHTML"):js.index("function partsHTML") + 4000]
    assert "data:image\\/svg\\+xml;base64," in body          # src allow-list
    assert "${p.text}" not in body and "${c.text}" not in js and "${t.label}" not in body


# ── Word templates ──────────────────────────────────────────────────────────

def test_custom_templates_without_bodies_are_told():
    from utils.reports.word.generator import starter_template_bytes
    from utils.reports.word.validate import template_prints_block_bodies
    assert template_prints_block_bodies(starter_template_bytes())
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("{% for s in sections %}{{ s.title }}{% endfor %}")
    doc.save(buf)
    assert not template_prints_block_bodies(buf.getvalue())


def test_word_sections_list_blocks_for_templates():
    from utils.reports.content import build_report_document
    from utils.reports.word.context import serialize_report
    kw = _kw([U.blk("text", "Intro", content="Hi"), U.blk("team", "Team"), U.blk("cover", "Cover")])
    doc = build_report_document(kw["engagement"], kw["sections"], kw["findings"], kw["testcases"], [],
                                extras=kw["block_inputs"]["extras"])
    ctx = serialize_report(doc)
    kinds = [(s["kind"], s["block"]) for s in ctx["sections"]]
    assert kinds == [("TEXT", ""), ("BLOCK", "team")]       # the cover is the template's own
