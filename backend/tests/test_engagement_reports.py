"""Engagement reports: the record behind a saved / uploaded report file,
the one pinned (current) report, permissions, evidence-delete cascade and
the export / import round trip."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select

from models.engagement_report import EngagementReport
from models.evidence import Evidence
from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def mem_storage(monkeypatch):
    from utils.storage import storage_service
    store: dict[str, bytes] = {}

    async def upload_file(body, key, content_type=None):
        store[key] = body
        return key

    async def download_file(key):
        return store[key]

    async def delete_file(key):
        store.pop(key, None)
    monkeypatch.setattr(storage_service, "upload_file", upload_file)
    monkeypatch.setattr(storage_service, "download_file", download_file)
    monkeypatch.setattr(storage_service, "delete_file", delete_file)
    return store


async def _layout(db, eng, name="Main"):
    from models.report_layout import ReportLayout
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name=name)
    db.add(layout)
    await db.flush()
    return layout


async def _theme(db, name="Corporate"):
    from models.report_theme import ReportTheme
    theme = ReportTheme(id=str(uuid.uuid4()), name=name)
    db.add(theme)
    await db.flush()
    return theme


async def _save(client, eng_id, *, settings=None, filename="Report_X.pdf", pin=False, label=None):
    data = {"engagement_id": eng_id, "filename": filename, "pin": "true" if pin else "false"}
    if settings is not None:
        data["settings"] = json.dumps(settings)
    if label:
        data["label"] = label
    return await client.post("/reports/save-to-engagement", data=data,
                             files={"file": (filename, PDF, "application/pdf")})


async def _member(db, make_user, eng, *perms):
    user = await make_user(role="operator")
    role = await _make_engagement_role(db, list(perms))
    await _assign(db, user, eng, role)
    return user


async def test_save_creates_report_record(client, db_session, make_user, authenticate_as, mem_storage):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    theme = await _theme(db_session)
    authenticate_as(admin)
    settings = {"layout_id": layout.id, "report_format": "pdf", "theme_id": theme.id,
                "exclude_severities": [], "finding_ids": ["f1"]}
    r = await _save(client, eng.id, settings=settings, label="Draft v1")
    assert r.status_code == 201, r.text
    body = r.json()
    ev = (await db_session.execute(select(Evidence).where(Evidence.id == body["id"]))).scalar_one()
    # A saved report must not ride along in the next export's evidence bundle.
    assert ev.include_in_report is False
    rep = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.id == body["report_id"]))).scalar_one()
    assert (rep.evidence_id, rep.source.value, rep.format) == (ev.id, "GENERATED", "pdf")
    assert (rep.layout_id, rep.layout_name, rep.theme_id, rep.theme_name) == (layout.id, "Main", theme.id, "Corporate")
    assert rep.label == "Draft v1" and rep.created_by == admin.id
    assert rep.settings["finding_ids"] == ["f1"] and "engagement_id" not in rep.settings

    lst = await client.get(f"/engagements/{eng.id}/reports")
    assert lst.status_code == 200, lst.text
    [item] = lst.json()["items"]
    assert item["is_current"] and not item["is_pinned"]
    assert item["generated_by"] == admin.id and item["generated_by_username"] == admin.username
    assert item["filename"] == "Report_X.pdf" and item["file_size"] == len(PDF)

    # The evidence list flags it and can filter to reports.
    evs = (await client.get(f"/engagements/{eng.id}/evidence", params={"reports_only": True})).json()
    assert [(e["id"], e["report_id"]) for e in evs["items"]] == [(ev.id, rep.id)]

    # Settings that aren't a report configuration: 422, nothing saved.
    bad = await _save(client, eng.id, settings={"report_format": "nope"})
    assert bad.status_code == 422


async def test_save_without_settings_takes_format_from_name(client, db_session, make_user, authenticate_as,
                                                            mem_storage):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    r = await _save(client, eng.id, filename="Report.html")
    assert r.status_code == 201, r.text
    rep = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.id == r.json()["report_id"]))).scalar_one()
    assert rep.format == "html" and rep.layout_id is None and rep.settings is None


async def test_pin_is_unique_and_switches(client, db_session, make_user, authenticate_as, mem_storage):
    from models.discussion import ActivityLog
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    a = (await _save(client, eng.id, pin=True)).json()["report_id"]
    b = (await _save(client, eng.id)).json()["report_id"]
    items = (await client.get(f"/engagements/{eng.id}/reports")).json()["items"]
    # The pinned one is current and first even though b is newer.
    assert [(i["id"], i["is_pinned"], i["is_current"]) for i in items] == [(a, True, True), (b, False, False)]

    r = await client.post(f"/engagements/{eng.id}/reports/{b}/pin")
    assert r.status_code == 200 and r.json()["is_pinned"] and r.json()["is_current"]
    pinned = (await db_session.execute(select(EngagementReport.id).where(
        EngagementReport.engagement_id == eng.id, EngagementReport.is_pinned.is_(True)))).scalars().all()
    assert pinned == [b]

    # Unpinning: the newest is current.
    r = await client.post(f"/engagements/{eng.id}/reports/{b}/unpin")
    assert r.status_code == 200 and not r.json()["is_pinned"] and r.json()["is_current"]

    # Label edit; "" clears.
    r = await client.put(f"/engagements/{eng.id}/reports/{a}", json={"label": "Final delivered"})
    assert r.status_code == 200 and r.json()["label"] == "Final delivered"
    r = await client.put(f"/engagements/{eng.id}/reports/{a}", json={"label": ""})
    assert r.json()["label"] is None
    r = await client.put(f"/engagements/{eng.id}/reports/{a}", json={"label": "x" * 101})
    assert r.status_code == 422

    actions = (await db_session.execute(select(ActivityLog.action).where(
        ActivityLog.engagement_id == eng.id, ActivityLog.resource_type == "engagement_report"))).scalars().all()
    assert {"saved_report", "pinned_report", "unpinned_report", "updated_report"} <= set(actions)

    # The partial unique index itself: a second pinned row is refused.
    from sqlalchemy.exc import IntegrityError
    await db_session.execute(EngagementReport.__table__.update().where(
        EngagementReport.id == a).values(is_pinned=True))
    with pytest.raises(IntegrityError):
        await db_session.execute(EngagementReport.__table__.update().where(
            EngagementReport.id == b).values(is_pinned=True))
        await db_session.flush()
    await db_session.rollback()


async def test_permissions(client, db_session, make_user, authenticate_as, mem_storage):
    eng = await _make_engagement(db_session)
    other = await _make_engagement(db_session)
    viewer = await _member(db_session, make_user, eng, Permission.EVIDENCE_VIEW.value)
    writer = await _member(db_session, make_user, eng, Permission.EVIDENCE_VIEW.value,
                           Permission.REPORT_GENERATE.value, Permission.EVIDENCE_CREATE.value)
    outsider = await make_user(role="operator")
    authenticate_as(writer)
    rid = (await _save(client, eng.id)).json()["report_id"]

    # Viewer: can list, can't pin / label / upload / mark.
    authenticate_as(viewer)
    assert (await client.get(f"/engagements/{eng.id}/reports")).status_code == 200
    assert (await client.post(f"/engagements/{eng.id}/reports/{rid}/pin")).status_code == 403
    assert (await client.put(f"/engagements/{eng.id}/reports/{rid}", json={"label": "x"})).status_code == 403
    up = await client.post(f"/engagements/{eng.id}/reports/upload",
                           files={"file": ("ext.pdf", PDF, "application/pdf")})
    assert up.status_code == 403
    ev_id = (await db_session.execute(select(EngagementReport.evidence_id).where(
        EngagementReport.id == rid))).scalar_one()
    assert (await client.post(f"/engagements/{eng.id}/reports/mark",
                              json={"evidence_id": ev_id})).status_code == 403

    # Not a member: no read either.
    authenticate_as(outsider)
    assert (await client.get(f"/engagements/{eng.id}/reports")).status_code == 403

    # The report through another engagement's URL: not found.
    authenticate_as(await make_user(role="admin"))
    assert (await client.post(f"/engagements/{other.id}/reports/{rid}/pin")).status_code == 404
    assert (await client.put(f"/engagements/{other.id}/reports/{rid}", json={"label": "x"})).status_code == 404
    # Marking another engagement's file: not found.
    assert (await client.post(f"/engagements/{other.id}/reports/mark",
                              json={"evidence_id": ev_id})).status_code == 404


async def test_upload_outside_report(client, db_session, make_user, authenticate_as, mem_storage):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    r = await client.post(f"/engagements/{eng.id}/reports/upload",
                          data={"label": "Final delivered", "produced_in": "Dradis", "pin": "true"},
                          files={"file": ("Client Report.docx", b"PK\x03\x04docx", "application/octet-stream")})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["source"], body["format"], body["produced_in"], body["label"]) == (
        "UPLOADED", "docx", "Dradis", "Final delivered")
    assert body["is_pinned"] and body["is_current"]
    ev = (await db_session.execute(select(Evidence).where(Evidence.id == body["evidence_id"]))).scalar_one()
    assert ev.engagement_id == eng.id and ev.include_in_report is False
    assert ev.original_filename == "Client Report.docx" and ev.filename in mem_storage


async def test_mark_existing_evidence(client, db_session, make_user, authenticate_as, mem_storage):
    from tests.factories import _make_finding
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng)
    ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename="k.pdf", original_filename="old.pdf",
                  file_path="k.pdf", file_size=5)
    shot = Evidence(id=str(uuid.uuid4()), engagement_id=None, finding_id=finding.id, filename="s.png",
                    original_filename="s.png", file_path="s.png", file_size=5)
    db_session.add_all([ev, shot])
    await db_session.flush()
    r = await client.post(f"/engagements/{eng.id}/reports/mark",
                          json={"evidence_id": ev.id, "label": "v0", "produced_in": "Word"})
    assert r.status_code == 201, r.text
    assert (r.json()["source"], r.json()["format"], r.json()["filename"]) == ("UPLOADED", "pdf", "old.pdf")
    again = await client.post(f"/engagements/{eng.id}/reports/mark", json={"evidence_id": ev.id})
    assert again.status_code == 409
    # A finding's evidence isn't an engagement report file.
    assert (await client.post(f"/engagements/{eng.id}/reports/mark",
                              json={"evidence_id": shot.id})).status_code == 404


async def test_deleting_the_file_removes_the_report(client, db_session, make_user, authenticate_as, mem_storage):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    a = (await _save(client, eng.id)).json()
    b = (await _save(client, eng.id, pin=True)).json()
    r = await client.delete(f"/evidence/{b['id']}")
    assert r.status_code == 204, r.text
    db_session.expunge_all()
    left = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.engagement_id == eng.id))).scalars().all()
    # The pinned report went with its file; nothing else got pinned, the other is current.
    assert [(x.id, x.is_pinned) for x in left] == [(a["report_id"], False)]
    [item] = (await client.get(f"/engagements/{eng.id}/reports")).json()["items"]
    assert item["is_current"]


async def test_export_import_round_trip_keeps_pin(client, db_session, make_user, authenticate_as, mem_storage):
    from tests.transfer_factories import _export, _import
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng, "Exec")
    theme = await _theme(db_session, "Brand")
    authenticate_as(admin)
    settings = {"layout_id": layout.id, "report_format": "pdf", "theme_id": theme.id}
    pinned = (await _save(client, eng.id, settings=settings, pin=True, label="Final")).json()
    await _save(client, eng.id, filename="Draft.pdf")
    eng_id = eng.id
    db_session.expunge_all()

    new_id = await _import(client, await _export(client, eng_id))
    reps = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.engagement_id == new_id))).scalars().all()
    assert len(reps) == 2
    [p] = [r for r in reps if r.is_pinned]
    assert p.label == "Final" and p.layout_name == "Exec" and p.theme_id == theme.id
    new_ev = (await db_session.execute(select(Evidence).where(Evidence.id == p.evidence_id))).scalar_one()
    assert new_ev.engagement_id == new_id and new_ev.id != pinned["id"]
    # The layout was imported too: the report points at this engagement's copy.
    from models.report_layout import ReportLayout
    new_layout = (await db_session.execute(select(ReportLayout).where(
        ReportLayout.engagement_id == new_id))).scalar_one()
    assert p.layout_id == new_layout.id and p.settings["layout_id"] == new_layout.id
    assert p.created_by == admin.id


async def test_a_saved_retest_is_marked_so_it_is_never_the_next_baseline(client, db_session, make_user,
                                                                          authenticate_as, mem_storage):
    """A report whose layout has a retest block records ``retest`` in its
    settings; a plain report does not. The retest block's latest_issued
    baseline skips marked reports (else a regenerated retest letter would
    compare with itself)."""
    from models.report_layout import ReportSection
    from utils.reports.blocks.retest_results import choose_baseline
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    plain = await _layout(db_session, eng, "Full report")
    letter = await _layout(db_session, eng, "Retest letter")
    db_session.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=letter.id, block_type="retest_results",
                                 title="Retest", sort_order=0))
    await db_session.flush()
    authenticate_as(admin)
    base = {"report_format": "pdf", "exclude_severities": []}
    r1 = await _save(client, eng.id, settings={**base, "layout_id": plain.id}, filename="Full.pdf")
    r2 = await _save(client, eng.id, settings={**base, "layout_id": letter.id}, filename="Retest.pdf")
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    full = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.id == r1.json()["report_id"]))).scalar_one()
    retest = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.id == r2.json()["report_id"]))).scalar_one()
    assert "retest" not in (full.settings or {}) and retest.settings.get("retest") is True

    baselines = [{"id": full.id, "numbers": {"a": 1}, "retest": False},
                 {"id": retest.id, "numbers": {"a": 1}, "retest": True}]
    chosen, why = choose_baseline(baselines, None)
    assert chosen["id"] == full.id and why == ""
    # Pinned by id, a retest can still be the baseline.
    assert choose_baseline(baselines, retest.id)[0]["id"] == retest.id
