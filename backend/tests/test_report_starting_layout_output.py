"""Fixes from the review of the 2.8.0 report work (2.9).

- B2: finding details laid out one per page: the first finding follows the
  block's heading on its page (the heading never sits alone); the others
  each start a page;
- B3: every starting layout names its own cover title (the theme's "Red
  Team Assessment Report" printed on a pentest report and on both letters);
  a seeded template gets it once by repair, only while its title is unset;
- B5: the risk overview and key facts show test case figures only when the
  report holds test cases; the risk overview follows its page break instead
  of always starting a page; the executive brief is two pages;
- B6: the seed texts' counts read right for any number ("1 were detected"),
  and a seeded text still exactly as seeded gets the new wording once;
- B7: an unknown or empty variable prints as nothing in the generated
  document, in every format; the author's block preview keeps it as typed.

B4 (the retest letter with no issued report) is in test_report_blocks_m10.py.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from tests.report_factories import _engagement, _finding, _payload, _tc, pdf_pages_text


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _blk(kind, title="", content="", options=None, page_break=False):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=None, title=title, content=content,
                           options=options, content_ref_id=None, page_break_before=page_break,
                           classification_level=None, classification_suffix=None, sort_order=0)


def _eng():
    e = _engagement()
    e.name, e.client_name = "Northgate 2026", "Northgate Logistics"
    e.engagement_type, e.status, e.last_report_number = "INTERNAL_PENTEST", "DONE", None
    e.start_date, e.end_date = date(2026, 3, 2), date(2026, 3, 20)
    return e


def _findings():
    long = "The issue was found during testing. " * 6
    return [
        _finding("AD CS template allows domain escalation", "CRITICAL", cvss_score=9.9, description=long,
                 impact=long, mitigations="Remove the enrolment right."),
        _finding("Kerberoastable service account", "HIGH", cvss_score=8.8, description=long, impact=long),
        _finding("SMB signing not required", "MEDIUM", cvss_score=5.9, description=long),
        _finding("Verbose server banner", "INFO", description="Version in the banner."),
    ]


def _seed_sections(slug):
    """A starting layout's blocks as section stand-ins, as the seed stores them."""
    from utils.reports.starting_layouts import _row_fields, by_slug
    return [SimpleNamespace(id=str(uuid.uuid4()), sort_order=i, classification_level=None,
                            classification_suffix=None, **_row_fields(sb, {}))
            for i, sb in enumerate(by_slug(slug).blocks)]


def _view(tmp_path, sections, findings=(), testcases=(), **kw):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html
    gen = PagedReportGenerator(_eng(), sections, list(findings), list(testcases), [], **kw)
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    return build_html(job, checked, dropped, str(tmp_path))


def _pages(sections, findings=(), testcases=(), **kw):
    from utils.reports.paged import PagedReportGenerator
    gen = PagedReportGenerator(_eng(), sections, list(findings), list(testcases), [], **kw)
    gen.doc.use_report_identity("NG-1", "1.0")
    return pdf_pages_text(gen.generate())


# ── B2: the first finding follows its heading ──────────────────────────────

def test_the_first_finding_follows_the_details_heading(tmp_path):
    details = _blk("finding_details", "Findings in detail", options={"layout": "page_each", "compact_from": None},
                   page_break=True)
    html, _ = _view(tmp_path, [_blk("text", "Intro", "Hello."), details], _findings())
    heads = re.findall(r'<section class="rw-finding([^"]*)"', html)
    assert len(heads) == 4
    assert "rw-lead" in heads[0] and not any("rw-lead" in h for h in heads[1:])
    # No heading of its own (it continues the summary): no lead, the first
    # finding starts its page as before.
    cont = _blk("finding_details", "Findings", options={"layout": "page_each", "show_title": False})
    html, _ = _view(tmp_path / "c", [_blk("text", "Intro", "Hello."), cont], _findings())
    assert not any("rw-lead" in h for h in re.findall(r'<section class="rw-finding([^"]*)"', html))


def test_internal_pentest_heading_and_first_finding_share_a_page():
    pages = _pages(_seed_sections("internal-pentest"), _findings(), [_tc("Kerberoasting")])
    at = [i for i, p in enumerate(pages) if p.startswith("Findings in detail")]
    assert len(at) == 1, [p[:60] for p in pages]
    page = pages[at[0]]
    assert "AD CS template allows domain escalation" in page and "CRITICALITY" in page
    # Later findings above the compact threshold still start pages of their own.
    assert any(p.startswith("F02 Kerberoastable service account") for p in pages)


# ── B3: cover titles per starting layout ───────────────────────────────────

