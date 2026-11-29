"""What the team-lead role used to grant by name now comes from group
permissions: the calendar (calendar_* and calendar_manage_ooo for anyone's
out-of-office), other users' skill profiles (view_all_skill_profiles), the
dashboard widgets' vault / notification tables (view_sensitive_widget_data),
and every infra vault item regardless of its ACL (view_all_infra_vault /
manage_all_infra_vault). The team-lead role alone gets none of them. Admins
get all of them, and read-only admins the view ones. The 1.9.5 migration
puts the team leads of the upgrade into a group holding them."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest

from tests.test_security_center import _grant


@pytest.fixture
def as_user(db_session, make_user, authenticate_as):
    async def _as(role="operator", *perms):
        u = await make_user(role=role)
        if perms:
            await _grant(db_session, u, *perms)
            await db_session.commit()
        authenticate_as(u)
        return u
    return _as


def _event(**kw):
    start = datetime.utcnow() + timedelta(days=1)
    return {"title": "x", "start_time": start.isoformat(), "end_time": (start + timedelta(hours=1)).isoformat(), **kw}


async def test_calendar(client, as_user):
    await as_user("team_lead")
    assert (await client.get("/calendar/events")).status_code == 403, "the role alone no longer opens it"
    assert (await client.post("/calendar/events", json=_event())).status_code == 403
    await as_user("read_only_admin")
    assert (await client.get("/calendar/events")).status_code == 200

    owner = await as_user("operator")
    ooo = (await client.post("/calendar/events", json=_event(event_type="OOO"))).json()
    assert ooo["created_by"] == owner.id
    await as_user("operator", "calendar_view", "calendar_edit", "calendar_delete")
    assert (await client.put(f"/calendar/events/{ooo['id']}", json={"title": "y"})).status_code == 403, \
        "calendar_edit doesn't reach someone else's out-of-office"
    assert (await client.delete(f"/calendar/events/{ooo['id']}")).status_code == 403
    await as_user("operator", "calendar_manage_ooo")
    assert (await client.put(f"/calendar/events/{ooo['id']}", json={"title": "y"})).status_code == 200
    assert (await client.delete(f"/calendar/events/{ooo['id']}")).status_code == 204


async def test_skill_profiles(client, make_user, as_user):
    other = await make_user()
    await as_user("team_lead")
    assert (await client.get(f"/skills/users/{other.id}")).status_code == 403
    me = await as_user("team_lead")
    assert (await client.get(f"/skills/users/{me.id}")).status_code == 200, "your own profile is always open"
    await as_user("read_only_admin")
    assert (await client.get(f"/skills/users/{other.id}")).status_code == 200
    await as_user("operator", "view_all_skill_profiles")
    assert (await client.get(f"/skills/users/{other.id}")).status_code == 200


async def test_sensitive_widget_tables(client, as_user):
    q = {"table": "vault_items", "group_by": "item_type"}
    await as_user("team_lead", "manage_dashboard_widgets")
    r = await client.post("/dashboard/widgets/query-preview", json=q)
    assert r.status_code == 403 and "view_sensitive_widget_data" in r.text
    await as_user("operator", "manage_dashboard_widgets", "view_sensitive_widget_data")
    assert (await client.post("/dashboard/widgets/query-preview", json=q)).status_code == 200


async def test_infra_vault_bypass(client, as_user):
    item = str(uuid.uuid4())

    async def access():
        return (await client.get(f"/infra/items/{item}/vault/check-access")).json()

    await as_user("team_lead")
    assert (await access())["has_access"] is False, "the role alone no longer passes the ACL"
    await as_user("read_only_admin")
    assert await access() == {"has_access": True, "can_manage": False}
    await as_user("operator", "view_all_infra_vault")
    assert await access() == {"has_access": True, "can_manage": False}
    await as_user("operator", "manage_all_infra_vault")
    assert await access() == {"has_access": True, "can_manage": True}
    await as_user("admin")
    assert await access() == {"has_access": True, "can_manage": True}
