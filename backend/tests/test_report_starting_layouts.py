"""Starting layouts and the counting rule (docs/report-engine-weasyprint.md
M9, section 9.7; user decision 2026-12-22).

- the counting rule: a layout with no finding block counts every finding
  picked (key facts, risk overview, counts.* variables) and prints nothing
  else about them, in every format; with a finding block counts follow its
  filters; pre-flight and issued numbers agree;
- the seven starting layouts: seeded once by slug, repaired without undoing
  an administrator's edits;
- ``kind: letter`` in the new PDF engine: a letterhead, no cover, no
  contents;
- the attestation test: the attestation letter, generated in every format
  from an engagement with findings, prints no finding title, asset,
  evidence file name, description or reference, and the right counts; the
  executive brief prints no Medium title.
"""
from __future__ import annotations

import io
import json
import re
import uuid

import pytest
from sqlalchemy import select

from tests.report_factories import _engagement, _evidence, _finding, _payload, _tc, pdf_pages_text


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _blk(kind, title="", content="", options=None):
    from types import SimpleNamespace
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=None, title=title, content=content,
                           options=options, content_ref_id=None, page_break_before=False,
                           classification_level=None, classification_suffix=None, sort_order=0)


def _eng():
    e = _engagement()
    e.engagement_type, e.status, e.start_date, e.end_date, e.last_report_number = "Red Team", "DONE", None, None, None
    return e


def _mixed():
    """Findings of every severity, with titles, assets and evidence."""
    from types import SimpleNamespace
    asset = SimpleNamespace(name="secret-asset.example", asset_type="HOST")
    return [
        _finding("Crit title", "CRITICAL", assets=[asset], evidence=[_evidence(original_filename="crit.pdf")]),
        _finding("High open", "HIGH"),
        _finding("High fixed", "HIGH", status="CLOSED"),
        _finding("Medium title", "MEDIUM", status="CLOSED"),
        _finding("Low title", "LOW"),
        _finding("Info title", "INFO"),
    ]


# ── the counting rule ───────────────────────────────────────────────────────

def test_a_layout_without_a_finding_block_counts_every_finding_and_holds_none():
    from utils.reports.content import build_report_document
    from utils.reports.word.context import serialize_report
    findings = _mixed()
    tc = _tc("Linked test", findings=[findings[0]])
    sections = [
        _blk("text", "Intro", "{{ counts.findings }} found, {{ counts.critical }} critical, {{ counts.high }} high, "
                              "{{ counts.remediated }} fixed, {{ counts.open }} open. "
                              f"See [F01](rw:finding/{findings[0].id})."),
        _blk("key_facts", "Facts"), _blk("risk_overview", "Overview"), _blk("attack_narrative", "Graph"),
        _blk("test_cases", "Tests"),
    ]
    doc = build_report_document(_eng(), sections, findings, [tc])
    assert doc.count_only and doc.findings == []
    assert doc.blocks[0].content.startswith("6 found, 1 critical, 2 high, 2 fixed, 4 open.")
    assert "\\[finding not in this report\\]" in doc.blocks[0].content        # mentions stay out
    assert doc.testcases[0].findings == []                                  # no linked titles
    assert doc.severity_counts == {"CRITICAL": 1, "HIGH": 2, "MEDIUM": 1, "LOW": 1, "INFO": 1}
    ctx = serialize_report(doc)
    assert ctx["findings"] == [] and ctx["counts"]["findings"] == 6 and ctx["counts"]["count_only"]
    assert ctx["counts"]["status_group"]["remediated"] == 2
    blob = json.dumps(ctx)
    for leak in ("Crit title", "Medium title", "secret-asset", "crit.pdf"):
        assert leak not in blob


def test_with_a_finding_block_counts_follow_its_filters():
    from utils.reports.content import build_report_document
    sections = [_blk("text", "Intro", "{{ counts.findings }} / {{ counts.medium }}"),
                _blk("findings_summary", "S", options={"severities": ["CRITICAL", "HIGH"]})]
    doc = build_report_document(_eng(), sections, _mixed(), [])
    assert not doc.count_only and len(doc.findings) == 3
    assert doc.blocks[0].content == "3 / 0"


