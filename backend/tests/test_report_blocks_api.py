"""Report blocks through the API (docs/report-engine-weasyprint.md 9.6, M7):
the block catalogue, layout and template writes with block types and
options (validated, 422 on unknown keys; old clients sending only
section_type still work), system templates, save-as-template and
create-from-template, the block preview, pre-flight notes, the JSON layout
export and the engagement export / import."""

from __future__ import annotations

import base64
import io
import json
import uuid
import zipfile

import pytest
from sqlalchemy import select

from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


async def _admin_eng(db, make_user, authenticate_as):
    admin = await make_user(role="admin", username=f"blk_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng = await _make_engagement(db, created_by=admin.id)
    return admin, eng


def _blocks_payload():
    return [
        {"block_type": "cover", "title": "Cover"},
        {"block_type": "text", "title": "Summary", "content": "Thank you."},
        {"block_type": "findings_summary", "title": "Summary table", "options": {"group_by": "severity"}},
        {"block_type": "finding_details", "title": "Findings",
         "options": {"severities": ["CRITICAL", "HIGH"], "layout": "flow"}, "classification_level": "S",
         "page_break_before": True},
        {"block_type": "key_facts", "title": "At a glance"},
    ]


async def _create(client, eng_id, sections, **extra):
    return await client.post(f"/engagements/{eng_id}/report-layouts",
                             json={"name": f"L {uuid.uuid4().hex[:4]}", "sections": sections, **extra})


# ── catalogue ───────────────────────────────────────────────────────────────

async def test_block_catalogue(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    r = await client.get("/report-blocks")
    assert r.status_code == 200, r.text
    kinds = {b["kind"]: b for b in r.json()}
    assert list(kinds)[:3] == ["cover", "contents", "text"]
    fd = kinds["finding_details"]
    assert fd["options_schema"]["additionalProperties"] is False
    assert fd["default_options"]["layout"] == "page_each" and fd["needs"] == ["findings", "chain"]
    assert kinds["team"]["formats"] == ["pdf", "docx", "html"]


async def test_block_catalogue_needs_a_login(client):
    assert (await client.get("/report-blocks")).status_code == 401


# ── layouts ─────────────────────────────────────────────────────────────────

async def test_layout_with_blocks_round_trips(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    r = await _create(client, eng.id, _blocks_payload(), settings={"number_headings": True})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["settings"] == {"kind": "report", "number_headings": True, "default_theme_id": None,
                                "cover_title": None, "cover_subtitle": None}
    secs = body["sections"]
    assert [s["block_type"] for s in secs] == ["cover", "text", "findings_summary", "finding_details", "key_facts"]
    assert [s["section_type"] for s in secs] == [None, "text", "findings", "findings", None]
    assert secs[3]["options"] == {"severities": ["CRITICAL", "HIGH"], "layout": "flow"}
    assert (secs[3]["classification_level"], secs[3]["page_break_before"]) == ("S", True)

    # Edit one block's options; the others are sent back unchanged.
    secs[2]["options"] = {"group_by": "status"}
    upd = await client.put(f"/engagements/{eng.id}/report-layouts/{body['id']}",
                           json={"sections": secs, "expected_updated_at": body["updated_at"]})
    assert upd.status_code == 200, upd.text
    assert [s["id"] for s in upd.json()["sections"]] == [s["id"] for s in secs]
    assert upd.json()["sections"][2]["options"] == {"group_by": "status"}


@pytest.mark.parametrize("section,needle", [
    ({"block_type": "finding_details", "title": "F", "options": {"severites": ["HIGH"]}}, "unknown option 'severites'"),
    ({"block_type": "made_up", "title": "F"}, "Unknown block type 'made_up'"),
    ({"block_type": "team", "title": "F", "content_ref_id": str(uuid.uuid4())}, "Only a text block"),
    ({"block_type": "key_facts", "title": "K", "options": {"facts": [{"figure": "custom"}]}}, "facts"),
])
async def test_bad_blocks_are_a_422_with_a_clear_message(client, db_session, make_user, authenticate_as,
                                                         section, needle):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    r = await _create(client, eng.id, [section])
    assert r.status_code == 422, r.text
    assert needle in r.text


async def test_unknown_library_item_is_a_422(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    r = await _create(client, eng.id, [{"block_type": "text", "title": "M", "content_ref_id": str(uuid.uuid4())}])
    assert r.status_code == 422 and "Unknown content library item" in r.text


async def test_options_sent_without_a_type_are_checked_against_the_stored_one(client, db_session, make_user,
                                                                              authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    body = (await _create(client, eng.id, _blocks_payload())).json()
    secs = [{"id": s["id"], "title": s["title"], "sort_order": s["sort_order"]} for s in body["sections"]]
    secs[3]["options"] = {"bogus": True}
    r = await client.put(f"/engagements/{eng.id}/report-layouts/{body['id']}",
                         json={"sections": secs, "expected_updated_at": body["updated_at"]})
    assert r.status_code == 422 and "unknown option 'bogus'" in r.text


async def test_old_client_create_and_save(client, db_session, make_user, authenticate_as):
    """section_type only: a new layout gets the parts it printed implicitly,
    and a save that sends the blocks back without block_type keeps them."""
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    r = await _create(client, eng.id, [{"section_type": "text", "title": "Intro", "content": "x"},
                                       {"section_type": "findings", "title": "Findings", "sort_order": 1}])
    assert r.status_code == 201, r.text
    body = r.json()
    assert [s["block_type"] for s in body["sections"]] == ["cover", "contents", "risk_overview", "attack_narrative",
                                                            "text", "findings_summary", "finding_details"]
    old = [{"id": s["id"], "section_type": s["section_type"], "title": s["title"], "content": s["content"],
            "sort_order": s["sort_order"]} for s in body["sections"]]
    old[4]["title"] = "Introduction"
    upd = await client.put(f"/engagements/{eng.id}/report-layouts/{body['id']}",
                           json={"sections": old, "expected_updated_at": body["updated_at"]})
    assert upd.status_code == 200, upd.text
    after = upd.json()["sections"]
    assert [(s["block_type"], s["options"]) for s in after] == [(s["block_type"], s["options"]) for s in body["sections"]]
    assert after[4]["title"] == "Introduction"


async def test_layout_writes_need_report_generate(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    viewer = await make_user()
    await _assign(db_session, viewer, eng, await _make_engagement_role(db_session, [Permission.REPORT_VIEW.value]))
    authenticate_as(viewer)
    assert (await _create(client, eng.id, _blocks_payload())).status_code == 403


# ── templates ───────────────────────────────────────────────────────────────

async def test_template_blocks_settings_and_engagement_types(client, db_session, make_user, authenticate_as):
    from models.discussion import ActivityLog
    await _admin_eng(db_session, make_user, authenticate_as)
    r = await client.post("/report-layout-templates", json={
        "name": "Web app", "sections": _blocks_payload(), "settings": {"kind": "letter"},
        "engagement_types": ["Web Application"]})
    assert r.status_code == 201, r.text
    t = r.json()
    assert (t["is_system"], t["slug"], t["engagement_types"]) == (False, None, ["Web Application"])
    assert t["settings"]["kind"] == "letter"
    assert t["sections"][3]["options"]["layout"] == "flow" and t["sections"][3]["classification_level"] == "S"
    bad = await client.post("/report-layout-templates", json={
        "name": "Bad", "sections": [{"block_type": "text", "title": "x", "options": {"nope": 1}}]})
    assert bad.status_code == 422
    logs = (await db_session.execute(select(ActivityLog.action).where(ActivityLog.resource_id == t["id"]))).scalars().all()
    assert "created_report_layout_template" in logs


async def test_system_template_cannot_be_deleted(client, db_session, make_user, authenticate_as):
    from models.report_layout_template import ReportLayoutTemplate
    await _admin_eng(db_session, make_user, authenticate_as)
    tpl = ReportLayoutTemplate(id=str(uuid.uuid4()), name="Standard", slug="standard-pentest", is_system=True)
    db_session.add(tpl)
    await db_session.flush()
    r = await client.delete(f"/report-layout-templates/{tpl.id}")
    assert r.status_code == 409 and "built-in" in r.text
    # Editable, and its slug stays.
    r = await client.put(f"/report-layout-templates/{tpl.id}", json={"name": "Standard (ours)", "slug": "x"})
    assert r.status_code == 200 and r.json()["slug"] == "standard-pentest" and r.json()["is_system"] is True


async def test_save_as_template_and_create_from_template_carry_everything(client, db_session, make_user,
                                                                         authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    layout = (await _create(client, eng.id, _blocks_payload(), settings={"number_headings": True})).json()
    t = await client.post(f"/report-layout-templates/from-layout/{layout['id']}")
    assert t.status_code == 201, t.text
    tpl = t.json()
    keys = ("block_type", "title", "options", "classification_level", "page_break_before", "content")
    assert [tuple(s[k] for k in keys) for s in tpl["sections"]] == \
        [tuple(s[k] for k in keys) for s in layout["sections"]]
    assert tpl["settings"]["number_headings"] is True

    other = await _make_engagement(db_session)
    made = await client.post(f"/engagements/{other.id}/report-layouts/from-template/{tpl['id']}")
    assert made.status_code == 201, made.text
    assert [tuple(s[k] for k in keys) for s in made.json()["sections"]] == \
        [tuple(s[k] for k in keys) for s in layout["sections"]]
    assert made.json()["settings"]["number_headings"] is True


async def test_save_as_template_needs_access_to_the_layout(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    layout = (await _create(client, eng.id, _blocks_payload())).json()
    authenticate_as(await make_user())
    assert (await client.post(f"/report-layout-templates/from-layout/{layout['id']}")).status_code == 403


# ── block preview ───────────────────────────────────────────────────────────

async def test_preview_block_renders_real_data_as_png(client, db_session, make_user, authenticate_as):
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    await _make_finding(db_session, eng, title="Preview Critical Finding", severity="CRITICAL", status="OPEN",
                        created_by=admin.id)
    layout = (await _create(client, eng.id, _blocks_payload())).json()
    details = layout["sections"][3]
    r = await client.post("/reports/preview-block", json={
        "engagement_id": eng.id, "layout_id": layout["id"], "section_id": details["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pages"] and body["limit_items"] >= 1 and body["page_count"] >= 1
    page = body["pages"][0]
    assert page["image"].startswith("data:image/png;base64,")
    assert base64.b64decode(page["image"].split(",", 1)[1])[:8] == b"\x89PNG\r\n\x1a\n"

    unsaved = await client.post("/reports/preview-block", json={
        "engagement_id": eng.id, "layout_id": layout["id"],
        "block": {"block_type": "text", "title": "Draft", "content": "Hello"}})
    assert unsaved.status_code == 200, unsaved.text


async def test_preview_block_validates_its_request(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    layout = (await _create(client, eng.id, _blocks_payload())).json()
    base = {"engagement_id": eng.id, "layout_id": layout["id"]}
    both = await client.post("/reports/preview-block", json={**base, "section_id": layout["sections"][0]["id"],
                                                             "block": {"block_type": "text", "title": "x"}})
    assert both.status_code == 422
    assert (await client.post("/reports/preview-block", json=base)).status_code == 422
    bad = await client.post("/reports/preview-block", json={**base, "block": {"block_type": "text", "title": "x",
                                                                              "options": {"nope": 1}}})
    assert bad.status_code == 422 and "unknown option 'nope'" in bad.text
    other = await _make_engagement(db_session)
    other_layout = (await _create(client, other.id, _blocks_payload())).json()
    foreign = await client.post("/reports/preview-block", json={**base,
                                                                "section_id": other_layout["sections"][0]["id"]})
    assert foreign.status_code == 404


async def test_preview_block_needs_report_generate(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    layout = (await _create(client, eng.id, _blocks_payload())).json()
    viewer = await make_user()
    await _assign(db_session, viewer, eng, await _make_engagement_role(db_session, [Permission.REPORT_VIEW.value]))
    authenticate_as(viewer)
    r = await client.post("/reports/preview-block", json={"engagement_id": eng.id, "layout_id": layout["id"],
                                                          "section_id": layout["sections"][1]["id"]})
    assert r.status_code == 403


async def test_preview_waits_for_the_shared_preview_lock(client, db_session, make_user, authenticate_as,
                                                         monkeypatch):
    import routers.reports  # noqa: F401
    from utils.reports import preview_lock
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    layout = (await _create(client, eng.id, _blocks_payload())).json()
    monkeypatch.setattr(preview_lock, "PREVIEW_WAIT_S", 0.05)
    await preview_lock.preview_lock().acquire()
    try:
        r = await client.post("/reports/preview-block", json={"engagement_id": eng.id, "layout_id": layout["id"],
                                                              "section_id": layout["sections"][1]["id"]})
    finally:
        preview_lock.preview_lock().release()
    assert r.status_code == 503 and r.headers.get("retry-after")


# ── pre-flight, generation, JSON layout export ─────────────────────────────

async def test_preflight_counts_by_block_filters_and_notes_skipped_blocks(client, db_session, make_user,
                                                                          authenticate_as):
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    for sev in ("CRITICAL", "HIGH", "LOW"):
        await _make_finding(db_session, eng, title=f"{sev} one", severity=sev, status="OPEN", created_by=admin.id)
    layout = (await _create(client, eng.id, [
        {"block_type": "finding_details", "title": "F", "options": {"severities": ["CRITICAL", "HIGH"]}},
        {"block_type": "key_facts", "title": "Facts"}])).json()
    r = await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout["id"],
                                                      "report_format": "markdown"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["included"], body["excluded_by_layout"]) == (2, 1)
    notes = [w for w in body["warnings"] if w["kind"] == "block_unsupported"]
    assert [n["section_id"] for n in notes] == [layout["sections"][1]["id"]]
    assert "Markdown" in notes[0]["message"]
    for fmt in ("pdf", "docx", "html"):          # key facts print in each since 2.9
        other = (await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout["id"],
                                                               "report_format": fmt})).json()
        assert not [w for w in other["warnings"] if w["kind"] == "block_unsupported"], fmt


async def test_markdown_generation_honours_block_filters(client, db_session, make_user, authenticate_as):
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    await _make_finding(db_session, eng, title="Kept critical", severity="CRITICAL", status="OPEN", created_by=admin.id)
    await _make_finding(db_session, eng, title="Filtered low", severity="LOW", status="OPEN", created_by=admin.id)
    layout = (await _create(client, eng.id, [
        {"block_type": "finding_details", "title": "F", "options": {"severities": ["CRITICAL"]}}])).json()
    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout["id"],
                                                     "report_format": "markdown"})
    assert r.status_code == 200, r.text
    assert "Kept critical" in r.text and "Filtered low" not in r.text


async def test_json_layout_export_carries_blocks_and_library_text(client, db_session, make_user, authenticate_as):
    from models.report_content_item import ReportContentItem
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    item = ReportContentItem(id=str(uuid.uuid4()), name="Methodology", content="Library methodology")
    db_session.add(item)
    await db_session.flush()
    layout = (await _create(client, eng.id, [
        {"block_type": "text", "title": "Method", "content": "", "content_ref_id": item.id},
        {"block_type": "finding_details", "title": "F", "options": {"layout": "flow"}},
        {"block_type": "team", "title": "Team"}])).json()
    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout["id"],
                                                     "report_format": "json_layout_zip", "include_evidence": False})
    assert r.status_code == 200, r.text
    data = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("engagement_export.json"))
    secs = data["layout"]["sections"]
    assert [(s["type"], s["block_type"]) for s in secs] == [("text", "text"), ("findings", "finding_details"),
                                                             (None, "team")]
    assert secs[0]["content"] == "Library methodology" and secs[0]["content_ref_id"] == item.id
    assert secs[1]["options"] == {"layout": "flow"} and secs[1]["content"] is None


# ── engagement export / import ──────────────────────────────────────────────

async def test_engagement_export_import_round_trips_blocks(client, db_session, make_user, authenticate_as):
    from models.report_content_item import ReportContentItem
    from models.report_layout import ReportLayout
    from tests.transfer_factories import _export, _import, _rows
    _, eng = await _admin_eng(db_session, make_user, authenticate_as)
    kept = ReportContentItem(id=str(uuid.uuid4()), name="Kept", content="Kept library text")
    gone = ReportContentItem(id=str(uuid.uuid4()), name="Gone", content="Gone library text")
    db_session.add_all([kept, gone])
    await db_session.flush()
    payload = _blocks_payload() + [
        {"block_type": "text", "title": "Lib kept", "content": "", "content_ref_id": kept.id},
        {"block_type": "text", "title": "Lib gone", "content": "", "content_ref_id": gone.id}]
    src = (await _create(client, eng.id, payload, settings={"number_headings": True})).json()
    blob = await _export(client, eng.id)
    await db_session.delete(gone)
    await db_session.flush()
    new_eng = await _import(client, blob)
    [layout] = await _rows(db_session, ReportLayout, engagement_id=new_eng)
    got = (await client.get(f"/engagements/{new_eng}/report-layouts/{layout.id}")).json()
    keys = ("block_type", "section_type", "title", "options", "classification_level", "page_break_before")
    assert [tuple(s[k] for k in keys) for s in got["sections"]] == \
        [tuple(s[k] for k in keys) for s in src["sections"]]
    assert got["settings"]["number_headings"] is True
    lib = {s["title"]: s for s in got["sections"] if s["title"].startswith("Lib")}
    assert lib["Lib kept"]["content_ref_id"] == kept.id
    assert lib["Lib gone"]["content_ref_id"] is None and lib["Lib gone"]["content"] == "Gone library text"


async def test_import_of_an_archive_from_before_blocks():
    """No block_type anywhere: expanded as the migration expands stored
    layouts. A kind this version doesn't know is left out; bad options are
    dropped, not fatal."""
    from routers.engagements_transfer import _import_layout_sections, _plain_fields

    def plain(model, row, handled=()):
        return _plain_fields(model, row, lambda v: None, handled)

    async def local_id(_model, _oid):
        return None

    old = [{"id": "s1", "section_type": "text", "title": "Intro", "content": "x", "sort_order": 0},
           {"id": "s2", "section_type": "findings", "title": "Findings", "content": "", "sort_order": 1}]
    out = await _import_layout_sections(old, plain, local_id)
    assert [d["block_type"] for d in out] == ["cover", "contents", "risk_overview", "attack_narrative", "text",
                                              "findings_summary", "finding_details"]
    assert [d["id"] for d in out][4:] == ["s1", "s2", None]

    new = [{"id": "a", "block_type": "text", "title": "T", "sort_order": 0},
           {"id": "b", "block_type": "from_the_future", "title": "?", "sort_order": 1},
           {"id": "c", "block_type": "finding_details", "title": "F", "options": {"nope": 1}, "sort_order": 2}]
    out = await _import_layout_sections(new, plain, local_id)
    assert [(d["id"], d["block_type"], d["options"]) for d in out] == [("a", "text", None),
                                                                       ("c", "finding_details", None)]
