"""Phase 1 of the report review (fable_report_generation_review.md), the
shared-content part: things the content model decides for every format.

- R1: finding order (and so F-numbers) is the same on every generation:
  severity, then score (highest first, unscored last), then oldest, then id.
- R3: a finding's status as the client reads it: "Open" while the team still
  works on it (never the internal "Draft"), else the configured label.
- R7: the layout decides what is delivered. A text-only layout carries no
  finding title, asset or attack graph in any format; a test-case-only layout
  carries no linked finding's title.
- R8: test case verdicts read "Attack succeeded" / "Attack blocked".
- R10: template placeholder text is detected (warning header, pre-flight).
- Word starter: the layout's sections print in the layout's order.
"""

from __future__ import annotations

import io
import random
import uuid
import zipfile
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from utils.reports import HTMLReportGenerator, MarkdownReportGenerator, PagedReportGenerator
from utils.reports.content import build_report_document, has_placeholder
from tests.report_factories import _engagement, _finding, _payload, _section, _tc, pdf_pages_text

SECRET_TITLE = "Zebracorn domain takeover"
SECRET_ASSET = "vault-secret.acme.test"
LINKED_TITLE = "Quokka linked finding"


# ── R1: ordering ─────────────────────────────────────────────────────────────

def _high(title, score, created, fid):
    return _finding(title, "HIGH", cvss_score=score, created_at=created, id=fid)


def test_finding_order_is_stable_and_uses_the_score():
    t0 = datetime(2026, 12, 1, 9, 0)
    rows = [
        _high("Seven seven", 7.7, t0, "id-a"),
        _high("Eight one", 8.1, t0 + timedelta(days=2), "id-b"),
        _high("Unscored", None, t0 - timedelta(days=5), "id-c"),
        _high("Seven seven later", 7.7, t0 + timedelta(hours=1), "id-d"),
        _high("Seven seven same time", 7.7, t0, "id-0"),
        _finding("Critical", "CRITICAL", cvss_score=None, created_at=t0, id="id-e"),
        _finding("Low", "LOW", cvss_score=9.9, created_at=t0, id="id-f"),
    ]
    sections = [_section(SectionType.FINDINGS, "Findings")]
    expected = [("F01", "Critical"), ("F02", "Eight one"), ("F03", "Seven seven same time"),
                ("F04", "Seven seven"), ("F05", "Seven seven later"), ("F06", "Unscored"), ("F07", "Low")]
    for seed in range(5):
        shuffled = rows[:]
        random.Random(seed).shuffle(shuffled)
        doc = build_report_document(_engagement(), sections, shuffled, [])
        assert [(f.ref, f.title) for f in doc.findings] == expected


# ── R3: client-facing status ─────────────────────────────────────────────────

def test_status_label_never_shows_the_internal_initial_label():
    from utils.status_roles import DEFAULT_FINDING_STATUSES as S
    assert S.label("OPEN") == "Draft"                    # the app's label is unchanged
    assert [S.report_label(k) for k in ("OPEN", "IN_REVIEW", "VERIFIED", "REPORTED", "REMEDIATED",
                                        "CLOSED", "RISK_ACCEPTED", "", None, "LEGACY")] == [
        "Open", "Open", "Confirmed", "Reported", "Fix Pending Retest", "Closed – Fixed", "Risk Accepted",
        "Open", "Open", "Open"]


def test_status_label_follows_roles_not_keys():
    from utils.status_roles import FindingStatuses
    custom = FindingStatuses([
        {"key": "NEW", "label": "Triage", "report_group": "open", "roles": ["initial", "outstanding"]},
        {"key": "QA", "label": "Peer check", "report_group": "open", "roles": ["outstanding"]},
        {"key": "OUT", "label": "Delivered", "report_group": "open", "roles": []},
    ])
    assert [custom.report_label(k) for k in ("NEW", "QA", "OUT")] == ["Open", "Open", "Delivered"]
    f = _finding("A", status="OUT")
    doc = build_report_document(_engagement(), [_section(SectionType.FINDINGS, "F")], [f], [],
                                finding_statuses=custom)
    assert (doc.findings[0].status, doc.findings[0].status_label) == ("OUT", "Delivered")