def test_count_only_banner_covers_what_was_counted():
    from tests.report_factories import _profile
    from utils.reports.content import build_report_document
    findings = _mixed()
    findings[0].classification_level = "S"
    doc = build_report_document(_engagement(default="U"), [_blk("key_facts", "F")], findings, [],
                                marking_profile=_profile())
    assert doc.banner and doc.banner.level == "S"
    # A counts variable in a text block prints counts too.
    doc = build_report_document(_engagement(default="U"), [_blk("text", "T", content="{{ counts.critical }}")],
                                findings, [], marking_profile=_profile())
    assert doc.banner.level == "S"
    # A layout that prints no count keeps the engagement default (gate R7).
    doc = build_report_document(_engagement(default="U"), [_blk("text", "T", content="Hello")], findings, [],
                                marking_profile=_profile())
    assert doc.banner.level == "U"


def test_paged_count_only_overview_and_key_facts(tmp_path):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html
    sections = [_blk("key_facts", "Facts", options={"facts": [
        {"figure": "critical"}, {"figure": "high"}, {"figure": "remediated"}, {"figure": "findings"}]}),
        _blk("risk_overview", "Overview")]
    gen = PagedReportGenerator(_eng(), sections, _mixed(), [])
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    html, view = build_html(job, checked, dropped, str(tmp_path))
    facts = next(b for b in view["blocks"] if b["kind"] == "key_facts")
    assert [t["value"] for t in facts["tiles"]] == ["1", "2", "2", "6"]
    ov = next(b for b in view["blocks"] if b["kind"] == "overview")
    assert ov["rating"] == "Critical" and ov["exposure"] is None
    assert [t["label"] for t in ov["tiles"]] == ["Findings", "Test cases", "Fixed"]
    for leak in ("Crit title", "secret-asset", "crit.pdf"):
        assert leak not in html


def test_classic_pdf_and_html_count_only_overview():
    from utils.reports.html_report import HTMLReportGenerator
    from utils.reports.pdf.generator import PDFReportGenerator
    sections = [_blk("text", "Intro", "Body"), _blk("risk_overview", "Overview")]
    text = " ".join(pdf_pages_text(PDFReportGenerator(_eng(), sections, _mixed(), []).generate()))
    assert "RISK OVERVIEW" in text and "6 findings rated" in text and "Crit title" not in text
    assert "secret-asset" not in text
    data = _payload(HTMLReportGenerator(_eng(), sections, _mixed(), []).generate())
    assert data["findings"] == [] and sum(r["n"] for r in data["tally"]) == 6
    assert {r["sev"] for r in data["tally"]} == {"critical", "high", "medium", "low", "info"}
    assert set(data["tally"][0]) == {"sev", "st", "lv", "n"}
    assert "Crit title" not in json.dumps(data)


# ── letters ─────────────────────────────────────────────────────────────────

def test_a_letter_has_a_letterhead_and_no_cover_or_contents(tmp_path):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html, stylesheet
    sections = [_blk("cover", "Cover"), _blk("contents", "Contents"), _blk("text", "Subject", "Dear reader.")]
    gen = PagedReportGenerator(_eng(), sections, [], [], block_inputs={"layout_settings": {"kind": "letter"}})
    gen.doc.use_report_identity("RT-9", "1.0")
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    html, view = build_html(job, checked, dropped, str(tmp_path))
    assert view["letter"] and [b["kind"] for b in view["blocks"]] == ["text"]
    assert 'class="rw-letterhead"' in html and 'class="rw-doc rw-letter"' in html
    assert "RT-9 · v1.0" in html and "ACME" in html and 'class="rw-cover' not in html
    assert "@page :first" in stylesheet(view)
    # A report is unchanged.
    gen = PagedReportGenerator(_eng(), sections, [], [])
    job = build_job(gen, str(tmp_path / "r"))
    html, view = build_html(job, {}, {}, None)
    assert not view["letter"] and 'class="rw-letterhead"' not in html and "@page :first" not in stylesheet(view)


# ── seeding and repair ──────────────────────────────────────────────────────

async def _seed(db):
    from seed_defaults import add_report_content_items
    from utils.reports.starting_layouts import ensure_starting_layouts
    await add_report_content_items(db)
    return await ensure_starting_layouts(db)


