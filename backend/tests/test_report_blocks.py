"""Report blocks (docs/report-engine-weasyprint.md section 9, milestone M7):
the registry and its option schemas, the write path's validation and the
old-client derivation, and above all the disclosure rule, in every format.

The disclosure rule: a finding is in the report only if some finding block
(``findings_summary`` / ``finding_details``) admits it with its filters; a
test case only with a ``test_cases`` block, a cleanup artifact only with a
``cleanup`` block. Everything else (counts, overview, graph, a test case's
linked findings, the spreadsheet) follows from that.
"""

from __future__ import annotations

import io
import os
import uuid
import zipfile
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from tests.report_factories import _engagement, _finding, _payload, _section, _tc, pdf_pages_text
from utils.reports import blocks
from utils.reports.blocks import legacy
from utils.reports.blocks import sections as block_sections
from utils.reports.content import build_report_document


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _blk(kind, title="", options=None, content="", **kw):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title, content=content, options=options, content_ref_id=None,
                           classification_level=None, classification_suffix=None, page_break_before=False, **kw)


# ── the registry ────────────────────────────────────────────────────────────

def test_every_kind_is_registered_with_the_block_contract():
    from utils.reports.blocks.base import DOCUMENT_FORMATS
    templates = os.path.join(os.path.dirname(blocks.__file__), "..", "paged", "templates", "blocks")
    assert [b.kind for b in blocks.all_blocks()] == list(blocks.KINDS)
    for b in blocks.all_blocks():
        assert b.label and b.description, b.kind
        assert set(b.formats) <= set(DOCUMENT_FORMATS) and "pdf" in b.formats, b.kind
        assert set(b.needs) <= {"findings", "testcases", "cleanup", "chain", "assets", "team", "reports"}, b.kind
        assert os.path.exists(os.path.join(templates, f"{b.module.template}.html.j2")), b.kind
        assert b.Options.model_config.get("extra") == "forbid", b.kind
        schema = b.schema()
        assert schema["additionalProperties"] is False, b.kind
        # Defaults validate, and every common option is there.
        b.Options.model_validate(b.defaults())
        assert {"show_title", "numbered", "landscape", "hide_when_empty"} <= set(schema["properties"]), b.kind


def test_finding_details_schema_is_the_designs():
    p = blocks.get("finding_details").schema()["properties"]
    sev = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
    d = blocks.get("finding_details").defaults()
    assert d["severities"] == sev and d["status_groups"] == ["open", "progress", "remediated", "accepted"]
    assert d["fields"] == ["description", "impact", "mitigations", "fix_verification", "steps_to_reproduce",
                           "technical_details", "references"]
    assert (d["layout"], d["compact_from"], d["evidence"]) == ("page_each", "LOW", "inline")
    assert (d["show_assets"], d["show_vector"], d["attack_path"], d["field_labels"]) == (True, True, False, {})
    for key in ("severities", "status_groups", "fields", "field_labels", "layout", "compact_from", "evidence",
                "show_assets", "show_vector", "attack_path"):
        assert key in p, key


def test_findings_summary_schema_is_the_designs():
    d = blocks.get("findings_summary").defaults()
    assert d["columns"] == ["ref", "title", "severity", "score", "status", "page"]
    assert d["group_by"] is None
    blocks.validate_options("findings_summary", {"group_by": "asset", "columns": ["ref", "category"]})
    with pytest.raises(blocks.BlockOptionsError):
        blocks.validate_options("findings_summary", {"group_by": "owner"})


def test_catalogue_lists_schema_and_defaults():
    cat = {c["kind"]: c for c in blocks.catalogue()}
    assert set(cat) == set(blocks.KINDS)
    assert cat["key_facts"]["formats"] == ["pdf"]
    assert cat["text"]["needs"] == []
    assert cat["finding_details"]["default_options"]["layout"] == "page_each"


@pytest.mark.parametrize("kind,options,needle", [
    ("finding_details", {"severites": ["HIGH"]}, "unknown option 'severites'"),
    ("finding_details", {"layout": "grid"}, "'layout'"),
    ("finding_details", {"fields": ["description", "cf:Bad Key"]}, "'fields.1'"),
    ("finding_details", {"field_labels": {"impact": "x" * 81}}, "'field_labels.impact'"),
    ("findings_summary", {"columns": ["ref", "owner"]}, "'columns.1'"),
    ("key_facts", {"facts": [{"figure": "custom", "label": "Days"}]}, "facts"),
    ("key_facts", {"facts": [{"figure": "findings"}] * 5}, "facts"),
    ("text", {"show_title": False, "colour": "red"}, "unknown option 'colour'"),
    ("cover", "not an object", "must be an object"),
])
def test_bad_options_are_refused_with_a_clear_message(kind, options, needle):
    with pytest.raises(blocks.BlockOptionsError) as exc:
        blocks.validate_options(kind, options)
    assert needle in str(exc.value)
    assert blocks.get(kind).label in str(exc.value)