_TITLES = {
    "external-pentest": "External Penetration Test Report",
    "internal-pentest": "Internal Penetration Test Report",
    "web-application": "Web Application Security Assessment",
    "red-team": "Red Team Assessment Report",
    "retest-letter": "Retest Letter",
    "executive-brief": "Executive brief",
    "attestation-letter": "Attestation Letter",
}


def test_every_starting_layout_names_its_cover_title():
    from utils.reports.content import build_report_document
    from utils.reports.starting_layouts import STARTING_LAYOUTS
    assert {x.slug: x.settings.get("cover_title") for x in STARTING_LAYOUTS} == _TITLES
    theme = SimpleNamespace(cover_title="Red Team Assessment Report", cover_subtitle=None, report_reference=None,
                            report_version=None)
    for layout in STARTING_LAYOUTS:
        doc = build_report_document(_eng(), _seed_sections(layout.slug), _findings(), [], theme=theme,
                                    layout_settings=dict(layout.settings))
        assert doc.title == _TITLES[layout.slug], layout.slug


def test_the_cover_and_pdf_title_follow_the_layout():
    import io as _io
    from pypdf import PdfReader
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.starting_layouts import by_slug
    gen = PagedReportGenerator(_eng(), _seed_sections("external-pentest"), _findings()[:1], [], [],
                               block_inputs={"layout_settings": dict(by_slug("external-pentest").settings)})
    pdf = gen.generate()
    assert "External Penetration Test Report" in pdf_pages_text(pdf)[0]
    meta = PdfReader(_io.BytesIO(pdf)).metadata
    assert meta.title.endswith("External Penetration Test Report")
    assert meta.subject.startswith("External Penetration Test Report")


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


async def _forget(db, keys):
    from models.report_layout_template import ReportLayoutTemplate
    from utils.reports.starting_layouts import LEDGER_KIND
    from utils.seed_ledger import SeedLedger
    ledger = await SeedLedger.open(db, LEDGER_KIND, ReportLayoutTemplate)
    ledger._seen -= set(keys)
    await ledger.save()
    await db.flush()


async def test_a_seeded_template_gains_its_cover_title_once_and_keeps_an_edited_one(db_session):
    from utils.reports import starting_layouts as sl
    await _seed(db_session)
    t = await _templates(db_session)
    assert {slug: (x.settings or {}).get("cover_title") for slug, x in t.items()} == _TITLES
    # As 2.8 seeded them: no title (never saved, or saved in the editor with
    # the field blank), except one an administrator titled.
    t["external-pentest"].settings = None
    t["internal-pentest"].settings = {"kind": "report", "number_headings": False, "default_theme_id": None,
                                      "cover_title": None, "cover_subtitle": None}
    t["red-team"].settings = {"cover_title": "Adversary Simulation"}
    t["retest-letter"].settings = {"kind": "letter"}
    await _forget(db_session, [f"{s}@settings.cover_title" for s in
                               ("external-pentest", "internal-pentest", "red-team", "retest-letter")])
    result = await sl.ensure_starting_layouts(db_session)
    assert sorted(result.settings_added) == ["external-pentest@cover_title", "internal-pentest@cover_title",
                                             "retest-letter@cover_title"]
    t = await _templates(db_session)
    assert t["external-pentest"].settings == {"cover_title": "External Penetration Test Report"}
    assert t["internal-pentest"].settings["cover_title"] == "Internal Penetration Test Report"
    assert t["internal-pentest"].settings["kind"] == "report"
    assert t["red-team"].settings == {"cover_title": "Adversary Simulation"}          # theirs kept
    assert t["retest-letter"].settings == {"kind": "letter", "cover_title": "Retest Letter"}
    # Once: an administrator who then clears it keeps it cleared.
    t["external-pentest"].settings = {"cover_title": None}
    await db_session.flush()
    assert not await sl.ensure_starting_layouts(db_session)
    assert (await _templates(db_session))["external-pentest"].settings == {"cover_title": None}