async def _templates(db):
    from sqlalchemy.orm import selectinload
    from models.report_layout_template import ReportLayoutTemplate
    from utils.reports.starting_layouts import SLUGS
    rows = (await db.execute(select(ReportLayoutTemplate).where(ReportLayoutTemplate.slug.in_(SLUGS))
                             .options(selectinload(ReportLayoutTemplate.sections))
                             .execution_options(populate_existing=True))).scalars().all()
    return {t.slug: t for t in rows}


def _kinds(t):
    return [s.block_type for s in sorted(t.sections, key=lambda s: s.sort_order)]


async def test_the_seven_are_seeded_once_with_their_blocks(db_session):
    from models.configurable_type import ConfigurableType
    db_session.add(ConfigurableType(category="engagement", name="External Pentest", color="#000000"))
    await db_session.flush()
    first = await _seed(db_session)
    assert len(first.created) == 7
    again = await _seed(db_session)
    assert not again                                                   # idempotent
    t = await _templates(db_session)
    assert all(x.is_system for x in t.values())
    assert _kinds(t["external-pentest"]) == [
        "cover", "contents", "text", "key_facts", "risk_overview", "findings_summary", "text", "scope_assets",
        "finding_details", "severity_definitions", "document_control"]
    assert _kinds(t["internal-pentest"]) == [
        "cover", "contents", "text", "key_facts", "risk_overview", "findings_summary", "attack_narrative",
        "fix_priorities", "text", "scope_assets", "finding_details", "severity_definitions", "test_cases",
        "document_control"]
    assert _kinds(t["web-application"]) == [
        "cover", "contents", "text", "risk_overview", "findings_summary", "scope_assets", "text",
        "finding_details", "severity_definitions"]
    # Phase 4 kinds (M10): detection results, ATT&CK coverage, retest results.
    assert _kinds(t["red-team"]) == [
        "cover", "contents", "text", "key_facts", "attack_narrative", "fix_priorities", "detection_results",
        "attack_coverage", "findings_summary", "finding_details", "test_cases", "cleanup", "document_control"]
    narrative = next(s for s in t["red-team"].sections if s.block_type == "attack_narrative")
    assert narrative.options == {"mode": "both"}
    assert _kinds(t["retest-letter"]) == ["text", "retest_results", "findings_summary", "text"]
    assert _kinds(t["executive-brief"]) == ["cover", "text", "key_facts", "risk_overview", "findings_summary", "text"]
    assert _kinds(t["attestation-letter"]) == ["text", "key_facts", "key_facts", "text"]
    # No finding block can reach the attestation letter.
    from utils.reports.blocks import FINDING_BLOCKS, get
    assert not any(k in FINDING_BLOCKS or "findings" in get(k).needs and k not in ("key_facts",)
                   for k in _kinds(t["attestation-letter"]))
    assert t["attestation-letter"].settings == {"kind": "letter"} and t["retest-letter"].settings["kind"] == "letter"
    assert t["external-pentest"].engagement_types == ["External Penetration Test", "External Pentest"]
    assert t["red-team"].engagement_types == ["Red Team", "Purple Team"]
    assert t["executive-brief"].engagement_types == [] and t["attestation-letter"].engagement_types == []
    # Library links: the method text prints the methodology item.
    from models.report_content_item import ReportContentItem
    method = (await db_session.execute(select(ReportContentItem).where(ReportContentItem.slug == "methodology"))
              ).scalar_one()
    linked = [s for s in t["web-application"].sections if s.content_ref_id]
    assert len(linked) == 1 and linked[0].content_ref_id == method.id and linked[0].content == ""
    # Every stored option set is valid for its block.
    from utils.reports.blocks import validate_options
    for tpl in t.values():
        for s in tpl.sections:
            validate_options(s.block_type, s.options)
    brief = next(s for s in t["executive-brief"].sections if s.block_type == "findings_summary")
    assert brief.options["severities"] == ["CRITICAL", "HIGH"] and "page" not in brief.options["columns"]