def test_unknown_block_type_names_the_known_ones():
    with pytest.raises(blocks.BlockOptionsError) as exc:
        blocks.validate_options("appendix", {})
    assert "Unknown block type 'appendix'" in str(exc.value) and "finding_details" in str(exc.value)


def test_validate_stores_only_what_was_sent():
    assert blocks.validate_options("finding_details", {"layout": "flow"}) == {"layout": "flow"}
    assert blocks.validate_options("finding_details", None) == {}
    assert blocks.validate_options("finding_details", {"fields": ["description", "cf:ticket_no"]})


def test_resolve_is_lenient_for_stored_rows():
    """A stored option a later version no longer knows must not break a
    render: it is dropped, the rest kept."""
    b = blocks.get("finding_details")
    r = b.resolve({"layout": "flow", "gone": 1})
    assert r["layout"] == "flow" and "gone" not in r and r["severities"]


# ── the write path ──────────────────────────────────────────────────────────

def test_old_style_list_expands_like_the_migration():
    out = block_sections.normalise([{"section_type": "text", "title": "Intro", "content": "x", "sort_order": 0},
                                    {"section_type": "findings", "title": "Findings", "sort_order": 1},
                                    {"section_type": "cleanup_artifacts", "title": "Cleanup", "sort_order": 2}])
    assert [d["block_type"] for d in out] == ["cover", "contents", "risk_overview", "attack_narrative", "text",
                                              "findings_summary", "finding_details", "cleanup"]
    assert [d["section_type"] for d in out] == [None, None, None, None, "text", "findings", "findings",
                                                "cleanup_artifacts"]
    assert out[6]["options"] == legacy.LEGACY_DETAILS_OPTIONS
    assert [d["sort_order"] for d in out] == list(range(8))


def test_old_client_saving_a_block_layout_keeps_its_blocks():
    """An old client loads a block layout, edits a title and saves without
    block_type or options: every block keeps its type and options."""
    rows = [SimpleNamespace(id=f"s{i}", block_type=bt, options=opts, content_ref_id=None)
            for i, (bt, opts) in enumerate([("cover", None), ("findings_summary", {"group_by": "severity"}),
                                            ("finding_details", {"layout": "flow"}), ("key_facts", None)])]
    sent = [{"id": "s0", "section_type": None, "title": "Cover", "sort_order": 0},
            {"id": "s1", "section_type": "findings", "title": "Summary", "sort_order": 1},
            {"id": "s2", "section_type": "findings", "title": "Details (edited)", "sort_order": 2},
            {"id": "s3", "section_type": None, "title": "Facts", "sort_order": 3},
            {"section_type": "testcases", "title": "Tests", "sort_order": 4}]
    out = block_sections.normalise(sent, rows)
    assert [(d["id"], d["block_type"], d["options"]) for d in out] == [
        ("s0", "cover", None), ("s1", "findings_summary", {"group_by": "severity"}),
        ("s2", "finding_details", {"layout": "flow"}), ("s3", "key_facts", None), (None, "test_cases", None)]


def test_old_client_new_findings_section_in_a_block_layout_becomes_a_pair():
    rows = [SimpleNamespace(id="s0", block_type="text", options=None, content_ref_id=None)]
    out = block_sections.normalise([{"id": "s0", "section_type": "text", "title": "A", "sort_order": 0},
                                    {"section_type": "findings", "title": "F", "sort_order": 1}], rows)
    assert [d["block_type"] for d in out] == ["text", "findings_summary", "finding_details"]
    # A migrated pair sent back without ids is read as one summary and its details, not doubled.
    out = legacy.derive_payload([{"section_type": "findings", "title": "F"}, {"section_type": "findings", "title": "F"}],
                                {"x": {}})
    assert [d["block_type"] for d in out] == ["findings_summary", "finding_details"]


def test_only_a_text_block_links_a_library_item():
    with pytest.raises(blocks.BlockOptionsError):
        block_sections.normalise([{"block_type": "team", "title": "T", "content_ref_id": "lib-1"}])
    out = block_sections.normalise([{"block_type": "text", "title": "T", "content_ref_id": "lib-1"}])
    assert out[0]["content_ref_id"] == "lib-1"


