"""The phase 4 report blocks (docs/report-engine-weasyprint.md 9.2, milestone
M10): the attack narrative's timeline, detection results, ATT&CK coverage,
retest results, and document control's hashes.

Above all the disclosure rule: a finding the layout leaves out never shows
its title in the timeline, the coverage or the retest comparison, and a
count-only layout prints the comparison's figures, never a row.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from tests.report_factories import _engagement, _finding, _profile, _tc, pdf_pages_text
from utils.reports import blocks
from utils.reports.blocks import legacy
from utils.reports.content import build_report_document


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _blk(kind, title="", options=None, content="", level=None):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content=content, options=options, content_ref_id=None,
                           classification_level=level, classification_suffix=None, page_break_before=False)


def _doc(sections, findings, testcases, extras=None, **kw):
    eng = _engagement(**kw.pop("eng", {}))
    eng.last_report_number = kw.pop("last_number", None)
    return build_report_document(eng, sections, findings, testcases, extras=extras or {}, **kw)


def _prepare(doc, kind):
    item = next(b for b in doc.blocks if b.kind == kind)
    return blocks.get(kind).prepare(doc, item.spec)


def _pdf_text(sections, findings, testcases, extras=None, **kw):
    from utils.reports.paged import PagedReportGenerator
    pdf = PagedReportGenerator(_engagement(), sections, findings, testcases, [],
                               block_inputs={"extras": extras or {}}, **kw).generate()
    return " ".join(pdf_pages_text(pdf))


HIDDEN = "Zulu hidden low"   # a finding every layout below leaves out


def _world():
    """Three findings (one Low, left out by the layouts' Critical-High
    filter), four test cases: two dated (out of order), one with a result
    and no time, one never run."""
    web = SimpleNamespace(id="as-1", name="web01", asset_type="HOST")
    alpha = _finding("Alpha injection", "CRITICAL", cvss_score=9.8, assets=[web])
    bravo = _finding("Bravo roast", "HIGH", cvss_score=8.0)
    hidden = _finding(HIDDEN, "LOW", cvss_score=2.0)
    late = _tc("Kerberoast the service", is_executed=True, is_successful=True,
               executed_at=datetime(2026, 12, 2, 14, 30), detection_result="DETECTED", findings=[bravo, hidden])
    early = _tc("Phish the helpdesk", is_executed=True, is_successful=True,
                executed_at=datetime(2026, 12, 1, 9, 5), detection_result="NOT_DETECTED", findings=[alpha])
    untimed = _tc("Dump LSASS", is_executed=True, is_successful=False, executed_at=None,
                  detection_result="PARTIAL")
    never = _tc("Never ran", detection_result="NOT_ASSESSED")
    extras = {
        "techniques": {"finding": {alpha.id: ["T1190"], hidden.id: ["T1003.001", "T1110"]},
                       "testcase": {early.id: ["T1566.001", "t1059.001 "], late.id: ["T1558.003"],
                                    untimed.id: ["T1003.001", "T9999"]}},
        # Dump LSASS led to the hidden finding (chain), Phish led to Kerberoast.
        "chain": [{"source_type": "testcase", "source_id": untimed.id, "target_type": "finding",
                   "target_id": hidden.id},
                  {"source_type": "testcase", "source_id": early.id, "target_type": "testcase",
                   "target_id": late.id}],
    }
    return (alpha, bravo, hidden), (late, early, untimed, never), extras


def _crit_high():
    return _blk("findings_summary", "Summary", {"severities": ["CRITICAL", "HIGH"]})


# ── the registry ────────────────────────────────────────────────────────────

def test_the_phase_4_kinds_are_registered_with_their_options():
    for kind in ("retest_results", "detection_results", "attack_coverage"):
        b = blocks.get(kind)
        assert b is not None and b.formats == ("pdf", "docx", "html"), kind
    assert blocks.validate_options("attack_narrative", {"mode": "timeline"}) == {"mode": "timeline"}
    assert blocks.validate_options("attack_coverage", {"style": "heatmap"}) == {"style": "heatmap"}
    assert blocks.validate_options("retest_results", {"baseline": str(uuid.uuid4())})
    with pytest.raises(blocks.BlockOptionsError, match="baseline"):
        blocks.validate_options("retest_results", {"baseline": "the one before"})
    with pytest.raises(blocks.BlockOptionsError, match="outcomes"):
        blocks.validate_options("detection_results", {"outcomes": ["seen"]})
    with pytest.raises(blocks.BlockOptionsError, match="mode"):
        blocks.validate_options("attack_narrative", {"mode": "movie"})


def test_the_narrative_needs_test_cases_only_for_its_timeline():
    findings, tcs, extras = _world()
    for view in ("path", "everything"):
        graph = _doc([_blk("attack_narrative", options={"mode": "graph", "view": view}), _crit_high()],
                     list(findings), list(tcs))
        assert graph.testcases == [], view
    for mode in ("timeline", "both"):
        doc = _doc([_blk("attack_narrative", options={"mode": mode}), _crit_high()], list(findings), list(tcs))
        assert len(doc.testcases) == 4, mode
        # counts.testcases.* follow the test cases the document holds.
        from utils.reports.word.context import serialize_report
        assert serialize_report(doc)["counts"]["testcases"]["total"] == 4
    narrative = blocks.get("attack_narrative")
    for mode in ("graph", "timeline", "both"):                           # every format since 2.9
        assert narrative.formats_of({"mode": mode}) == ("pdf", "docx", "html"), mode


# ── attack narrative: the timeline ──────────────────────────────────────────

def test_timeline_runs_in_time_order_with_the_untimed_last():
    findings, tcs, extras = _world()
    doc = _doc([_blk("attack_narrative", options={"mode": "timeline"}), _crit_high()], list(findings), list(tcs),
               extras)
    tl = _prepare(doc, "attack_narrative")["timeline"]
    assert [s["title"] for s in tl["steps"]] == ["Phish the helpdesk", "Kerberoast the service", "Dump LSASS"]
    assert tl["undated_from"] == 2 and [s["dated"] for s in tl["steps"]] == [True, True, False]
    assert tl["steps"][0]["time"] == "09:05" and tl["steps"][0]["day"] == "Dec 1, 2026"
    assert tl["detected"] == 1 and tl["assessed"] == 3
    assert tl["span"] == "December 1, 2026 to December 2, 2026"
    # Techniques normalised, named from the local catalogue; unknown ids as typed.
    assert tl["steps"][0]["techniques"] == [
        {"id": "T1059.001", "name": "Command and Scripting Interpreter: PowerShell"},
        {"id": "T1566.001", "name": "Phishing: Spearphishing Attachment"}]
    assert {"id": "T9999", "name": ""} in tl["steps"][2]["techniques"]
    # Phish led on to Kerberoast (a chain link between test cases).
    kerb = next(t for t in doc.testcases if t.title == "Kerberoast the service")
    assert tl["steps"][0]["led_to"] == [kerb.number]
    # The never-run test case only when asked for, after the dated steps.
    doc = _doc([_blk("attack_narrative", options={"mode": "timeline", "show_not_executed": True}), _crit_high()],
               list(findings), list(tcs), extras)
    steps = _prepare(doc, "attack_narrative")["timeline"]["steps"]
    assert [s["title"] for s in steps][-1] == "Never ran" and not steps[-1]["executed"]


def test_timeline_names_only_findings_the_report_holds():
    findings, tcs, extras = _world()
    doc = _doc([_blk("attack_narrative", options={"mode": "timeline"}), _crit_high()], list(findings), list(tcs),
               extras)
    steps = {s["title"]: s for s in _prepare(doc, "attack_narrative")["timeline"]["steps"]}
    assert [f["title"] for f in steps["Kerberoast the service"]["findings"]] == ["Bravo roast"]
    # Its chain led to the hidden finding: not named, not counted.
    assert steps["Dump LSASS"]["findings"] == []
    assert HIDDEN not in json.dumps(steps, default=str)
    text = _pdf_text([_blk("attack_narrative", "Narrative", {"mode": "both"}), _crit_high()],
                     list(findings), list(tcs), extras)
    assert "Phish the helpdesk" in text and "Alpha injection" in text and "Times are UTC" in text
    assert HIDDEN not in text and "Time not recorded" in text


# ── detection results ───────────────────────────────────────────────────────

def test_detection_results_group_by_the_configured_results():
    from utils.status_roles import DetectionResults
    findings, tcs, extras = _world()
    doc = _doc([_blk("detection_results")], list(findings), list(tcs), extras)
    data = _prepare(doc, "detection_results")
    assert [g["label"] for g in data["groups"]] == ["Detected", "Partially Detected", "Not Detected"]
    assert data["headline"].startswith("1 of 3 assessed test cases was detected, 1 partially and 1 not at all.")
    assert "1 test case was not assessed" in data["headline"]
    assert [(t["label"], t["value"]) for t in data["tiles"]] == [
        ("Detected", 1), ("Partially Detected", 1), ("Not Detected", 1), ("Not Assessed", 1)]
    # Techniques by id; the untimed one has no run time.
    lsass = data["groups"][1]["rows"][0]
    assert [t["id"] for t in lsass["techniques"]] == ["T1003.001", "T9999"] and lsass["executed"] == ""

    # An installation's own results: their labels and order; "not assessed"
    # listed only when asked for; one table in run order when ungrouped.
    custom = DetectionResults([
        {"key": "ALERTED", "label": "SOC alerted", "outcome": "detected", "sort_order": 2},
        {"key": "NOT_DETECTED", "label": "Missed", "outcome": "missed", "sort_order": 1},
        {"key": "PARTIAL", "label": "Logged only", "outcome": "partial", "sort_order": 3},
        {"key": "DETECTED", "label": "Seen", "outcome": "detected", "sort_order": 4},
        {"key": "NOT_ASSESSED", "label": "No data", "outcome": "not_assessed", "sort_order": 5}])
    doc = _doc([_blk("detection_results", options={"outcomes": ["missed", "not_assessed"]})], list(findings),
               list(tcs), extras, detection_results=custom)
    data = _prepare(doc, "detection_results")
    assert [g["label"] for g in data["groups"]] == ["Missed", "No data"]
    assert [t["label"] for t in data["tiles"]] == ["Missed", "SOC alerted", "Logged only", "Seen", "No data"]
    doc = _doc([_blk("detection_results", options={"group_by": "time"})], list(findings), list(tcs), extras)
    rows = _prepare(doc, "detection_results")["groups"][0]["rows"]
    assert [r["title"] for r in rows] == ["Phish the helpdesk", "Kerberoast the service", "Dump LSASS"]


def test_detection_results_bring_test_cases_in_and_print():
    findings, tcs, extras = _world()
    doc = _doc([_blk("detection_results")], list(findings), list(tcs), extras)
    assert len(doc.testcases) == 4 and doc.findings == []
    text = _pdf_text([_blk("detection_results", "Detection")], list(findings), list(tcs), extras)
    assert "1 of 3 assessed test cases was detected" in text and "RUN (UTC)" in text
    assert "Kerberoast the service" in text and "T1558.003" in text


# ── ATT&CK coverage ─────────────────────────────────────────────────────────

def test_coverage_by_tactic_with_outcomes_from_the_tests():
    from utils.reports.blocks.attack_coverage import technique_outcome
    findings, tcs, extras = _world()
    doc = _doc([_blk("attack_coverage"), _crit_high()], list(findings), list(tcs), extras)
    data = _prepare(doc, "attack_coverage")
    by = {t["name"]: {r["id"]: r for r in t["rows"]} for t in data["tactics"]}
    assert list(by) == ["Initial Access", "Execution", "Credential Access", "Other"]
    assert by["Initial Access"]["T1190"]["findings"] == 1 and by["Initial Access"]["T1190"]["outcome"] == "not_assessed"
    assert by["Initial Access"]["T1566.001"]["outcome"] == "missed"
    assert by["Credential Access"]["T1558.003"]["outcome"] == "detected"
    assert by["Credential Access"]["T1003.001"]["outcome"] == "partial"
    assert by["Other"]["T9999"]["name"] == ""
    assert technique_outcome(["detected", "missed"]) == "partial"
    assert technique_outcome(["detected", "not_assessed"]) == "detected"
    assert technique_outcome(["not_assessed"]) == "not_assessed"
    # Only from findings: test-case techniques gone.
    doc = _doc([_blk("attack_coverage", options={"sources": ["findings"]}), _crit_high()], list(findings),
               list(tcs), extras)
    ids = [r["id"] for t in _prepare(doc, "attack_coverage")["tactics"] for r in t["rows"]]
    assert ids == ["T1190"]


def test_coverage_counts_nothing_of_a_left_out_finding():
    findings, tcs, extras = _world()
    # T1110 (Brute Force) is only on the hidden finding.
    doc = _doc([_blk("attack_coverage", options={"sources": ["findings"]}), _crit_high()], list(findings), [],
               extras)
    ids = {r["id"] for t in _prepare(doc, "attack_coverage")["tactics"] for r in t["rows"]}
    assert "T1110" not in ids and "T1003.001" not in ids
    for style in ("table", "heatmap"):
        text = _pdf_text([_blk("attack_coverage", "Coverage", {"style": style, "show_refs": True}), _crit_high()],
                         list(findings), list(tcs), extras)
        assert "T1190" in text and "Exploit Public-Facing Application" in text, style
        assert "T1110" not in text and HIDDEN not in text, style
    assert "Not detected" in text  # the heat map's key


def test_attack_catalogue_reads_the_frontend_dataset():
    from utils import attack_catalogue as cat
    assert [t["id"] for t in cat.tactics()][:3] == ["TA0043", "TA0042", "TA0001"]
    assert cat.technique_name("T1059.001") == "Command and Scripting Interpreter: PowerShell"
    assert cat.technique_tactics("T1059.001") == ["TA0002"]
    assert cat.normalise(" t1003.001") == "T1003.001" and cat.normalise("TA0001") is None
    assert cat.technique_name("T9999") == "" and cat.technique_tactics("T9999") == []


# ── retest results ──────────────────────────────────────────────────────────

ISSUED = datetime(2026, 12, 5, 12, 0)


def _retest_world():
    """A baseline that printed F01-F05 and F06 (since deleted). Now:
    F01 partly fixed on one of two assets, F02 fixed (it was open when
    issued: its change is recorded), F03 risk accepted, F04 still open
    and left out of this report (Low), F05 withdrawn; F07 is new."""
    f1 = _finding("Alpha injection", "CRITICAL", cvss_score=9.8, report_number=1,
                  assets=[SimpleNamespace(id="a1", name="web01", asset_type="HOST")])
    f2 = _finding("Bravo roast", "HIGH", cvss_score=8.0, status="CLOSED", report_number=2)
    f3 = _finding("Charlie accepted", "HIGH", cvss_score=7.0, status="RISK_ACCEPTED", report_number=3)
    f4 = _finding(HIDDEN, "LOW", cvss_score=2.0, report_number=4)
    f7 = _finding("Golf new", "HIGH", cvss_score=7.5)
    gone, withdrawn = str(uuid.uuid4()), str(uuid.uuid4())

    def now(f, status, **kw):
        return {"id": f if isinstance(f, str) else f.id, "status": status, "severity": "HIGH",
                "classification_level": None, "classification_suffix": None, "status_changed_at": None,
                "created_at": datetime(2026, 11, 1), "report_number": None, "assets": [], "status_changes": [],
                **kw}
    retest = {
        "baselines": [
            {"id": "older", "label": "Draft for review", "reference": "RT-1", "version": "0.9",
             "issued_at": datetime(2026, 11, 20), "layout_name": "x", "numbers": {f1.id: 1}},
            {"id": "base", "label": "", "reference": "RT-1", "version": "1.0", "issued_at": ISSUED,
             "layout_name": "x", "numbers": {f1.id: 1, f2.id: 2, f3.id: 3, f4.id: 4, withdrawn: 5, gone: 6}},
            {"id": "uploaded", "label": "Their copy", "reference": "", "version": "", "layout_name": "",
             "issued_at": ISSUED + timedelta(days=1), "numbers": {}},
        ],
        "findings": {
            f1.id: now(f1, "VERIFIED", report_number=1, assets=[
                {"name": "web01", "remediated": True, "remediated_at": datetime(2026, 12, 10)},
                {"name": "web02", "remediated": False, "remediated_at": None}]),
            f2.id: now(f2, "CLOSED", report_number=2, status_changed_at=ISSUED + timedelta(days=3),
                       status_changes=[{"at": ISSUED - timedelta(days=9), "before": "OPEN"},
                                       {"at": ISSUED + timedelta(days=3), "before": "REPORTED"}]),
            f3.id: now(f3, "RISK_ACCEPTED", report_number=3, status_changed_at=ISSUED - timedelta(days=1)),
            f4.id: now(f4, "OPEN", report_number=4, classification_level="S"),
            withdrawn: now(withdrawn, "WITHDRAWN", status_changed_at=ISSUED + timedelta(days=1)),
        },
    }
    return [f1, f2, f3, f4, f7], {"retest": retest}


def _letter(*extra_blocks, retest_opts=None):
    return [_blk("text", "Opening", content="Dear client,"),
            _blk("retest_results", "Retest results", retest_opts),
            *extra_blocks]


def test_retest_outcomes_against_the_latest_issued_report_with_numbers():
    findings, extras = _retest_world()
    doc = _doc(_letter(_crit_high()), findings, [], extras, last_number=6)
    data = _prepare(doc, "retest_results")
    # "Their copy" (uploaded, no numbers) is skipped; the 1.0 issue is it.
    assert data["baseline"]["name"] == "RT-1 v1.0" and data["baseline"]["date"] == "December 5, 2026"
    rows = {r["ref"]: r for r in data["rows"]}
    assert [(r["ref"], r["outcome"]) for r in data["rows"]] == [
        ("F01", "partial"), ("F02", "fixed"), ("F03", "accepted"), ("F04", "open"), ("F05", "removed"),
        ("F06", "removed"), ("F07", "new")]
    assert rows["F01"]["detail"] == "1 of 2 assets" and "web01: fixed Dec 10, 2026" in rows["F01"]["assets"]
    # Then → now: F02 was Reported when issued (its first change after the
    # issue says what it was before), F03 unchanged since.
    assert (rows["F02"]["then"], rows["F02"]["now"]) == ("Reported", "Closed – Fixed")
    assert (rows["F03"]["then"], rows["F03"]["now"]) == ("Risk Accepted", "Risk Accepted")
    assert rows["F05"]["then"] == "—" and rows["F06"]["now"] == "Deleted"
    # The left-out Low finding: its number and statuses, never its title.
    assert rows["F04"]["in_document"] is False and rows["F04"]["title"] == "" and rows["F04"]["severity"] == ""
    new = data["rows"][-1]
    assert new["title"] == "Golf new" and new["then"] == "—"
    assert {t["key"]: t["value"] for t in data["tiles"]} == {
        "fixed": 1, "partial": 1, "open": 1, "accepted": 1, "removed": 2, "new": 1}


def test_retest_pdf_never_prints_a_left_out_title_and_marks_the_banner():
    findings, extras = _retest_world()
    text = _pdf_text(_letter(_crit_high()), findings, [], extras)
    assert "Compared with RT-1 v1.0, issued December 5, 2026." in text
    assert "Partially fixed" in text and "New since the baseline" in text and "Not in this report" in text
    assert HIDDEN not in text
    # The left-out finding is SECRET: its row is only a number and a status,
    # but the banner covers it (the safe side).
    doc = _doc(_letter(_crit_high()), findings, [], extras, marking_profile=_profile(), eng={"default": "U"})
    assert doc.banner.level == "S"
    # The table carries its highest row mark: the SECRET row is the left-out
    # finding's (number and status only), each row its own.
    marked = " ".join(_pdf_text(_letter(_crit_high()), findings, [], extras,
                                marking_profile=_profile(table_mark_anchors=["TOP_RIGHT"])).split())
    assert "(S) REF FINDING SEVERITY" in marked and "F04 (S) Not in this report" in marked


def test_retest_only_in_document_and_count_only():
    findings, extras = _retest_world()
    doc = _doc(_letter(_crit_high(), retest_opts={"only_in_document": True}), findings, [], extras)
    data = _prepare(doc, "retest_results")
    assert all(r["in_document"] for r in data["rows"])
    assert {t["key"]: t["value"] for t in data["tiles"]}["removed"] == 2      # figures still count every one
    # No finding block: figures only, never a row (no number, no title).
    doc = _doc(_letter(), findings, [], extras)
    assert doc.count_only
    data = _prepare(doc, "retest_results")
    assert data["rows"] == [] and {t["key"]: t["value"] for t in data["tiles"]}["new"] == 1
    text = _pdf_text(_letter(), findings, [], extras)
    for title in ("Alpha injection", "Bravo roast", "Golf new", HIDDEN, "F01", "F04"):
        assert title not in text, title
    assert "PARTIALLY FIXED" in text


def test_retest_chosen_baseline_and_no_baseline():
    findings, extras = _retest_world()
    doc = _doc(_letter(_crit_high(), retest_opts={"baseline": str(uuid.uuid4())}), findings, [], extras)
    assert "not an issued report of this engagement" in _prepare(doc, "retest_results")["message"]
    older = str(uuid.uuid4())
    extras["retest"]["baselines"][0]["id"] = older
    doc = _doc(_letter(_crit_high(), retest_opts={"baseline": older}), findings, [], extras)
    data = _prepare(doc, "retest_results")
    assert data["baseline"]["name"] == "Draft for review"
    assert [r["outcome"] for r in data["rows"]][:1] == ["partial"]
    assert sum(1 for r in data["rows"] if r["outcome"] == "new") == 3          # F02, F03 and F07 are new since
    # Nothing issued at all: why is for the author (pre-flight, prepare's
    # message); the client's document never carries an instruction. With
    # its heading and hide_when_empty off, a neutral line under it.
    none = {"retest": {"baselines": [], "findings": {}}}
    doc = _doc(_letter(_crit_high()), findings, [], none)
    assert _prepare(doc, "retest_results")["message"].endswith("Issue a report of this engagement first.")
    text = _pdf_text(_letter(_crit_high()), findings, [], none)
    assert "Issue a report" not in text and "No issued report" not in text
    assert "RETEST RESULTS" in text.upper() and "There is no earlier report to compare with." in text
    # Without a heading (the retest letter's seed) or with hide_when_empty:
    # the block is left out entirely.
    for opts in ({"show_title": False}, {"hide_when_empty": True}):
        text = _pdf_text(_letter(_crit_high(), retest_opts=opts), findings, [], none)
        assert "compare with" not in text and "Retest results" not in text, opts
    from utils.reports.blocks.retest_results import choose_baseline
    assert choose_baseline([{"id": "u", "numbers": {}}], None)[1].endswith("before numbers were kept).")


# ── document control ────────────────────────────────────────────────────────

def test_document_control_prints_the_issued_files_hash():
    reports = [{"version": "1.0", "reference": "RT-1", "date": "December 5, 2026", "label": "Final",
                "issuer": "Ann Analyst", "sha256": "0123456789abcdef" + "f" * 48}]
    text = _pdf_text([_blk("document_control", "Document control")], [], [], {"reports": reports})
    assert "0123456789abcdef…" in text and "Ann Analyst" in text and "SHA-256" in text
    text = _pdf_text([_blk("document_control", "Document control", {"show_hash": False})], [], [],
                     {"reports": reports})
    assert "0123456789abcdef" not in text


# ── marks ───────────────────────────────────────────────────────────────────

def test_the_new_tables_carry_portion_marks_and_per_row_marks():
    findings, tcs, extras = _world()
    for f in findings:
        f.classification_level = "C"
    for t in tcs:
        t.classification_level = "U"
    tcs[0].classification_level = "S"           # Kerberoast the service
    layout = [_blk("attack_narrative", "Narrative", {"mode": "timeline"}), _blk("detection_results", "Detection"),
              _blk("attack_coverage", "Coverage"), _crit_high()]
    profile = _profile(table_mark_anchors=["TOP_RIGHT"])
    text = _pdf_text(layout, list(findings), list(tcs), extras, marking_profile=profile)
    assert "(S) Kerberoast the service" in text and "(U) Phish the helpdesk" in text
    # Each table carries its highest mark above it (TOP_RIGHT strips): the
    # timeline, the "Detected" table and the coverage hold the SECRET test case.
    flat = " ".join(text.split())
    assert "(S) TIME STEP" in flat and "(S) # TEST CASE" in flat and "(S) TECHNIQUE FINDINGS" in flat
    assert "(U) # TEST CASE" in flat
    per_row = _pdf_text(layout, list(findings), list(tcs), extras,
                        marking_profile=_profile(table_per_row_marks=True))
    assert "MARK" in per_row


# ── pre-flight ──────────────────────────────────────────────────────────────

def test_block_notes_for_the_new_kinds():
    from utils.report_preflight import block_notes
    sections = [_blk("attack_narrative", "Story", {"mode": "both"}), _blk("detection_results", "Detection"),
                _blk("attack_narrative", "Graph only", {"mode": "graph"})]
    # Each prints in PDF, Word and HTML now (2.9): only Markdown leaves them out.
    for fmt in ("pdf", "docx", "html"):
        assert block_notes(sections, fmt) == [], fmt
    md = block_notes(sections, "markdown")
    assert [n["section_id"] for n in md] == [s.id for s in sections]
    assert "printed in part" not in md[0]["message"]


# ── from the database ───────────────────────────────────────────────────────

async def _issued_report(db, eng, numbers, issued_at, **kw):
    from models.engagement_report import EngagementReport, ReportSource
    from models.evidence import Evidence
    ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename=f"k/{uuid.uuid4().hex}.pdf",
                  original_filename="Report.pdf", file_path="k/r.pdf", file_size=10, mime_type="application/pdf")
    db.add(ev)
    await db.flush()
    rep = EngagementReport(id=str(uuid.uuid4()), engagement_id=eng.id, evidence_id=ev.id,
                           source=ReportSource.GENERATED, format="pdf", finding_numbers=numbers,
                           issued_at=issued_at, reference="RT-9", version="1.0", file_sha256="ab" * 32, **kw)
    db.add(rep)
    await db.flush()
    return rep


async def test_block_inputs_load_techniques_chain_and_retest_state(db_session):
    from models.asset import Asset
    from models.associations import FindingAsset, FindingAttackTechnique, TestCaseAttackTechnique
    from models.chain_link import ChainLink
    from models.testcase import TestCase
    from models.version_history import VersionHistory
    from tests.factories import _make_engagement, _make_finding
    from utils.reports.block_inputs import load_block_inputs
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, title="Loaded finding", status="CLOSED",
                            status_changed_at=ISSUED + timedelta(days=2))
    tc = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="Loaded test", category="AD", description="d",
                  is_executed=True, executed_at=ISSUED)
    asset = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="dc01", asset_type="HOST", identifier="10.0.0.1")
    db_session.add_all([tc, asset])
    await db_session.flush()
    db_session.add_all([
        FindingAttackTechnique(finding_id=f.id, technique_id="T1190"),
        TestCaseAttackTechnique(testcase_id=tc.id, technique_id="T1558.003"),
        ChainLink(engagement_id=eng.id, source_type="testcase", source_id=tc.id, target_type="finding",
                  target_id=f.id),
        FindingAsset(finding_id=f.id, asset_id=asset.id, remediated=True, remediated_at=ISSUED + timedelta(days=1)),
        VersionHistory(entity_type="finding", entity_id=f.id, version=1, snapshot={"status": "REPORTED"},
                       changed_fields=["status"], created_at=ISSUED + timedelta(days=2)),
    ])
    await _issued_report(db_session, eng, {f.id: 1}, ISSUED)
    await db_session.flush()
    sections = [_blk("attack_narrative", options={"mode": "timeline"}), _blk("attack_coverage"),
                _blk("retest_results"), _blk("document_control")]
    extras = (await load_block_inputs(db_session, eng, SimpleNamespace(settings=None), sections))["extras"]
    assert extras["techniques"] == {"finding": {f.id: ["T1190"]}, "testcase": {tc.id: ["T1558.003"]}}
    assert extras["chain"] == [{"source_type": "testcase", "source_id": tc.id, "target_type": "finding",
                                "target_id": f.id}]
    base = extras["retest"]["baselines"][0]
    assert base["numbers"] == {f.id: 1} and base["issued_at"] == ISSUED
    state = extras["retest"]["findings"][f.id]
    assert state["status"] == "CLOSED" and state["assets"][0]["name"] == "dc01" and state["assets"][0]["remediated"]
    assert state["status_changes"] == [{"at": ISSUED + timedelta(days=2), "before": "REPORTED"}]
    assert extras["reports"][0]["sha256"] == "ab" * 32
    from utils.reports.blocks.retest_results import status_at
    assert status_at(state, ISSUED) == "REPORTED"


async def test_preflight_says_when_a_retest_has_nothing_to_compare_with(client, db_session, make_user,
                                                                       authenticate_as):
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement, _make_finding
    admin = await make_user(role="admin", username=f"m10_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, title="Pre-flight finding")
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Retest")
    db_session.add(layout)
    await db_session.flush()
    retest = ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, block_type="retest_results",
                           title="Retest", sort_order=0)
    from models.report_layout import SectionType
    db_session.add_all([retest, ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id,
                                              block_type="findings_summary", section_type=SectionType.FINDINGS,
                                              title="Findings", sort_order=1)])
    await db_session.flush()

    async def notes():
        r = await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout.id})
        assert r.status_code == 200, r.text
        return [w for w in r.json()["warnings"] if w["kind"] == "no_baseline"]
    first = await notes()
    assert len(first) == 1 and first[0]["section_id"] == retest.id
    assert "Issue a report of this engagement first" in first[0]["message"]
    await _issued_report(db_session, eng, {f.id: 1}, ISSUED)
    assert await notes() == []


# ── The attack graph and unlinked findings ──────────────────────────────────

def _scanner_world(n=20):
    """One finding a test case led to; ``n`` scanner findings tied only to web01."""
    web = SimpleNamespace(id="as-1", name="web01", asset_type="HOST")
    dc = SimpleNamespace(id="as-2", name="dc01", asset_type="HOST")
    lead = _finding("Lead finding", "CRITICAL", assets=[dc])
    loose = [_finding(f"Scanner hit {i}", "LOW", assets=[web]) for i in range(n)]
    tc = _tc("Spray", is_executed=True, is_successful=True, findings=[lead])
    return [lead, *loose], [tc]


def _graph_layout(unlinked=None):
    opts = {"mode": "graph", "view": "everything", **({"unlinked_findings": unlinked} if unlinked else {})}
    return [_blk("attack_narrative", "Attack narrative", opts), _blk("findings_summary", "Summary")]


def _render(sections, findings, testcases, limit=None):
    from utils.reports.paged import PagedReportGenerator
    gen = PagedReportGenerator(_engagement(), sections, findings, testcases, [], block_inputs={"extras": {}})
    if limit:
        gen.limit_items = limit
    pdf = gen.generate()
    return gen, " ".join(pdf_pages_text(pdf))


def test_unlinked_findings_option_is_offered_and_defaults_to_group():
    schema = blocks.get("attack_narrative").Options.model_json_schema()["properties"]["unlinked_findings"]
    assert schema["default"] == "group" and schema["enum"] == ["group", "show", "hide"]


def test_a_scanner_import_still_gets_a_graph_grouped_by_asset():
    findings, tcs = _scanner_world()
    gen, text = _render(_graph_layout(), findings, tcs)
    assert "20 findings" in text
    assert not gen.result.get("notes")


def test_a_graph_too_tall_to_print_is_left_out_with_a_warning_never_printed():
    findings, tcs = _scanner_world()
    gen, text = _render(_graph_layout("show"), findings, tcs)
    assert len(gen.result["notes"]) == 1
    note = gen.result["notes"][0]
    assert "attack graph was left out" in note and "21 boxes" in note and '"Group by asset"' in note
    assert "left out" not in text and "Attack narrative" not in text     # the block is out of the report


def test_the_builder_preview_says_why_the_graph_is_missing():
    findings, tcs = _scanner_world()
    _, text = _render(_graph_layout("show"), findings, tcs, limit=3)
    assert "attack graph was left out" in text



async def test_generation_returns_the_left_out_graph_as_a_report_warning(client, db_session, make_user,
                                                                         authenticate_as):
    from models.finding import Finding, Severity as FindingSeverity
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, created_by=admin.id)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="L")
    db_session.add(layout)
    await db_session.flush()
    db_session.add_all([
        ReportSection(report_layout_id=layout.id, block_type="attack_narrative", title="Attack narrative",
                      options={"mode": "graph", "view": "everything", "unlinked_findings": "show"}, sort_order=0),
        ReportSection(report_layout_id=layout.id, block_type="findings_summary", title="Findings", sort_order=1),
    ])
    # Fourteen findings nothing links: one column of fourteen boxes.
    db_session.add_all([Finding(id=str(uuid.uuid4()), engagement_id=eng.id, title=f"Loose {i}", description="d",
                                severity=FindingSeverity.LOW, status="OPEN", created_by=admin.id)
                        for i in range(14)])
    await db_session.flush()
    authenticate_as(admin)
    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                     "report_format": "pdf"})
    assert r.status_code == 200, r.text
    assert "The attack graph was left out: one column has 14 boxes" in r.headers.get("x-report-warning", "")