async def test_repair_adds_what_is_new_and_undoes_no_edit(db_session, monkeypatch):
    from models.report_layout_template import ReportLayoutTemplateSection
    from utils.reports import starting_layouts as sl
    await _seed(db_session)
    t = await _templates(db_session)
    ext = t["external-pentest"]
    rows = sorted(ext.sections, key=lambda s: s.sort_order)
    # An administrator removes the key facts, edits the summary, adds a block
    # of their own, empties the engagement types, drops the letter kind.
    await db_session.delete(next(r for r in rows if r.block_type == "key_facts"))
    summary = next(r for r in rows if r.block_type == "text" and r.title == "Executive summary")
    summary.content, summary.title = "Our own words", "Management summary"
    db_session.add(ReportLayoutTemplateSection(id=str(uuid.uuid4()), template_id=ext.id, block_type="team",
                                               title="Our team", sort_order=99))
    ext.engagement_types = []
    t["attestation-letter"].settings = {"number_headings": True}
    # A block another version wrote, with a kind this one doesn't know.
    odd = next(r for r in rows if r.block_type == "scope_assets")
    odd.block_type = "scope_assets_v9"
    await db_session.flush()

    # A release adds a block to the layout (here: a cleanup block after the
    # findings summary).
    extra = sl.SeedBlock("cleanup_new", "cleanup", "Cleanup")
    layouts = tuple(
        sl.SeedLayout(x.slug, x.name, x.description,
                      tuple(b for blk in x.blocks for b in ((blk, extra) if blk.key == "findings_summary" else (blk,))),
                      x.settings, x.engagement_types, x.type_words) if x.slug == "external-pentest" else x
        for x in sl.STARTING_LAYOUTS)
    monkeypatch.setattr(sl, "STARTING_LAYOUTS", layouts)
    result = await sl.ensure_starting_layouts(db_session)
    assert result.added_blocks == ["external-pentest/cleanup_new"] and not result.created
    t = await _templates(db_session)
    ext = t["external-pentest"]
    kinds = _kinds(ext)
    assert "key_facts" not in kinds                                   # removed stays removed
    assert kinds.index("cleanup") == kinds.index("findings_summary") + 1
    assert kinds[-1] == "team"                                         # theirs kept
    assert any(s.title == "Management summary" and s.content == "Our own words" for s in ext.sections)
    assert "scope_assets" in kinds                                     # type fixed back by title
    assert ext.engagement_types == []                                  # an emptied list is a choice
    assert t["attestation-letter"].settings == {"kind": "letter", "number_headings": True}
    assert [s.sort_order for s in sorted(ext.sections, key=lambda s: s.sort_order)] == list(range(len(kinds)))
    # And once more: nothing to do.
    assert not await sl.ensure_starting_layouts(db_session)


async def _as_seeded_before_m10(db):
    """The red team and retest letter templates as an install seeded by M9
    left them: no phase 4 blocks (their kinds didn't exist, so the ledger
    never recorded them), the narrative stored as the graph."""
    from utils.seed_ledger import SeedLedger
    from models.report_layout_template import ReportLayoutTemplate
    from utils.reports.starting_layouts import LEDGER_KIND
    t = await _templates(db)
    for slug in ("red-team", "retest-letter"):
        for s in list(t[slug].sections):
            if s.block_type in ("detection_results", "attack_coverage", "retest_results"):
                await db.delete(s)
            elif s.block_type == "attack_narrative":
                s.options = {"mode": "graph"}
    ledger = await SeedLedger.open(db, LEDGER_KIND, ReportLayoutTemplate)
    ledger._seen -= {"red-team/detection_results", "red-team/attack_coverage", "retest-letter/retest_results",
                     "red-team/attack_narrative@mode=both"}
    await ledger.save()
    await db.flush()
    for slug in ("red-team", "retest-letter"):
        rows = sorted((await _templates(db))[slug].sections, key=lambda s: s.sort_order)
        for i, r in enumerate(rows):
            r.sort_order = i
    await db.flush()


