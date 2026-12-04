"""GET /engagements?permission=X lists only the engagements where the caller
holds X (the global New buttons and create pickers use it)."""

from __future__ import annotations

from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role


async def test_permission_filter(client, db_session, make_user, authenticate_as):
    writable = await _make_engagement(db_session)
    viewable = await _make_engagement(db_session)
    user = await make_user(role="operator")
    creator = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value, Permission.FINDING_CREATE.value])
    viewer = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value])
    await _assign(db_session, user, writable, creator)
    await _assign(db_session, user, viewable, viewer)
    await db_session.commit()
    authenticate_as(user)

    ids = lambda r: {e["id"] for e in r.json()["items"]}  # noqa: E731
    r = await client.get("/engagements")
    assert ids(r) >= {writable.id, viewable.id}
    r = await client.get("/engagements", params={"permission": "finding_create"})
    assert r.status_code == 200, r.text
    assert ids(r) == {writable.id} and r.json()["total"] == 1
    r = await client.get("/engagements", params={"permission": "not_a_permission"})
    assert r.status_code == 422


async def test_read_only_admin_gets_none_for_a_write_permission(client, db_session, make_user, authenticate_as):
    await _make_engagement(db_session)
    await db_session.commit()
    authenticate_as(await make_user(role="read_only_admin"))
    r = await client.get("/engagements", params={"permission": "finding_create"})
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 0