def test_draft_reaches_no_format():
    from utils.reports.word.context import serialize_report
    sections = [_section(SectionType.FINDINGS, "F")]
    findings = [_finding("Fresh", status="OPEN", id="f-1"), _finding("Checked", status="VERIFIED", id="f-2")]
    doc = build_report_document(_engagement(), sections, findings, [])
    assert [f.status_label for f in doc.findings] == ["Open", "Confirmed"]
    ctx = serialize_report(doc)
    assert [f["status_label"] for f in ctx["findings"]] == ["Open", "Confirmed"]
    assert ctx["findings"][0]["internal_status_label"] == "Draft"
    assert [(r["label"], r["count"]) for r in ctx["counts"]["status_rows"]] == [("Open", 1), ("Confirmed", 1)]
    html = HTMLReportGenerator(_engagement(), sections, findings, []).generate()
    assert [f["slabel"] for f in _payload(html)["findings"]] == ["Open", "Confirmed"]
    md = MarkdownReportGenerator(_engagement(), sections, findings, []).generate()
    assert "- **Status:** Open" in md and "Draft" not in md


# ── R7: the layout decides what is delivered ─────────────────────────────────

def _leaky_engagement():
    """A finding with a distinctive title and asset, a test case that
    discovered it, a cleanup item and an attack-chain edge."""
    asset = SimpleNamespace(name=SECRET_ASSET, asset_type="HOST")
    f = _finding(SECRET_TITLE, "CRITICAL", cvss_score=9.8, assets=[asset])
    tc = _tc("Recon sweep", is_executed=True, is_successful=True, findings=[f],
             assets=[SimpleNamespace(name="tc-host")])
    f.testcases = [tc]
    ca = SimpleNamespace(id=str(uuid.uuid4()), title="Implant", artifact_type="BINARY", status="CLEANED",
                         location="C:\\x", description="", cleanup_notes="", assets=[asset], findings=[f],
                         classification_level=None, classification_suffix=None)
    chain = [{"source_type": "testcase", "source_id": tc.id, "target_type": "finding",
              "target_id": f.id, "note": "pivot"}]
    return f, tc, ca, chain


def _text_section():
    s = _section(SectionType.TEXT, "Letter")
    s.content = "Thank you for the engagement."
    return s


def _docx_text(sections, findings, testcases, cleanup):
    from utils.reports.word.generator import DocxReportGenerator
    out = DocxReportGenerator(_engagement(), sections, findings, testcases, cleanup).generate()
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        return z.read("word/document.xml").decode("utf-8")


def _all_formats(sections, findings, testcases, cleanup, chain):
    pdf = "\n".join(pdf_pages_text(PagedReportGenerator(
        _engagement(), sections, findings, testcases, cleanup, chain_edges=chain).generate()))
    html = HTMLReportGenerator(_engagement(), sections, findings, testcases, cleanup,
                               chain_edges=chain).generate()
    md = MarkdownReportGenerator(_engagement(), sections, findings, testcases, cleanup).generate()
    return {"pdf": pdf, "html": html, "markdown": md,
            "docx": _docx_text(sections, findings, testcases, cleanup)}


def test_text_only_layout_delivers_no_finding_content():
    f, tc, ca, chain = _leaky_engagement()
    outputs = _all_formats([_text_section()], [f], [tc], [ca], chain)
    for fmt, text in outputs.items():
        assert "Thank you for the engagement" in text, fmt
        for leak in (SECRET_TITLE, SECRET_ASSET, "Recon sweep", "Implant"):
            assert leak not in text, (fmt, leak)
    # No overview or graph pages in the PDF either.
    for heading in ("Attack narrative", "EXPOSURE BY ASSET", "Findings Summary"):
        assert heading not in outputs["pdf"], heading
    doc = build_report_document(_engagement(), [_text_section()], [f], [tc], [ca])
    assert (doc.findings, doc.testcases, doc.cleanup) == ([], [], [])


def test_testcase_layout_does_not_name_findings_it_leaves_out():
    f, tc, ca, chain = _leaky_engagement()
    outputs = _all_formats([_section(SectionType.TESTCASES, "Tests")], [f], [tc], [ca], chain)
    for fmt, text in outputs.items():
        assert "Recon sweep" in text, fmt
        assert SECRET_TITLE not in text and SECRET_ASSET not in text, fmt
    assert "Attack narrative" not in outputs["pdf"]