async def test_an_install_seeded_before_m10_gains_the_phase_4_blocks_once(db_session):
    from utils.reports import starting_layouts as sl
    assert sl.DEFERRED == {}
    await _seed(db_session)
    await _as_seeded_before_m10(db_session)
    kinds = _kinds((await _templates(db_session))["red-team"])
    assert "detection_results" not in kinds and "attack_coverage" not in kinds
    result = await sl.ensure_starting_layouts(db_session)
    assert result.added_blocks == ["red-team/detection_results", "red-team/attack_coverage",
                                   "retest-letter/retest_results"]
    assert result.upgraded_options == ["red-team/attack_narrative@mode=both"]
    t = await _templates(db_session)
    kinds = _kinds(t["red-team"])
    assert kinds[kinds.index("attack_narrative") + 1:kinds.index("attack_narrative") + 4] == [
        "fix_priorities", "detection_results", "attack_coverage"]
    assert _kinds(t["retest-letter"]) == ["text", "retest_results", "findings_summary", "text"]
    assert next(s for s in t["red-team"].sections if s.block_type == "attack_narrative").options == {"mode": "both"}
    # Twice is a no-op; an administrator who removes one doesn't get it back.
    assert not await sl.ensure_starting_layouts(db_session)
    await db_session.delete(next(s for s in t["red-team"].sections if s.block_type == "attack_coverage"))
    await db_session.flush()
    assert not await sl.ensure_starting_layouts(db_session)
    assert "attack_coverage" not in _kinds((await _templates(db_session))["red-team"])


async def test_an_edited_narrative_mode_is_not_upgraded(db_session):
    from utils.reports import starting_layouts as sl
    await _seed(db_session)
    await _as_seeded_before_m10(db_session)
    narrative = next(s for s in (await _templates(db_session))["red-team"].sections
                     if s.block_type == "attack_narrative")
    narrative.options = {"mode": "graph", "show_title": False}
    await db_session.flush()
    result = await sl.ensure_starting_layouts(db_session)
    assert result.upgraded_options == []
    narrative = next(s for s in (await _templates(db_session))["red-team"].sections
                     if s.block_type == "attack_narrative")
    assert narrative.options == {"mode": "graph", "show_title": False}


async def test_system_templates_cannot_be_deleted_and_import_carries_settings(client, db_session, make_user,
                                                                             authenticate_as):
    from tests.factories import _make_engagement
    await _seed(db_session)
    t = await _templates(db_session)
    admin = await make_user(role="admin", username=f"m9_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    r = await client.delete(f"/report-layout-templates/{t['attestation-letter'].id}")
    assert r.status_code in (400, 409), r.text
    eng = await _make_engagement(db_session, created_by=admin.id)
    r = await client.post(f"/engagements/{eng.id}/report-layouts/from-template/{t['attestation-letter'].id}")
    assert r.status_code == 201, r.text
    assert r.json()["settings"]["kind"] == "letter"
    r = await client.get("/report-layout-templates")
    listed = {x["slug"]: x for x in r.json() if x["slug"]}
    assert set(listed) == set(t) and listed["red-team"]["engagement_types"] == ["Red Team", "Purple Team"]


# ── the attestation test ────────────────────────────────────────────────────

async def _fixture(db):
    """An engagement with findings of every severity, each with a title,
    description, steps, fix and references of its own, an asset and two
    pieces of evidence; one Withdrawn (never counted)."""
    from datetime import datetime
    from models.asset import Asset
    from models.associations import FindingAsset
    from models.evidence import Evidence
    from models.finding import Severity
    from tests.factories import _make_engagement, _make_finding
    eng = await _make_engagement(db, name="ZQ Engagement", client_name="Acme Holdings",
                                 engagement_type="External Pentest",
                                 start_date=datetime(2026, 11, 2), end_date=datetime(2026, 11, 13))
    plan = [("crit", Severity.CRITICAL, "OPEN"), ("high open", Severity.HIGH, "VERIFIED"),
            ("high fixed", Severity.HIGH, "CLOSED"), ("medium", Severity.MEDIUM, "CLOSED"),
            ("low one", Severity.LOW, "OPEN"), ("low two", Severity.LOW, "REMEDIATED"),
            ("info", Severity.INFO, "OPEN"), ("withdrawn", Severity.HIGH, "WITHDRAWN")]
    leaks = []
    for i, (name, sev, status) in enumerate(plan):
        tag = name.replace(" ", "")
        f = await _make_finding(db, eng, title=f"ZQ {name} title", severity=sev, status=status,
                                description=f"ZQdesc{tag} the description", impact=f"ZQimpact{tag}",
                                steps_to_reproduce=f"ZQsteps{tag}", mitigations=f"ZQfix{tag}",
                                technical_details=f"ZQtech{tag}", references=f"https://zq{tag}.example/ref",
                                cvss_score=9.0 - i)
        asset = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name=f"zqasset{tag}.example", asset_type="HOST",
                      identifier=f"10.9.9.{i + 1}")
        db.add(asset)
        await db.flush()
        db.add(FindingAsset(finding_id=f.id, asset_id=asset.id))
        for ext, mime in (("png", "image/png"), ("txt", "text/plain")):
            db.add(Evidence(id=str(uuid.uuid4()), finding_id=f.id, engagement_id=eng.id, filename=f"k/{tag}.{ext}",
                            original_filename=f"zqevidence{tag}.{ext}", file_path=f"k/{tag}.{ext}", file_size=10,
                            mime_type=mime, description=f"ZQcaption{tag}", include_in_report=True))
        leaks += [f"ZQ {name} title", f"ZQdesc{tag}", f"ZQimpact{tag}", f"ZQsteps{tag}", f"ZQfix{tag}",
                  f"ZQtech{tag}", f"zq{tag}.example", f"zqasset{tag}", "10.9.9.", f"zqevidence{tag}", f"ZQcaption{tag}"]
    await db.flush()
    return eng, leaks


