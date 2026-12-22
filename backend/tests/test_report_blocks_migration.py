"""The report-blocks migration (alembic e8a4c2d9f1b7, docs/report-engine-
weasyprint.md 9.1): stored layouts become blocks with the parts that used to
be implicit made explicit, and print exactly what they printed.

- the mapping frozen in the migration is the live one (utils/reports/blocks/legacy.py);
- the data step on real rows (layouts and templates), and its downgrade;
- the same report before and after, in the new PDF engine, the Classic PDF
  and Markdown: identical text.
"""

from __future__ import annotations

import importlib.util
import json
import os
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from models.report_layout import SectionType
from tests.report_factories import _engagement, _finding, _section, _tc, pdf_pages_text
from utils.reports.blocks import legacy

_PATH = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions", "2026-12-21_e8a4c2d9f1b7_report_blocks.py")


def _migration():
    spec = importlib.util.spec_from_file_location("m7_report_blocks", _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


LAYOUTS = [
    [],
    ["text"],
    ["text", "text", "findings", "testcases", "cleanup_artifacts"],
    ["findings"],
    ["testcases", "findings", "text", "findings"],
    ["cleanup_artifacts", "text"],
]


@pytest.mark.parametrize("kinds", LAYOUTS)
def test_frozen_mapping_is_the_live_one(kinds):
    mig = _migration()
    rows = [{"section_type": k, "title": f"S{i}"} for i, k in enumerate(kinds)]
    frozen = [(b["block_type"], b.get("options") or {}) for b in mig.plan(rows)]
    live = [(b["block_type"], b.get("options") or {}) for b in legacy.expand_rows(rows)]
    assert frozen == live
    assert mig.LEGACY_DETAILS_OPTIONS == legacy.LEGACY_DETAILS_OPTIONS
    assert mig.SECTION_TYPE_OF == legacy.SECTION_TYPE_OF
    assert mig.STRUCTURAL_TITLES == legacy.STRUCTURAL_TITLES


# ── the data step on real rows ──────────────────────────────────────────────

async def _old_layout(db, eng, kinds, *, marked=None):
    """A layout as it was before the migration: block_type at its server
    default, no options."""
    lid = str(uuid.uuid4())
    await db.execute(sa.text("INSERT INTO report_layouts (id, engagement_id, name, is_default, created_at, "
                             "updated_at) VALUES (:id, :e, :n, false, now(), now())"),
                     {"id": lid, "e": eng.id, "n": "Main"})
    ids = []
    for i, k in enumerate(kinds):
        sid = str(uuid.uuid4())
        ids.append(sid)
        await db.execute(sa.text(
            "INSERT INTO report_sections (id, report_layout_id, section_type, title, content, sort_order, "
            "classification_level, page_break_before) VALUES (:id, :l, CAST(:st AS sectiontype), :t, :c, :so, "
            ":cl, :pb)"),
            {"id": sid, "l": lid, "st": k, "t": f"{k} {i}", "c": f"body {i}", "so": i,
             "cl": marked if k == "findings" else None, "pb": k == "findings"})
    return lid, ids


async def _rows(db, table, parent_col, parent):
    res = await db.execute(sa.text(
        f"SELECT id, block_type, section_type::text AS st, title, options, sort_order, classification_level, "
        f"page_break_before FROM {table} WHERE {parent_col} = :p ORDER BY sort_order"), {"p": parent})
    return [dict(r) for r in res.mappings().all()]


async def test_upgrade_and_downgrade_on_real_layout_rows(db_session):
    from tests.factories import _make_engagement
    mig = _migration()
    eng = await _make_engagement(db_session)
    kinds = ["text", "findings", "testcases", "cleanup_artifacts"]
    lid, ids = await _old_layout(db_session, eng, kinds, marked="S")
    empty, _ = await _old_layout(db_session, eng, [])
    before = await _rows(db_session, "report_sections", "report_layout_id", lid)

    await db_session.run_sync(lambda s: mig._migrate(s.connection(), "report_sections", "report_layout_id", True))
    after = await _rows(db_session, "report_sections", "report_layout_id", lid)
    assert [r["block_type"] for r in after] == ["cover", "contents", "risk_overview", "attack_narrative", "text",
                                                "findings_summary", "finding_details", "test_cases", "cleanup"]
    assert [r["sort_order"] for r in after] == list(range(9))
    assert [r["st"] for r in after] == [None, None, None, None, "text", "findings", "findings", "testcases",
                                        "cleanup_artifacts"]
    # Existing rows keep their ids (review threads stay attached); the
    # findings row is the summary, its details a new row with the same title,
    # marking and page break.
    assert [r["id"] for r in after if r["id"] in ids] == ids
    summary, details = after[5], after[6]
    assert summary["id"] == ids[1] and details["id"] not in ids
    assert (details["title"], details["classification_level"], details["page_break_before"]) == \
        (summary["title"], "S", True)
    opts = details["options"] if isinstance(details["options"], dict) else json.loads(details["options"])
    assert opts == legacy.LEGACY_DETAILS_OPTIONS
    assert after[3]["options"] in ({"mode": "graph"}, '{"mode": "graph"}')
    assert [r["block_type"] for r in await _rows(db_session, "report_sections", "report_layout_id", empty)] == \
        ["cover", "contents"]

    await db_session.run_sync(lambda s: mig._fold_back(s.connection(), "report_sections", "report_layout_id"))
    back = await _rows(db_session, "report_sections", "report_layout_id", lid)
    assert [(r["id"], r["st"], r["title"], r["sort_order"]) for r in back] == \
        [(r["id"], r["st"], r["title"], r["sort_order"]) for r in before]
    assert await _rows(db_session, "report_sections", "report_layout_id", empty) == []


async def test_downgrade_drops_new_kinds_and_keeps_the_old_ones(db_session):
    """Blocks of the new kinds (and a details block without its summary)
    can't be held by the old model: the old kinds survive, in order."""
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement
    mig = _migration()
    eng = await _make_engagement(db_session)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="New")
    db_session.add(layout)
    await db_session.flush()
    for i, bt in enumerate(["key_facts", "text", "finding_details", "team", "findings_summary", "finding_details"]):
        db_session.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, block_type=bt,
                                     section_type=legacy.section_type_for(bt), title=bt, sort_order=i))
    await db_session.flush()
    await db_session.run_sync(lambda s: mig._fold_back(s.connection(), "report_sections", "report_layout_id"))
    back = await _rows(db_session, "report_sections", "report_layout_id", layout.id)
    assert [(r["title"], r["st"], r["sort_order"]) for r in back] == [
        ("text", "text", 0), ("finding_details", "findings", 1), ("findings_summary", "findings", 2)]