def test_testcase_links_only_findings_in_the_report():
    """A Withdrawn (or deselected) finding isn't loaded, but the test case's
    relationship still holds it: its title must not come through."""
    shown = _finding("Shown finding", "HIGH")
    withdrawn = _finding(LINKED_TITLE, "HIGH", status="WITHDRAWN")
    tc = _tc("Spray", is_executed=True, findings=[shown, withdrawn])
    sections = [_section(SectionType.FINDINGS, "F"), _section(SectionType.TESTCASES, "T")]
    doc = build_report_document(_engagement(), sections, [shown], [tc])
    assert [(x.ref, x.title) for x in doc.testcases[0].findings] == [("F01", "Shown finding")]
    md = MarkdownReportGenerator(_engagement(), sections, [shown], [tc]).generate()
    assert LINKED_TITLE not in md


def test_findings_layout_still_has_overview_and_graph():
    from types import SimpleNamespace as NS
    f, tc, ca, chain = _leaky_engagement()

    def blk(kind, title):
        return NS(id=None, block_type=kind, section_type=None, title=title, content="", options=None,
                  content_ref_id=None, page_break_before=False, classification_level=None,
                  classification_suffix=None)
    sections = [blk("risk_overview", "Risk overview"), blk("attack_narrative", "Attack narrative"),
                blk("finding_details", "Findings"), blk("test_cases", "Tests")]
    pdf = "\n".join(pdf_pages_text(PagedReportGenerator(
        _engagement(), sections, [f], [tc], [ca], chain_edges=chain).generate()))
    assert SECRET_TITLE in pdf and "EXPOSURE BY ASSET" in pdf and "Attack narrative" in pdf


# ── R8: verdict wording ──────────────────────────────────────────────────────

def test_testcase_verdicts_read_from_the_clients_side():
    ok = _tc("Phish", is_executed=True, is_successful=True)
    blocked = _tc("Kerberoast", is_executed=True, is_successful=False)
    sections = [_section(SectionType.TESTCASES, "Tests")]
    doc = build_report_document(_engagement(), sections, [], [ok, blocked])
    assert {t.title: t.status_label for t in doc.testcases} == {
        "Phish": "Attack succeeded", "Kerberoast": "Attack blocked"}
    pdf = "\n".join(pdf_pages_text(PagedReportGenerator(_engagement(), sections, [], [ok, blocked]).generate()))
    assert "Attack succeeded" in pdf and "Attack blocked" in pdf
    assert "1 attack succeeded" in pdf and "1 blocked" in pdf
    assert "Pass" not in pdf and "passed" not in pdf


# ── R10: placeholder text ────────────────────────────────────────────────────

@pytest.mark.parametrize("text, found", [
    ("**[PLACEHOLDER: write the summary]**", True),
    ("\\[PLACEHOLDER: escaped by the editor]", True),
    ("_Replace this placeholder with a high-level overview_", True),          # the older seed
    ("## Scope\n_List in-scope assets and any\nexplicit exclusions._", True),  # the older seed
    ("_Summarise remediation priorities, recommended next steps, and more_", True),
    ("We replaced the placeholder credentials the client gave us.", False),
    ("- [x] Done\n- [ ] Retest", False),
    ("", False),
    (None, False),
])
def test_placeholder_detection(text, found):
    assert has_placeholder(text) is found


def test_seeded_layout_placeholders_are_detected():
    from seed_defaults import _DEFAULT_LAYOUT_SECTIONS
    texts = [s for s in _DEFAULT_LAYOUT_SECTIONS if s["section_type"] == "text"]
    assert texts and all(has_placeholder(s["content"]) for s in texts)


# ── Word starter: layout order ───────────────────────────────────────────────

def test_word_starter_follows_the_layout_order():
    intro, concl = _section(SectionType.TEXT, "Introduction"), _section(SectionType.TEXT, "Conclusion")
    xml = _docx_text([intro, _section(SectionType.FINDINGS, "Our Findings"),
                      _section(SectionType.TESTCASES, "Tests Run"), concl],
                     [_finding("Weak TLS", "LOW")], [_tc("Phish", is_executed=True, is_successful=False)], [])
    order = [xml.index(x) for x in ("Introduction", "Our Findings", "F01: Weak TLS", "Tests Run",
                                    "Attack blocked", "Conclusion")]
    assert order == sorted(order)


# ── API: pre-flight and the generation warning ───────────────────────────────