def _text_of(fmt: str, content: bytes) -> str:
    if fmt in ("pdf", "pdf_classic"):
        return " ".join(pdf_pages_text(content))
    if fmt == "docx":
        from docx import Document
        d = Document(io.BytesIO(content))
        parts = [p.text for p in d.paragraphs]
        parts += [c.text for t in d.tables for row in t.rows for c in row.cells]
        return "\n".join(parts)
    if fmt == "xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(content))
        return "\n".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row
                         if c.value is not None)
    return content.decode("utf-8")


_FORMATS = [("pdf", {"report_format": "pdf", "pdf_engine": "weasyprint"}),
            ("pdf_classic", {"report_format": "pdf", "pdf_engine": "reportlab"}),
            ("docx", {"report_format": "docx"}), ("html", {"report_format": "html"}),
            ("markdown", {"report_format": "markdown"}), ("xlsx", {"report_format": "xlsx"})]


async def _layout_from(client, db, eng, slug):
    t = (await _templates(db))[slug]
    r = await client.post(f"/engagements/{eng.id}/report-layouts/from-template/{t.id}")
    assert r.status_code == 201, r.text
    return r.json()


async def test_attestation_letter_prints_counts_and_nothing_about_a_finding(client, db_session, make_user,
                                                                          authenticate_as, monkeypatch):
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    await _seed(db_session)
    admin = await make_user(role="admin", username=f"m9_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng, leaks = await _fixture(db_session)
    layout = await _layout_from(client, db_session, eng, "attestation-letter")
    body = {"engagement_id": eng.id, "layout_id": layout["id"], "reference": "ATT-1", "version": "1.0"}

    # Pre-flight: nothing included, seven counted (the Withdrawn one never).
    r = await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout["id"]})
    pf = r.json()
    assert pf["has_findings_section"] is False and pf["included"] == 0 and pf["counted"] == 7
    assert pf["excluded_by_layout"] == 0 and pf["numbers_new"] == 0
    assert sum(x["count"] for x in pf["excluded_by_status"]) == 1

    statement = ("The assessment identified 7 findings: 1 critical, 2 high, 1 medium, 2 low and 1 informational. "
                 "Of these, 2 are recorded as remediated.")
    for fmt, extra in _FORMATS:
        r = await client.post("/reports/generate", json={**body, **extra})
        if fmt == "xlsx":
            # The findings spreadsheet of a layout that lists none: refused.
            assert r.status_code == 400 and "no Findings section" in r.json()["detail"]
            continue
        assert r.status_code == 200, (fmt, r.text)
        text = _text_of(fmt, r.content)
        found = [s for s in leaks if s.lower() in text.lower()]
        assert not found, (fmt, found)
        flat = " ".join(text.replace("\\", "").split())
        if fmt == "html":
            flat = " ".join(json.dumps(_payload(r.content.decode()), ensure_ascii=False).replace("\\n", " ").split())
        assert statement in flat, (fmt, flat[:3000])
        if fmt == "pdf":
            # Key facts print in the new engine: the four severities, then
            # informational, total and fixed.
            squeezed = re.sub(r"\s+", "", text)
            assert "1CRITICAL2HIGH1MEDIUM2LOW" in squeezed and "1INFORMATIONAL7TOTALFINDINGS2FIXED" in squeezed
            assert "ATT-1" in text and "Acme Holdings" in text

    # Issuing it would fix no number: it prints none.
    from schemas.report import ReportConfiguration
    from utils.report_issue import report_finding_numbers
    cfg = ReportConfiguration(engagement_id=eng.id, layout_id=layout["id"], report_format="pdf")
    assert await report_finding_numbers(db_session, eng, cfg) == {}