def test_api_schema_derives_section_type_and_refuses_bad_options():
    from pydantic import ValidationError
    from schemas.report_layout import ReportSectionCreate
    s = ReportSectionCreate(block_type="finding_details", title="F", options={"layout": "flow"})
    assert s.section_type == SectionType.FINDINGS
    assert ReportSectionCreate(block_type="key_facts", title="K").section_type is None
    with pytest.raises(ValidationError) as exc:
        ReportSectionCreate(block_type="finding_details", title="F", options={"nope": 1})
    assert "unknown option 'nope'" in str(exc.value)
    # Old clients: section_type only.
    old = ReportSectionCreate(section_type="testcases", title="T")
    assert old.block_type is None and old.section_type == SectionType.TESTCASES


# ── the disclosure rule ─────────────────────────────────────────────────────

ALPHA, BRAVO, CHARLIE, DELTA = "Alphacrit finding", "Bravohigh finding", "Charlielow finding", "Deltafixed finding"
TC_TITLE, CA_TITLE = "Quasar sweep", "Nebula implant"


def _data():
    asset = SimpleNamespace(id="a1", name="host-a", asset_type="HOST")
    alpha = _finding(ALPHA, "CRITICAL", cvss_score=9.8, assets=[asset], description="Alpha body text")
    bravo = _finding(BRAVO, "HIGH", cvss_score=8.0, description="Bravo body text")
    charlie = _finding(CHARLIE, "LOW", cvss_score=3.0, description="Charlie body text")
    delta = _finding(DELTA, "MEDIUM", cvss_score=5.0, status="REMEDIATED", description="Delta body text")
    tc = _tc(TC_TITLE, is_executed=True, is_successful=True, findings=[alpha, charlie])
    ca = SimpleNamespace(id=str(uuid.uuid4()), title=CA_TITLE, artifact_type="BINARY", status="CLEANED",
                         location="C:\\x", description="", cleanup_notes="", assets=[], findings=[],
                         classification_level=None, classification_suffix=None)
    return [alpha, bravo, charlie, delta], [tc], [ca]


def _filtered_layout():
    """Critical and High open findings in detail; nothing else."""
    return [_blk("text", "Letter", content="Thank you for the engagement."),
            _blk("finding_details", "Findings",
                 {"severities": ["CRITICAL", "HIGH"], "status_groups": ["open"]})]


def _outputs(sections, findings, testcases, cleanup):
    from utils.reports import HTMLReportGenerator, MarkdownReportGenerator, PDFReportGenerator
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.word.generator import DocxReportGenerator
    args = (_engagement(), sections, findings, testcases, cleanup)
    docx = DocxReportGenerator(*args).generate()
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        docx_xml = z.read("word/document.xml").decode("utf-8")
    return {
        "pdf": "\n".join(pdf_pages_text(PagedReportGenerator(*args).generate())),
        "pdf_classic": "\n".join(pdf_pages_text(PDFReportGenerator(*args).generate())),
        "html": HTMLReportGenerator(*args).generate(),
        "markdown": MarkdownReportGenerator(*args).generate(),
        "docx": docx_xml,
    }


def _xlsx_titles(sections, findings):
    from openpyxl import load_workbook
    from utils.reports.xlsx_report import XLSXReportGenerator
    wb = load_workbook(io.BytesIO(XLSXReportGenerator(_engagement(), sections, findings, []).generate()))
    return {str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None}


def test_finding_block_filters_decide_what_every_format_delivers():
    findings, tcs, cas = _data()
    outputs = _outputs(_filtered_layout(), findings, tcs, cas)
    for fmt, text in outputs.items():
        assert "Thank you for the engagement" in text, fmt
        assert ALPHA in text and BRAVO in text, fmt
        for leak in (CHARLIE, DELTA, "Charlie body text", "Delta body text", TC_TITLE, CA_TITLE):
            assert leak not in text, (fmt, leak)
    cells = _xlsx_titles(_filtered_layout(), findings)
    assert ALPHA in cells and BRAVO in cells and CHARLIE not in cells and DELTA not in cells


def test_admitted_set_is_the_union_of_the_finding_blocks():
    findings, _, _ = _data()
    sections = [_blk("findings_summary", "Summary", {"severities": ["LOW"]}),
                _blk("finding_details", "Details", {"severities": ["CRITICAL"]})]
    doc = build_report_document(_engagement(), sections, findings, [])
    assert sorted(f.title for f in doc.findings) == sorted([ALPHA, CHARLIE])
    # Numbers run over the admitted findings only.
    assert [f.ref for f in doc.findings] == ["F01", "F02"]
    md = _outputs(sections, findings, [], [])["markdown"]
    assert ALPHA in md and CHARLIE in md and BRAVO not in md and DELTA not in md


