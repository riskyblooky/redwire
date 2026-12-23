"""Finding history in reports (docs/finding-history.md), in the PDF, Word
and HTML reports:

- the "Previously reported as F04 in ..." line under a linked finding;
- the Previous findings block: figures always, rows only in a layout with a
  findings block and only for findings the report holds; rows about older
  findings carry the older finding's mark;
- ``history.*`` variables and the repeat findings figure;
- everything printed from the snapshots the report's own engagement holds.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime

import pytest
from docx import Document

from tests import ua_fixtures as U
from tests.report_factories import GOLDEN_PROFILES, pdf_pages_text

pytestmark = pytest.mark.filterwarnings("ignore")

LINE = "Previously reported as F04 in Q2 External Test (June 2026): still open."
OLD_SECRET = "Zebra old secret title"
OLD_HIDDEN = "Yak old title of an excluded finding"
OLD_FIXED = "Walrus old fixed title"
OLD_UNTESTED = "Vole old untested title"


def _snap(prev, ref, title, level=None, name="Q2 External Test", date=datetime(2026, 6, 2), sev="HIGH"):
    return {"previous": prev, "engagement_id": "e-q2" if name == "Q2 External Test" else f"e-{name}",
            "engagement_name": name, "engagement_date": date, "ref": ref, "title": title, "severity": sev,
            "classification_level": level, "classification_suffix": None}


def _kw(layout, marked=True):
    findings, testcases, cleanup, chain, extras, storage, md_map = U._world()
    alpha, _bravo, charlie, *_ = findings  # CRITICAL F01, HIGH F02, MEDIUM
    extras = dict(extras)
    extras["history"] = {
        "links": {
            alpha.id: [{**_snap("old-1", "F04", OLD_SECRET, "S"), "relation": "STILL_OPEN", "finding_id": alpha.id}],
            charlie.id: [{**_snap("old-2", "F07", OLD_HIDDEN, "S"), "relation": "REFOUND", "finding_id": charlie.id}],
        },
        "verifications": [
            {**_snap("old-3", "F09", OLD_FIXED, "TS"), "outcome": "FIXED"},
            {**_snap("old-4", "", OLD_UNTESTED, None, name="Q1 Web", date=datetime(2026, 2, 1)),
             "outcome": "NOT_TESTED"},
        ],
    }
    return dict(engagement=U._eng("C" if marked else None), sections=layout, findings=findings,
                testcases=testcases, cleanup_artifacts=cleanup, theme=U.theme(), storage=storage,
                markdown_image_map=md_map, chain_edges=chain,
                marking_profile=GOLDEN_PROFILES["ic"] if marked else None, block_inputs={"extras": extras})


def _outputs(layout, marked=True) -> dict:
    from utils.reports import HTMLReportGenerator
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.word.generator import DocxReportGenerator
    pdf = "\n".join(pdf_pages_text(PagedReportGenerator(**_kw(layout, marked)).generate()))
    html = HTMLReportGenerator(**_kw(layout, marked)).generate()
    data = json.loads(re.search(r"window\.__REPORT__ = (\{.*?\});\n", html).group(1))
    raw = DocxReportGenerator(**_kw(layout, marked)).generate()
    d = Document(io.BytesIO(raw))
    body = d.element.body
    word = "\n".join("".join(t.text or "" for t in el.iter() if t.tag.endswith("}t"))
                     for el in body.iter() if el.tag.endswith("}p"))
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        word_xml = z.read("word/document.xml").decode("utf-8")
    return {"pdf": pdf, "html": json.dumps(data, ensure_ascii=False), "word": word, "_data": data,
            "_word_xml": word_xml}


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def test_line_under_a_linked_finding_in_every_format():
    layout = [U.blk("finding_details", "Findings", {"severities": ["CRITICAL", "HIGH"]})]
    out = _outputs(layout)
    for fmt in ("pdf", "html", "word"):
        assert _squash(LINE) in _squash(out[fmt]), fmt
        # The older finding's title never prints in the line.
        assert OLD_SECRET not in out[fmt], fmt
        # Charlie (MEDIUM) is not in the report: neither is its line.
        assert "F07" not in out[fmt], fmt
    [alpha] = [f for f in out["_data"]["findings"] if f["id"] == "F01"]
    assert alpha["prev"] == [LINE]
    # The line carries the newer finding's mark (alpha is unmarked: the
    # engagement default, C), never the older finding's (S).
    assert "(C) " + LINE in out["word"]
    # Switched off on the block: gone everywhere.
    out = _outputs([U.blk("finding_details", "Findings", {"severities": ["CRITICAL"], "show_history": False})])
    for fmt in ("pdf", "html", "word"):
        assert "Previously reported" not in out[fmt], fmt


def test_previous_findings_block_rows_and_disclosure():
    layout = [U.blk("finding_details", "Findings", {"severities": ["CRITICAL", "HIGH"]}),
              U.blk("previous_findings", "Previous findings", {"engagement": "all"})]
    out = _outputs(layout)
    for fmt in ("pdf", "html", "word"):
        text = out[fmt]
        for needle in (OLD_SECRET, OLD_FIXED, OLD_UNTESTED, "Still open", "Fixed", "Not retested",
                       "Q2 External Test", "Q1 Web"):
            assert needle in text, (fmt, needle)
        # The link from a finding the report leaves out (charlie): no row,
        # not counted.
        assert OLD_HIDDEN not in text and "Re-found" not in text, fmt
    # Rows carry the older finding's mark (S, TS), and the banner covers them.
    assert "(S) " + OLD_SECRET in out["pdf"] and "(TS) " + OLD_FIXED in out["pdf"]
    assert "TOP SECRET" in out["pdf"]
    page = next(p for p in out["_data"]["pages"] if p.get("title") == "Previous findings")
    rows = next(p for p in page["parts"] if p["t"] == "table")["rows"]
    marks = {r["cells"][1]["text"]: r["cells"][1].get("mark") for r in rows}
    assert marks[OLD_SECRET] == "(S)" and marks[OLD_FIXED] == "(TS)"
    # The viewer's "at or below" filter drops the block above its ceiling.
    assert page["lv"] == "TS"
    # "Now": the newer finding's ref, linked.
    now = {r["cells"][1]["text"]: r["cells"][4] for r in rows}
    assert now[OLD_SECRET]["code"] == "F01" and now[OLD_SECRET]["ref"] == "F01"


def test_latest_engagement_only_by_default():
    layout = [U.blk("finding_details", "Findings"), U.blk("previous_findings", "Previous findings")]
    out = _outputs(layout, marked=False)
    for fmt in ("pdf", "html", "word"):
        assert OLD_SECRET in out[fmt] and OLD_FIXED in out[fmt], fmt
        assert OLD_UNTESTED not in out[fmt], fmt  # Q1 Web is older than Q2


def test_count_only_layout_prints_figures_never_rows():
    layout = [U.blk("text", "Letter", content="{{ history.repeat }} repeat findings from "
                                                "{{ history.previous_engagement }}; {{ history.fixed }} fixed."),
              U.blk("key_facts", "Facts", {"facts": [{"figure": "repeat"}, {"figure": "findings"}]}),
              U.blk("previous_findings", "Previous findings")]
    out = _outputs(layout)
    for fmt in ("pdf", "html", "word"):
        text = out[fmt]
        for leak in (OLD_SECRET, OLD_HIDDEN, OLD_FIXED, "F04", "F07", "F09", "SQL injection in search"):
            assert leak not in text, (fmt, leak)
        # Count-only: every finding picked counts, charlie included.
        assert "2 repeat findings from Q2 External Test; 1 fixed." in text, fmt
        assert "Repeat findings" in text or "REPEAT FINDINGS" in text, fmt


def test_variables_and_repeat_tile():
    from utils.reports.content import build_report_document
    kw = _kw([U.blk("finding_details", "Findings", {"severities": ["CRITICAL", "HIGH"]}),
              U.blk("text", "T", content="{{ history.still_open }}/{{ history.reviewed }} at "
                                         "{{ history.previous_engagement }} ({{ history.previous_date }})"),
              U.blk("risk_overview", "Overview", {"show_repeat": True})], marked=False)
    doc = build_report_document(kw["engagement"], kw["sections"], kw["findings"], kw["testcases"],
                                kw["cleanup_artifacts"], **kw["block_inputs"])
    text = next(b for b in doc.blocks if b.kind == "text").content
    assert text == "1/2 at Q2 External Test (June 2, 2026)"
    from utils.reports.word.context import serialize_report
    ctx = serialize_report(doc)
    assert ctx["history"]["repeat"] == 1 and ctx["history"]["fixed"] == 1
    out = _outputs(kw["sections"], marked=False)
    assert "REPEATFINDINGS" in _squash(out["pdf"]).upper()
    assert out["_data"].get("repeat") == 1
    # Repeat counts the report's findings linked to any earlier engagement;
    # the other counts stay on the latest one (Q2).
    findings = kw["findings"]
    kw["block_inputs"]["extras"]["history"]["links"][findings[1].id] = [
        {**_snap("old-5", "F02", "Older", None, name="Q1 Web", date=datetime(2026, 2, 1)),
         "relation": "PARTIALLY_FIXED", "finding_id": findings[1].id}]
    doc = build_report_document(kw["engagement"], kw["sections"], kw["findings"], kw["testcases"],
                                kw["cleanup_artifacts"], **kw["block_inputs"])
    ctx = serialize_report(doc)
    assert (ctx["history"]["repeat"], ctx["history"]["still_open"], ctx["history"]["partially_fixed"]) == (2, 1, 0)
    # No history at all: counts read 0, the engagement name has no value.
    kw2 = _kw([U.blk("text", "T", content="[{{ history.previous_engagement }}]{{ history.repeat }}")], marked=False)
    kw2["block_inputs"]["extras"].pop("history")
    doc = build_report_document(kw2["engagement"], kw2["sections"], kw2["findings"], [], [], **kw2["block_inputs"])
    assert next(b for b in doc.blocks if b.kind == "text").content == "[]0"


def test_regenerating_gives_the_same_text():
    layout = [U.blk("finding_details", "Findings"), U.blk("previous_findings", "Previous findings",
                                                         {"engagement": "all"})]
    a, b = _outputs(layout), _outputs(layout)
    assert a["_data"]["pages"] == b["_data"]["pages"]
    assert a["word"] == b["word"]