async def test_a_layout_already_imported_is_a_copy_the_repair_never_touches(client, db_session, make_user,
                                                                          authenticate_as):
    from models.report_layout import ReportLayout
    from tests.factories import _make_engagement
    from utils.reports import starting_layouts as sl
    await _seed(db_session)
    t = await _templates(db_session)
    t["external-pentest"].settings = None
    await db_session.flush()
    admin = await make_user(role="admin", username=f"rv_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng = await _make_engagement(db_session, created_by=admin.id)
    r = await client.post(f"/engagements/{eng.id}/report-layouts/from-template/{t['external-pentest'].id}")
    assert r.status_code == 201, r.text
    await _forget(db_session, ["external-pentest@settings.cover_title"])
    await sl.ensure_starting_layouts(db_session)
    layout = await db_session.get(ReportLayout, r.json()["id"])
    assert layout.settings is None          # the copy prints the theme's title, as before


# ── B4 is in test_report_blocks_m10.py ─────────────────────────────────────
# ── B5: test case figures, the overview's page break, the brief ────────────

def test_no_test_case_figures_without_a_block_that_brings_test_cases_in(tmp_path):
    tcs = [_tc("Kerberoasting", is_executed=True, is_successful=True)]
    facts = _blk("key_facts", "Facts", options={"facts": [{"figure": "findings"}, {"figure": "testcases"},
                                                          {"figure": "attacks_succeeded"}, {"figure": "open"}]})
    sections = [facts, _blk("risk_overview", "Overview"), _blk("finding_details", "Details")]
    _, view = _view(tmp_path, sections, _findings(), tcs)
    ov = next(b for b in view["blocks"] if b["kind"] == "overview")
    assert "testcases" not in [x["key"] for x in ov["tiles"]]
    fk = next(b for b in view["blocks"] if b["kind"] == "key_facts")
    assert [x["label"] for x in fk["tiles"]] == ["Findings", "Open"]
    # With a test cases block the figures are there, and count.
    _, view = _view(tmp_path / "t", sections + [_blk("test_cases", "Tests")], _findings(), tcs)
    ov = next(b for b in view["blocks"] if b["kind"] == "overview")
    assert {x["key"]: x["value"] for x in ov["tiles"]}["testcases"] == "1"
    fk = next(b for b in view["blocks"] if b["kind"] == "key_facts")
    assert [x["value"] for x in fk["tiles"]] == ["4", "1", "1", "4"]


def test_the_risk_overview_follows_its_page_break(tmp_path):
    for brk in (False, True):
        html, _ = _view(tmp_path / str(brk), [_blk("text", "Intro", "Hi."),
                                              _blk("risk_overview", "Overview", page_break=brk)], _findings())
        cls = re.search(r'<section class="(rw-block rw-block-overview[^"]*)"', html).group(1)
        assert ("rw-break" in cls.split()) is brk


def test_the_executive_brief_is_two_pages():
    from utils.reports.starting_layouts import by_slug
    pages = _pages(_seed_sections("executive-brief"), _findings(), [],
                   block_inputs={"layout_settings": dict(by_slug("executive-brief").settings)})
    assert len(pages) == 2, [p[:80] for p in pages]
    text = " ".join(pages)
    assert "The answer" in text and "Next steps" in text and "TEST CASES" not in text
    assert "SMB signing" not in text                     # Critical and High only


# ── B6: counts that read right for any number ──────────────────────────────

def _resolve(content, findings, testcases, extra_blocks=()):
    from utils.reports.content import build_report_document
    sections = [_blk("text", "Summary", content), _blk("finding_details", "D"), *extra_blocks]
    return build_report_document(_eng(), sections, findings, testcases).blocks[0].content


def test_the_seed_summaries_read_right_with_counts_of_one():
    from utils.reports import starting_layouts as sl
    one = [_finding("Only one", "HIGH")]
    tcs = [_tc("t1", is_executed=True, is_successful=True, detection_result="DETECTED")]
    texts = [sl._RED_TEAM_SUMMARY, sl._EXEC_SUMMARY, sl._RETEST_OPENING, sl._ATTESTATION_STATEMENT]
    for text in texts:
        out = _resolve(text, one, tcs, [_blk("test_cases", "T")])
        for bad in (r"\b1 were\b", r"\b1 findings\b", r"\b1 test cases\b", r"\b1 attacks\b", r"\b1 remain\b",
                    r"\b1 are\b", r"\{\{"):
            assert not re.search(bad, out), (bad, out)
    out = _resolve(sl._RED_TEAM_SUMMARY, one, tcs, [_blk("test_cases", "T")])
    assert "Test cases run: 1. Attacks that succeeded: 1;" in out
    assert "Findings by severity: 0 critical, 1 high, 0 medium, 0 low and 0 informational (1 in total)." in out


async def test_a_seed_text_still_as_seeded_gets_the_new_wording_once(db_session):
    from utils.reports import starting_layouts as sl
    await _seed(db_session)
    t = await _templates(db_session)

    def text_row(slug, title):
        return next(s for s in t[slug].sections if s.block_type == "text" and s.title == title)
    text_row("red-team", "Executive summary").content = sl._OLD_RED_TEAM_SUMMARY
    text_row("external-pentest", "Executive summary").content = sl._OLD_EXEC_SUMMARY
    text_row("internal-pentest", "Executive summary").content = sl._OLD_EXEC_SUMMARY + " Our addition."
    text_row("attestation-letter", "Statement").content = sl._OLD_ATTESTATION_STATEMENT
    await _forget(db_session, [f"{slug}/{key}@{name}" for slug, key, name, *_ in sl.TEXT_UPGRADES])
    result = await sl.ensure_starting_layouts(db_session)
    assert sorted(result.upgraded_texts) == ["attestation-letter/statement@counts-wording",
                                             "external-pentest/summary@counts-wording",
                                             "red-team/summary@counts-wording"]
    t = await _templates(db_session)
    assert text_row("red-team", "Executive summary").content == sl._RED_TEAM_SUMMARY
    assert text_row("external-pentest", "Executive summary").content == sl._EXEC_SUMMARY
    assert text_row("internal-pentest", "Executive summary").content.endswith("Our addition.")   # edited: kept
    assert text_row("attestation-letter", "Statement").content == sl._ATTESTATION_STATEMENT
    # Once: putting the old text back later is the administrator's choice.
    text_row("red-team", "Executive summary").content = sl._OLD_RED_TEAM_SUMMARY
    await db_session.flush()
    assert not await sl.ensure_starting_layouts(db_session)


# ── B7: an unknown or empty variable prints as nothing ─────────────────────

_TEXT = "Hello {{ nope.thing }}and {{ client.contact_name }}there; keep {{7*7}} as typed."


def _text_of_docx(raw: bytes) -> str:
    from docx import Document
    d = Document(io.BytesIO(raw))
    return "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])


def test_unresolved_variables_print_as_nothing_in_every_format():
    from utils.reports.html_report import HTMLReportGenerator
    from utils.reports.markdown_report import MarkdownReportGenerator
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.word.generator import DocxReportGenerator
    theme = SimpleNamespace(cover_title="Report {{ nope.title }}", cover_subtitle="{{ bad.sub }}",
                            report_reference=None, report_version=None)
    args = (_eng(), [_blk("cover", "Cover"), _blk("text", "Intro", _TEXT)], [], [])
    outputs = {
        "pdf": " ".join(pdf_pages_text(PagedReportGenerator(*args, [], theme).generate())),
        "markdown": MarkdownReportGenerator(*args, [], theme).generate(),
        "html": json.dumps(_payload(HTMLReportGenerator(*args, [], theme).generate()), ensure_ascii=False),
        "docx": _text_of_docx(DocxReportGenerator(*args, [], theme).generate()),
    }
    for fmt, text in outputs.items():
        flat = text.replace("\\", "")
        assert "nope" not in flat and "contact_name" not in flat and "bad.sub" not in flat, fmt
        assert "{{7*7}}" in flat, fmt                     # not a variable: kept
        assert re.search(r"Hello\s*and\s*there", flat), (fmt, flat[:600])


def test_the_author_preview_keeps_them_as_typed():
    from utils.reports.content import build_report_document
    doc = build_report_document(_eng(), [_blk("text", "Intro", _TEXT)], [], [])
    assert doc.blocks[0].content.startswith("Hello and there")
    assert {"nope.thing"} <= set(doc.variable_issues[0]["unknown"])
    doc.show_unresolved = True
    doc.resolve_variables()
    assert doc.blocks[0].content.startswith("Hello {{ nope.thing }}and {{ client.contact_name }}there")


async def test_the_block_preview_route_marks_its_document_as_the_preview(monkeypatch, db_session, make_user):
    """The preview path (``_do_generate_report`` with ``preview_sections``)
    turns ``show_unresolved`` on; a generation does not."""
    import routers.reports as R
    from schemas.report import ReportConfiguration
    from tests.factories import _make_engagement
    from models.report_layout import ReportLayout, ReportSection
    admin = await make_user(role="admin", username=f"rv_{uuid.uuid4().hex[:6]}")
    eng = await _make_engagement(db_session, created_by=admin.id)
    layout = ReportLayout(id=str(uuid.uuid4()), name="L", engagement_id=eng.id, created_by=admin.id)
    section = ReportSection(id=str(uuid.uuid4()), block_type="text", title="T", content=_TEXT, sort_order=0)
    layout.sections.append(section)
    db_session.add(layout)
    await db_session.flush()
    cfg = ReportConfiguration(engagement_id=eng.id, layout_id=layout.id, report_format="pdf")
    gen = await R._do_generate_report(cfg, db_session, admin, preview_sections=[section])
    assert gen.doc.show_unresolved and "{{ nope.thing }}" in gen.doc.blocks[0].content