def test_counts_overview_and_graph_see_only_admitted_findings():
    findings, tcs, _ = _data()
    sections = [_blk("risk_overview", "Overview"), _blk("attack_narrative", "Graph", {"mode": "graph"}),
                _blk("finding_details", "Details", {"severities": ["HIGH"]})]
    doc = build_report_document(_engagement(), sections, findings, tcs)
    assert [f.title for f in doc.findings] == [BRAVO]
    html = _payload(_outputs(sections, findings, tcs, [])["html"])
    assert [f["title"] for f in html["findings"]] == [BRAVO]
    assert ALPHA not in str(html) and CHARLIE not in str(html)


def test_no_finding_block_means_no_findings_anywhere():
    findings, tcs, cas = _data()
    sections = [_blk("text", "Letter", content="Thank you for the engagement."), _blk("key_facts", "Facts"),
                _blk("risk_overview", "Overview"), _blk("attack_narrative", "Graph")]
    doc = build_report_document(_engagement(), sections, findings, tcs, cas)
    assert (doc.findings, doc.testcases, doc.cleanup) == ([], [], [])
    for fmt, text in _outputs(sections, findings, tcs, cas).items():
        for leak in (ALPHA, BRAVO, CHARLIE, DELTA, "host-a", TC_TITLE, CA_TITLE):
            assert leak not in text, (fmt, leak)
    from utils.reports.xlsx_report import FindingsSpreadsheetError, XLSXReportGenerator
    with pytest.raises(FindingsSpreadsheetError):
        XLSXReportGenerator(_engagement(), sections, findings, []).generate()


def test_test_cases_name_only_admitted_findings():
    findings, tcs, _ = _data()
    sections = [_blk("finding_details", "Details", {"severities": ["CRITICAL"]}), _blk("test_cases", "Tests")]
    doc = build_report_document(_engagement(), sections, findings, tcs)
    assert [lf.title for lf in doc.testcases[0].findings] == [ALPHA]
    for fmt, text in _outputs(sections, findings, tcs, []).items():
        assert TC_TITLE in text, fmt
        assert CHARLIE not in text, fmt


def test_test_cases_and_cleanup_need_their_blocks():
    findings, tcs, cas = _data()
    doc = build_report_document(_engagement(), [_blk("test_cases", "T")], findings, tcs, cas)
    assert doc.testcases and not doc.cleanup and not doc.findings
    doc = build_report_document(_engagement(), [_blk("cleanup", "C")], findings, tcs, cas)
    assert doc.cleanup and not doc.testcases and not doc.findings


def test_details_fields_and_labels_apply_in_every_format():
    findings, _, _ = _data()
    alpha = findings[0]
    alpha.impact = "Impactful words here"
    alpha.mitigations = "Mitigation words here"
    sections = [_blk("finding_details", "Details",
                     {"severities": ["CRITICAL"], "fields": ["description", "mitigations"],
                      "field_labels": {"mitigations": "What to do"}})]
    doc = build_report_document(_engagement(), sections, findings, [])
    assert [(f.key, f.label) for f in doc.findings[0].fields] == [("description", "Description"),
                                                                    ("mitigations", "What to do")]
    for fmt, text in _outputs(sections, findings, [], []).items():
        assert "Mitigation words here" in text, fmt
        assert "Impactful words here" not in text, fmt


def test_custom_fields_follow_the_fields_list():
    findings, _, _ = _data()
    alpha = findings[0]
    alpha.custom_fields = {"ticket": "SEC-77", "owner": "Ops team"}
    defs = [SimpleNamespace(field_key="ticket", label="Ticket", field_type="text"),
            SimpleNamespace(field_key="owner", label="Owner", field_type="text")]
    every = build_report_document(_engagement(), [_blk("finding_details", "D", {"severities": ["CRITICAL"]})],
                                  findings, [], finding_custom_fields=defs)
    assert every.findings[0].custom_fields == [("Ticket", "SEC-77"), ("Owner", "Ops team")]
    picked = build_report_document(
        _engagement(), [_blk("finding_details", "D", {"severities": ["CRITICAL"],
                                                       "fields": ["description", "cf:owner"]})],
        findings, [], finding_custom_fields=defs)
    assert picked.findings[0].custom_fields == [("Owner", "Ops team")]
    assert picked.findings[0].custom_field_keys == ["owner"]


