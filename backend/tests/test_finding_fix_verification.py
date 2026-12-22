"""How to confirm the fix (``Finding.fix_verification``): stored and read
like the other report fields, carried by finding templates (and their
export), printed by every report format as "How to confirm the fix" after
the recommendations, and added to finding details blocks by the migration
that brought it.
"""

from __future__ import annotations

import importlib.util
import io
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from models.engagement import Engagement
from models.finding_template import FindingTemplate
from models.template_status import TemplateStatus
from tests.report_factories import _engagement, _finding, pdf_pages_text
from utils.reports.blocks import legacy
from utils.reports.content import build_report_document

FIX = "Ten wrong passwords now lock the account for 30 minutes."


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


# ── API ─────────────────────────────────────────────────────────────────────

async def test_create_update_read_and_list_omits_it(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin", username=f"fv_{uuid.uuid4().hex[:6]}")
    eng = Engagement(id=str(uuid.uuid4()), name="FV", client_name="ACME", engagement_type="external_pentest")
    db_session.add(eng)
    await db_session.flush()
    authenticate_as(admin)
    r = await client.post("/findings", json={"engagement_id": eng.id, "title": "No lockout", "severity": "HIGH",
                                             "description": "Unlimited attempts.", "fix_verification": FIX})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.json()["fix_verification"] == FIX
    r = await client.put(f"/findings/{fid}", json={"fix_verification": "Run the spray again: **locked**."})
    assert r.status_code == 200, r.text
    got = (await client.get(f"/findings/{fid}")).json()
    assert got["fix_verification"] == "Run the spray again: **locked**."
    # The list leaves the long report fields out (FINDING_LIST_OMITS).
    rows = (await client.get("/findings", params={"engagement_id": eng.id})).json()
    items = rows["items"] if isinstance(rows, dict) else rows
    assert items and "fix_verification" not in items[0]
    # Too long: the field's limit.
    r = await client.put(f"/findings/{fid}", json={"fix_verification": "x" * 70000})
    assert r.status_code == 422


async def test_finding_template_carries_it_and_exports_it(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin", username=f"fvt_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    r = await client.post("/finding-templates", json={"title": f"Lockout {uuid.uuid4().hex[:4]}",
                                                      "description": "d", "fix_verification": FIX})
    assert r.status_code in (200, 201), r.text
    tid = r.json()["id"]
    assert r.json()["fix_verification"] == FIX
    r = await client.post("/template-transfer/export", json={"type": "finding", "ids": [tid]})
    assert r.status_code == 200, r.text
    [ft] = r.json()["finding_templates"]
    assert ft["fix_verification"] == FIX
    # Left out when empty, so an older instance still imports the file.
    t2 = FindingTemplate(id=str(uuid.uuid4()), title=f"Empty {uuid.uuid4().hex[:4]}", description="d",
                         status=TemplateStatus.PUBLISHED, created_by=admin.id)
    db_session.add(t2)
    await db_session.flush()
    r = await client.post("/template-transfer/export", json={"type": "finding", "ids": [t2.id]})
    assert "fix_verification" not in r.json()["finding_templates"][0]


def test_field_lists_know_it():
    from utils.collab_fields import COLLAB_FIELDS
    from utils.peer_review import REVIEWED_FIELDS
    from utils.template_revisions import SNAPSHOT_FIELDS
    from utils.versioning import FINDING_VERSIONED_FIELDS
    from utils.ai_tool_registry import BY_NAME
    assert "fix_verification" in COLLAB_FIELDS["finding"]
    assert "fix_verification" in REVIEWED_FIELDS
    assert "fix_verification" in FINDING_VERSIONED_FIELDS
    assert "fix_verification" in SNAPSHOT_FIELDS["finding"]
    for tool in ("create_finding", "update_finding", "create_finding_template", "update_finding_template"):
        assert "fix_verification" in BY_NAME[tool].input_schema["properties"], tool


# ── reports ─────────────────────────────────────────────────────────────────

def _blk(kind, title="", options=None):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content="", options=options, content_ref_id=None,
                           classification_level=None, classification_suffix=None, page_break_before=False)


def _layout(options=None):
    return [_blk("findings_summary", "Summary"), _blk("finding_details", "Details", options)]


def _f():
    return _finding("No lockout", "HIGH", mitigations="Enforce lockout.", fix_verification=FIX,
                    description="Unlimited attempts.")


def test_default_fields_print_it_after_the_recommendations():
    from utils.reports.blocks.finding_details import DEFAULT_FIELDS
    assert DEFAULT_FIELDS.index("fix_verification") == DEFAULT_FIELDS.index("mitigations") + 1
    doc = build_report_document(_engagement(), _layout(), [_f()], [])
    keys = [fld.key for fld in doc.findings[0].fields]
    assert keys.index("fix_verification") == keys.index("mitigations") + 1
    assert doc.findings[0].fields[keys.index("fix_verification")].label == "How to confirm the fix"
    # A block listing fields without it leaves it out; a label override applies.
    doc = build_report_document(_engagement(), _layout({"fields": ["description", "mitigations"]}), [_f()], [])
    assert "fix_verification" not in [fld.key for fld in doc.findings[0].fields]
    doc = build_report_document(_engagement(), _layout({"fields": ["fix_verification"],
                                                        "field_labels": {"fix_verification": "Retest"}}),
                                [_f()], [])
    assert [(fld.key, fld.label) for fld in doc.findings[0].fields] == [("fix_verification", "Retest")]


def test_empty_prints_nothing():
    f = _finding("No lockout", "HIGH", mitigations="Enforce lockout.", fix_verification=None, description="d")
    doc = build_report_document(_engagement(), _layout(), [f], [])
    assert "fix_verification" not in [fld.key for fld in doc.findings[0].fields]


def _text(pdf):
    return " ".join(" ".join(p.split()) for p in pdf_pages_text(pdf))


def test_every_format_prints_it():
    from utils.reports import PDFReportGenerator
    from utils.reports.html_report import HTMLReportGenerator
    from utils.reports.markdown_report import MarkdownReportGenerator
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.word.generator import DocxReportGenerator
    from utils.reports.xlsx_report import XLSXReportGenerator
    args = (_engagement(), _layout(), [_f()], [])
    paged = _text(PagedReportGenerator(*args, []).generate())
    assert "HOW TO CONFIRM THE FIX" in paged and FIX in paged
    assert paged.index("RECOMMENDATIONS") < paged.index("HOW TO CONFIRM THE FIX")
    out = PDFReportGenerator(*args, []).generate()
    classic = _text(out.getvalue() if hasattr(out, "getvalue") else out)
    assert "HOW TO CONFIRM THE FIX" in classic.upper() and FIX in classic
    md = MarkdownReportGenerator(*args).generate()
    assert "#### How to confirm the fix" in md and FIX in md
    data = HTMLReportGenerator(*args)._build_report_data()
    assert FIX in data["findings"][0]["verify"]
    ctx, _images = DocxReportGenerator(*args).build_payload()
    assert ctx["findings"][0]["fix_verification"]["text"] == FIX
    assert "fix_verification" in [x["key"] for x in ctx["findings"][0]["fields"]]
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(XLSXReportGenerator(*args).generate())).active
    heads = [c.value for c in ws[1]]
    assert ws.cell(row=2, column=heads.index("How to confirm the fix") + 1).value == FIX