async def _api_setup(db_session, make_user, authenticate_as, *, text):
    from models.evidence import Evidence
    from models.finding import Finding, Severity as FindingSeverity
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, created_by=admin.id)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="L")
    db_session.add(layout)
    await db_session.flush()
    intro = ReportSection(report_layout_id=layout.id, section_type=SectionType.TEXT, title="Summary",
                          content=text, sort_order=0)
    db_session.add_all([intro, ReportSection(report_layout_id=layout.id, section_type=SectionType.FINDINGS,
                                             title="Findings", sort_order=1)])

    def finding(title, sev, status, description="", **kw):
        row = Finding(description=description, id=str(uuid.uuid4()), engagement_id=eng.id, title=title, severity=sev, status=status,
                      created_by=admin.id, **kw)
        db_session.add(row)
        return row
    bare = finding("Bare critical", FindingSeverity.CRITICAL, "OPEN")
    good = finding("Good high", FindingSeverity.HIGH, "VERIFIED", description="d", mitigations="m")
    finding("Gone", FindingSeverity.HIGH, "WITHDRAWN")
    other = finding("Low one", FindingSeverity.LOW, "OPEN", description="d", mitigations="m")
    await db_session.flush()
    db_session.add(Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, finding_id=good.id, filename="k",
                            file_path="k", original_filename="scan.txt", mime_type="text/plain", file_size=1,
                            include_in_report=True, created_by=admin.id))
    await db_session.flush()
    authenticate_as(admin)
    return eng, layout, intro, bare, other


async def test_preflight_counts_and_warnings(client, db_session, make_user, authenticate_as):
    eng, layout, intro, bare, other = await _api_setup(
        db_session, make_user, authenticate_as, text="**[PLACEHOLDER: summary]**")
    r = await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                      "finding_ids": [bare.id, other.id]})
    assert r.status_code == 200, r.text
    body = r.json()
    # "Good high" is not selected; "Gone" is Withdrawn.
    assert body["has_findings_section"] is True and body["included"] == 2
    assert [(x["status"], x["label"], x["count"]) for x in body["included_by_status"]] == [("OPEN", "Draft", 2)]
    assert [(x["status"], x["count"]) for x in body["excluded_by_status"]] == [("WITHDRAWN", 1)]
    assert body["excluded_by_selection"] == 1 and body["excluded_by_layout"] == 0
    kinds = [(w["kind"], w.get("finding_id") or w.get("section_id")) for w in body["warnings"]]
    assert ("placeholder", intro.id) in kinds
    assert ("no_evidence", bare.id) in kinds
    assert ("missing_fields", bare.id) in kinds
    assert all(fid != other.id for k, fid in kinds)        # Low, complete: nothing to say
    msg = next(w["message"] for w in body["warnings"] if w["kind"] == "missing_fields")
    assert msg == "F01 Bare critical: no description and no remediation."

    # Every finding selected: the Verified one is included and its evidence counts.
    r = await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout.id})
    body = r.json()
    assert body["included"] == 3 and body["excluded_by_selection"] == 0
    assert sorted((x["label"], x["count"]) for x in body["included_by_status"]) == [("Confirmed", 1), ("Draft", 2)]
    assert [w["finding_id"] for w in body["warnings"] if w["kind"] == "no_evidence"] == [bare.id]


async def test_generation_warns_about_placeholder_text(client, db_session, make_user, authenticate_as):
    eng, layout, *_ = await _api_setup(db_session, make_user, authenticate_as,
                                       text="_Replace this placeholder with a high-level overview._")
    for fmt in ("markdown", "html", "pdf"):
        r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                         "report_format": fmt})
        assert r.status_code == 200, (fmt, r.text)
        assert "Placeholder text is still in 1 section (Summary)" in r.headers.get("x-report-warning", ""), fmt


async def test_generation_without_placeholders_has_no_warning(client, db_session, make_user, authenticate_as):
    eng, layout, *_ = await _api_setup(db_session, make_user, authenticate_as, text="All done.")
    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                     "report_format": "markdown"})
    assert r.status_code == 200 and "x-report-warning" not in r.headers
    # The JSON export lists findings in the report's order, with the client-facing status.
    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                     "report_format": "json_zip", "include_evidence": False})
    assert r.status_code == 200, r.text
    import json
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        data = json.loads(z.read("engagement_export.json"))
    assert [(f["title"], f["status_label"]) for f in data["findings"]] == [
        ("Bare critical", "Open"), ("Good high", "Confirmed"), ("Low one", "Open")]
