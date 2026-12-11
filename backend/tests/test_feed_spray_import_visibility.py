"""Spray-campaign and scan-import rows in an engagement's activity follow
the permission of the data they describe (vault_view, asset_view), like
every other record type; they needed only engagement_view."""

from __future__ import annotations

import uuid

from tests.factories import _assign, _make_engagement, _make_engagement_role


async def test_spray_and_import_rows_need_their_view_permission(client, db_session, make_user, authenticate_as):
    from models.discussion import ActivityLog
    eng = await _make_engagement(db_session)
    for rtype in ("spray", "import", "engagement"):
        db_session.add(ActivityLog(engagement_id=eng.id, action=f"created_{rtype}", resource_type=rtype,
                                   resource_id=str(uuid.uuid4()), resource_name=f"{rtype} name"))
    plain, full = await make_user(), await make_user()
    await _assign(db_session, plain, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await _assign(db_session, full, eng, await _make_engagement_role(
        db_session, ["engagement_view", "vault_view", "asset_view"]))
    await db_session.commit()

    # The feed shows content types by default; ask for these explicitly.
    for path, extra in (("/discussions/activity", {}),
                        ("/discussions/activity/feed", {"resource_types": "spray,import,engagement"})):
        params = {"engagement_id": eng.id, **extra}
        authenticate_as(plain)
        rows = (await client.get(path, params=params)).json()["items"]
        assert [r["resource_type"] for r in rows] == ["engagement"], path
        authenticate_as(full)
        rows = (await client.get(path, params=params)).json()["items"]
        assert sorted(r["resource_type"] for r in rows) == ["engagement", "import", "spray"], path


async def test_report_rows_need_report_view(client, db_session, make_user, authenticate_as):
    """Report generation entries name the layout and carry the file's hash;
    layouts are read under report_view, so their activity is too."""
    from models.discussion import ActivityLog
    eng = await _make_engagement(db_session)
    for rtype in ("report", "report_layout", "engagement"):
        db_session.add(ActivityLog(engagement_id=eng.id, action=f"generated_{rtype}", resource_type=rtype,
                                   resource_id=str(uuid.uuid4()), resource_name=f"{rtype} name"))
    plain, reader = await make_user(), await make_user()
    await _assign(db_session, plain, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await _assign(db_session, reader, eng, await _make_engagement_role(db_session, ["engagement_view", "report_view"]))
    await db_session.commit()

    params = {"engagement_id": eng.id}
    authenticate_as(plain)
    assert [r["resource_type"] for r in (await client.get("/discussions/activity", params=params)).json()["items"]] == ["engagement"]
    authenticate_as(reader)
    got = sorted(r["resource_type"] for r in (await client.get("/discussions/activity", params=params)).json()["items"])
    assert got == ["engagement", "report", "report_layout"]