def test_word_starter_template_renders_it():
    from utils.reports.word.generator import DocxReportGenerator
    from docx import Document
    raw = DocxReportGenerator(_engagement(), _layout(), [_f()], []).generate()
    text = "\n".join(p.text for p in Document(io.BytesIO(raw)).paragraphs)
    assert "How to confirm the fix" in text and FIX in text


# ── the migration ───────────────────────────────────────────────────────────

def _migration():
    path = next(Path(__file__).resolve().parents[1].joinpath("alembic", "versions")
                .glob("*_a6c3e9f2d4b8_finding_fix_verification.py"))
    spec = importlib.util.spec_from_file_location("mig_fix_verification", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_adds_the_field_after_the_recommendations_and_takes_it_out_again():
    mig = _migration()
    assert mig.down_revision == "f3b9d6a1c8e2"
    opts = {"fields": ["description", "mitigations", "references"], "layout": "flow"}
    up = mig._add(dict(opts))
    assert up["fields"] == ["description", "mitigations", "fix_verification", "references"]
    assert mig._add(dict(up)) is None                          # already there
    assert mig._add({"fields": ["description"]}) is None       # no recommendations: left alone
    assert mig._add({"layout": "flow"}) is None                # defaults: the new default has it
    down = mig._remove({**up, "field_labels": {"fix_verification": "Retest", "mitigations": "Fix"}})
    assert down == {**opts, "field_labels": {"mitigations": "Fix"}}
    assert mig._remove(dict(opts)) is None


async def test_columns_are_nullable_text(db_session):
    """Both tables have the column, nullable (populated tables)."""
    from sqlalchemy import text
    rows = (await db_session.execute(text(
        "SELECT table_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE column_name = 'fix_verification' ORDER BY table_name"))).all()
    assert [tuple(r) for r in rows] == [("finding_templates", "text", "YES"), ("findings", "text", "YES")]
