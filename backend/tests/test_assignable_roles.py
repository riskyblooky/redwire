"""Whoever holds engagement_manage_members on an engagement can list the
roles to hand out there; the admin role list needs the global
manage_engagement_roles, so the team dialog showed no roles to them."""

from __future__ import annotations

from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role


async def test_member_manager_lists_roles_and_changes_the_team(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    manager, editor, newcomer = await make_user(), await make_user(), await make_user()
    manage = await _make_engagement_role(db_session, ["engagement_view", "engagement_manage_members"])
    edit = await _make_engagement_role(db_session, ["engagement_view", "engagement_edit"])
    await _assign(db_session, manager, eng, manage)
    await _assign(db_session, editor, eng, edit)
    await db_session.commit()

    authenticate_as(manager)
    assert (await client.get("/admin/permissions/engagement-roles")).status_code == 403
    r = await client.get(f"/engagements/{eng.id}/assignable-roles")
    assert r.status_code == 200
    ids = {row["id"] for row in r.json()}
    assert {manage.id, edit.id} <= ids
    r = await client.put(f"/engagements/{eng.id}", json={"assignments": [
        {"user_id": manager.id, "role_id": manage.id},
        {"user_id": newcomer.id, "role_id": edit.id}]})
    assert r.status_code == 200, r.text

    authenticate_as(editor)
    assert (await client.get(f"/engagements/{eng.id}/assignable-roles")).status_code == 403


async def test_team_only_change_needs_only_manage_members(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    manager = await make_user()
    role = await _make_engagement_role(db_session, ["engagement_view", "engagement_manage_members"])
    await _assign(db_session, manager, eng, role)
    await db_session.commit()
    authenticate_as(manager)
    r = await client.put(f"/engagements/{eng.id}", json={"name": "Renamed",
                                                         "assignments": [{"user_id": manager.id, "role_id": role.id}]})
    assert r.status_code == 403, "anything beyond the team still needs engagement_edit"
    r = await client.put(f"/engagements/{eng.id}", json={})
    assert r.status_code == 403, "an empty body is not a team change"