def test_summary_without_details_carries_no_finding_body():
    findings, _, _ = _data()
    sections = [_blk("findings_summary", "Summary")]
    doc = build_report_document(_engagement(), sections, findings, [])
    assert doc.findings and all(not f.fields and not f.evidence for f in doc.findings)
    for fmt, text in _outputs(sections, findings, [], []).items():
        assert ALPHA in text, fmt
        assert "Alpha body text" not in text, fmt


# ── structural parts, library text, legacy lists ────────────────────────────

def test_structural_parts_print_only_when_the_layout_has_them():
    findings, _, _ = _data()
    bare = [_blk("finding_details", "Details")]
    classic = "\n".join(pdf_pages_text(__import__("utils.reports", fromlist=["PDFReportGenerator"])
                                       .PDFReportGenerator(_engagement(), bare, findings, []).generate()))
    assert "TABLE OF CONTENTS" not in classic and "EXPOSURE BY ASSET" not in classic
    full = [_blk("contents", "Contents"), _blk("risk_overview", "Overview")] + bare
    classic = "\n".join(pdf_pages_text(__import__("utils.reports", fromlist=["PDFReportGenerator"])
                                       .PDFReportGenerator(_engagement(), full, findings, []).generate()))
    assert "TABLE OF CONTENTS" in classic and "EXPOSURE BY ASSET" in classic
    from utils.reports import HTMLReportGenerator
    meta = _payload(HTMLReportGenerator(_engagement(), bare, findings, []).generate())
    assert meta["theme"]["overview"] is False and meta["theme"]["graph"] is False


def test_text_block_prints_the_library_items_text():
    sec = _blk("text", "Methodology", content="stale copy")
    sec.content_ref_id = "lib-1"
    doc = build_report_document(_engagement(), [sec], [], [], content_items={"lib-1": "Library methodology text"})
    assert [b.content for b in doc.blocks if b.kind == "text"] == ["Library methodology text"]
    assert doc.sections[0].content == "Library methodology text"
    # The item gone (deleted): the block's own text.
    doc = build_report_document(_engagement(), [sec], [], [], content_items={})
    assert doc.sections[0].content == "stale copy"


def test_report_variables_fill_text_blocks():
    eng = _engagement()
    doc = build_report_document(eng, [_blk("text", "T", content="Hello {{ engagement.name }}")], [], [])
    assert doc.sections[0].content == f"Hello {eng.name}"
    assert [b.content for b in doc.blocks if b.kind == "text"] == [doc.sections[0].content]


def test_legacy_in_memory_list_reads_as_the_migrated_layout():
    old = [_section(SectionType.TEXT, "Intro"), _section(SectionType.FINDINGS, "Findings"),
           _section(SectionType.TESTCASES, "Tests")]
    assert [sp.kind for sp in blocks.specs(old)] == ["cover", "contents", "risk_overview", "attack_narrative",
                                                      "text", "findings_summary", "finding_details", "test_cases"]
    no_findings = [_section(SectionType.TEXT, "Intro")]
    assert [sp.kind for sp in blocks.specs(no_findings)] == ["cover", "contents", "text"]


def test_unknown_stored_kind_is_skipped_not_fatal():
    findings, _, _ = _data()
    sections = [_blk("text", "A", content="kept"), SimpleNamespace(**{**vars(_blk("text", "B")),
                                                                        "block_type": "from_the_future"})]
    doc = build_report_document(_engagement(), sections, findings, [])
    assert [b.kind for b in doc.blocks] == ["text"]


# ── preflight notes ─────────────────────────────────────────────────────────

def test_block_notes_name_the_formats_that_skip_a_block():
    from utils.report_preflight import block_notes
    sections = [_blk("text", "Letter"), _blk("key_facts", "At a glance"), _blk("contents", "Contents")]
    every = block_notes(sections)
    assert [n["section_id"] for n in every] == [sections[1].id, sections[2].id]
    assert "Classic PDF" in every[0]["message"] and "Word" in every[0]["message"]
    assert block_notes(sections, "pdf", "weasyprint") == []
    classic = block_notes(sections, "pdf", "reportlab")
    assert [n["section_id"] for n in classic] == [sections[1].id]
    md = block_notes(sections, "markdown")
    assert [n["section_id"] for n in md] == [sections[1].id, sections[2].id]
    assert block_notes(sections, "xlsx") == [] and block_notes(sections, "json_layout_zip") == []