async def test_executive_brief_prints_no_medium_finding(client, db_session, make_user, authenticate_as,
                                                         monkeypatch):
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    await _seed(db_session)
    admin = await make_user(role="admin", username=f"m9_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng, _ = await _fixture(db_session)
    layout = await _layout_from(client, db_session, eng, "executive-brief")
    body = {"engagement_id": eng.id, "layout_id": layout["id"]}
    absent = ["ZQ medium title", "ZQ low one title", "ZQ low two title", "ZQ info title", "ZQ withdrawn title",
              "ZQdesc", "zqevidence"]
    for fmt, extra in _FORMATS:
        r = await client.post("/reports/generate", json={**body, **extra})
        assert r.status_code == 200, (fmt, r.text)
        text = _text_of(fmt, r.content)
        found = [s for s in absent if s.lower() in text.lower()]
        assert not found, (fmt, found)
        if fmt in ("pdf", "pdf_classic", "docx", "markdown", "xlsx"):
            assert "ZQ crit title" in text and "ZQ high fixed title" in text, fmt
        if fmt == "html":
            titles = {f["title"] for f in _payload(r.content.decode())["findings"]}
            assert titles == {"ZQ crit title", "ZQ high open title", "ZQ high fixed title"}
    # The brief's counts follow its findings block: Critical and High only.
    r = await client.post("/reports/preflight", json=body)
    assert r.json()["included"] == 3 and r.json()["counted"] == 0


async def test_an_install_seeded_before_2_8_gains_fix_priorities_and_the_brief_cover_title_once(db_session):
    """The fixes block after the attack narrative (internal pentest, red
    team) and the executive brief's cover title come by repair; a cover
    title cleared by an administrator (stored as null) stays cleared."""
    from models.report_layout_template import ReportLayoutTemplate
    from utils.reports import starting_layouts as sl
    from utils.seed_ledger import SeedLedger
    await _seed(db_session)
    t = await _templates(db_session)
    assert t["executive-brief"].settings == {"cover_title": "Executive brief"}
    for slug in ("internal-pentest", "red-team"):
        for row in list(t[slug].sections):
            if row.block_type == "fix_priorities":
                await db_session.delete(row)
    t["executive-brief"].settings = None
    ledger = await SeedLedger.open(db_session, sl.LEDGER_KIND, ReportLayoutTemplate)
    ledger._seen -= {"internal-pentest/fix_priorities", "red-team/fix_priorities"}
    await ledger.save()
    await db_session.flush()
    result = await sl.ensure_starting_layouts(db_session)
    assert result.added_blocks == ["internal-pentest/fix_priorities", "red-team/fix_priorities"]
    t = await _templates(db_session)
    for slug in ("internal-pentest", "red-team"):
        kinds = _kinds(t[slug])
        assert kinds[kinds.index("attack_narrative") + 1] == "fix_priorities", slug
        fix = next(s for s in t[slug].sections if s.block_type == "fix_priorities")
        assert fix.options == {"hide_when_empty": True} and fix.title == "Fixes that break the attack paths"
    assert t["executive-brief"].settings == {"cover_title": "Executive brief"}
    assert not await sl.ensure_starting_layouts(db_session)
    t["executive-brief"].settings = {"kind": "report", "number_headings": False, "default_theme_id": None,
                                     "cover_title": None, "cover_subtitle": None}
    await db_session.flush()
    assert not await sl.ensure_starting_layouts(db_session)
    assert (await _templates(db_session))["executive-brief"].settings["cover_title"] is None