async def test_upgrade_on_template_rows(db_session):
    mig = _migration()
    tid = str(uuid.uuid4())
    await db_session.execute(sa.text("INSERT INTO report_layout_templates (id, name, created_at, updated_at) "
                                     "VALUES (:id, 'T', now(), now())"), {"id": tid})
    for i, k in enumerate(["text", "findings", "text"]):
        await db_session.execute(sa.text(
            "INSERT INTO report_layout_template_sections (id, template_id, section_type, title, content, "
            "sort_order) VALUES (:id, :t, CAST(:st AS sectiontype), :ti, '', :so)"),
            {"id": str(uuid.uuid4()), "t": tid, "st": k, "ti": f"{k}{i}", "so": i})
    await db_session.run_sync(lambda s: mig._migrate(s.connection(), "report_layout_template_sections",
                                                     "template_id", True))
    rows = await _rows(db_session, "report_layout_template_sections", "template_id", tid)
    assert [r["block_type"] for r in rows] == ["cover", "contents", "risk_overview", "attack_narrative", "text",
                                               "findings_summary", "finding_details", "text"]


# ── the same report before and after ────────────────────────────────────────

def _migrated(old_sections):
    """The rows the migration makes of an old layout, as section objects."""
    mig = _migration()
    rows = [{"section_type": s.section_type.value, "title": s.title, "_s": s} for s in old_sections]
    out = []
    for b in mig.plan(rows):
        src = (b.get("row") or b.get("copy_of") or {}).get("_s")
        out.append(SimpleNamespace(
            id=str(uuid.uuid4()), block_type=b["block_type"], section_type=mig.SECTION_TYPE_OF.get(b["block_type"]),
            options=b.get("options"), content_ref_id=None,
            title=src.title if src else mig.STRUCTURAL_TITLES[b["block_type"]],
            content=src.content if src else "",
            classification_level=getattr(src, "classification_level", None),
            classification_suffix=getattr(src, "classification_suffix", None),
            page_break_before=bool(getattr(src, "page_break_before", False)) if src else False))
    return out


def _report_data():
    asset = SimpleNamespace(id="a1", name="host-a", asset_type="HOST")
    findings = [_finding("SQL injection", "CRITICAL", cvss_score=9.8, assets=[asset], impact="Full read",
                         mitigations="Parameterise"),
                _finding("Weak TLS", "LOW", cvss_score=3.1, description="TLS 1.0 on")]
    tcs = [_tc("Spray", is_executed=True, is_successful=True, findings=[findings[0]])]
    findings[0].testcases = tcs
    return findings, tcs


@pytest.mark.parametrize("kinds", [
    [SectionType.TEXT, SectionType.FINDINGS, SectionType.TESTCASES],
    [SectionType.TEXT],
    [SectionType.TESTCASES, SectionType.TEXT],
])
def test_parity_before_and_after_in_every_engine(kinds):
    from utils.reports import MarkdownReportGenerator, PDFReportGenerator
    from utils.reports.paged import PagedReportGenerator
    old = [_section(k, f"Section {i}") for i, k in enumerate(kinds)]
    new = _migrated(old)
    findings, tcs = _report_data()
    theme = None          # the defaults: cover, overview and graph on
    for gen_cls in (PagedReportGenerator, PDFReportGenerator):
        a = pdf_pages_text(gen_cls(_engagement(), old, findings, tcs, [], theme).generate())
        b = pdf_pages_text(gen_cls(_engagement(), new, findings, tcs, [], theme).generate())
        assert a == b, gen_cls.__name__
    a = MarkdownReportGenerator(_engagement(), old, findings, tcs, [], theme).generate()
    b = MarkdownReportGenerator(_engagement(), new, findings, tcs, [], theme).generate()
    assert a == b
