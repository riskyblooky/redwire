"""The Operators table (admin console): server-side filters and sort on
/admin/users, the summary counts, the CSV export (no secrets, same gate as
the list) and the bulk actions (each on its single-user permission, never
on yourself, never the last admin, sessions revoked, audited)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from tests.factories import _grant, _group, _join


def _tok():
    return uuid.uuid4().hex[:8]


async def _events(db, event_type):
    from models.security_event import SecurityEvent
    return (await db.execute(select(SecurityEvent).where(SecurityEvent.event_type == event_type))).scalars().all()


@pytest.fixture
def revoked(monkeypatch):
    """Record the user ids whose sessions were revoked (Redis stays out)."""
    import auth.sessions
    calls: list[str] = []
    monkeypatch.setattr(auth.sessions, "revoke_all_user_tokens", lambda uid: calls.append(uid) or True)
    return calls


async def _seed(db_session, make_user, t):
    now = datetime.utcnow()
    g = await _group(db_session)
    a = await make_user(username=f"{t}-a", totp_enabled=True, last_active=now)
    b = await make_user(username=f"{t}-b", auth_provider="ldap", is_active=False, last_active=now - timedelta(hours=2))
    c = await make_user(username=f"{t}-c", auth_provider="saml")
    c.last_active = None  # the column defaults to now on insert
    await _join(db_session, a, g)
    await _join(db_session, c, g)
    await db_session.commit()
    return g, a, b, c


async def _names(client, **params):
    r = await client.get("/admin/users", params=params)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == len(body["items"])
    return [u["username"] for u in body["items"]]


async def test_filters(client, db_session, make_user, authenticate_as):
    t = _tok()
    g, a, b, c = await _seed(db_session, make_user, t)
    authenticate_as(await make_user(role="admin"))
    q = {"q": t, "sort_by": "username", "sort_order": "asc"}
    assert await _names(client, **q) == [a.username, b.username, c.username]
    assert await _names(client, **q, is_active="false") == [b.username]
    assert await _names(client, **q, is_active="true") == [a.username, c.username]
    assert await _names(client, **q, online="true") == [a.username]
    assert await _names(client, **q, online="false") == [b.username, c.username]
    assert await _names(client, **q, auth_provider="ldap") == [b.username]
    assert await _names(client, **q, auth_provider="saml") == [c.username]
    assert await _names(client, **q, totp_enabled="true") == [a.username]
    assert await _names(client, **q, totp_enabled="false") == [b.username, c.username]
    assert await _names(client, **q, group_id=g.id) == [a.username, c.username]
    assert await _names(client, **q, group_id=g.id, online="false") == [c.username]


async def test_rows_carry_2fa_and_provider(client, db_session, make_user, authenticate_as):
    t = _tok()
    _, a, b, _c = await _seed(db_session, make_user, t)
    authenticate_as(await make_user(role="admin"))
    rows = {u["username"]: u for u in (await client.get("/admin/users", params={"q": t})).json()["items"]}
    assert rows[a.username]["totp_enabled"] is True and rows[a.username]["auth_provider"] == "local"
    assert rows[b.username]["auth_provider"] == "ldap"


@pytest.mark.parametrize("key", ["is_active", "auth_provider", "totp_enabled", "username", "last_active"])
async def test_sort_keys(key, client, db_session, make_user, authenticate_as):
    t = _tok()
    await _seed(db_session, make_user, t)
    authenticate_as(await make_user(role="admin"))
    asc = await _names(client, q=t, sort_by=key, sort_order="asc")
    desc = await _names(client, q=t, sort_by=key, sort_order="desc")
    assert len(asc) == 3 and sorted(asc) == sorted(desc)
    if key in ("auth_provider", "username"):
        assert asc == list(reversed(desc))
    assert (await client.get("/admin/users", params={"sort_by": "hashed_password"})).status_code == 422


async def test_summary_counts(client, db_session, make_user, authenticate_as):
    await _seed(db_session, make_user, _tok())
    authenticate_as(await make_user(role="admin", last_active=datetime.utcnow()))
    r = await client.get("/admin/users/summary")
    assert r.status_code == 200, r.text
    assert r.json() == {"total": 4, "online": 2, "admins": 1}


async def test_summary_and_export_need_view_all_users(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.get("/admin/users/summary")).status_code == 403
    assert (await client.get("/admin/users/export")).status_code == 403


async def test_export_is_the_filtered_list_without_secrets(client, db_session, make_user, authenticate_as):
    t = _tok()
    g, a, _b, c = await _seed(db_session, make_user, t)
    authenticate_as(await make_user(role="read_only_admin"))
    r = await client.get("/admin/users/export", params={"q": t, "group_id": g.id, "sort_by": "username"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["username"] for x in rows] == [a.username, c.username]
    assert rows[0]["two_factor"] == "on" and rows[1]["auth_provider"] == "saml"
    assert rows[0]["groups"] == g.name and rows[0]["online"] == "yes"
    header = set(rows[0])
    for secret in ("hashed_password", "password", "totp_secret", "recovery_codes", "token"):
        assert not any(secret in h for h in header), header
    assert "$2b$" not in r.text  # no bcrypt hash anywhere


async def test_export_neutralises_formulas(client, db_session, make_user, authenticate_as):
    t = _tok()
    await make_user(username=f"{t}-f", full_name="=HYPERLINK(\"http://x\")")
    authenticate_as(await make_user(role="admin"))
    rows = list(csv.DictReader(io.StringIO((await client.get("/admin/users/export", params={"q": t})).text)))
    assert rows[0]["full_name"].startswith("'=")


# ── bulk ────────────────────────────────────────────────────────────────


async def _bulk(client, action, ids, **extra):
    return await client.post("/admin/users/bulk", json={"action": action, "user_ids": ids, **extra})


async def test_bulk_group_add_and_remove(client, db_session, make_user, authenticate_as, security_events_on):
    from models.group import user_groups
    admin = await make_user(role="admin")
    g = await _group(db_session)
    a, b = await make_user(), await make_user()
    await _join(db_session, b, g)
    authenticate_as(admin)

    r = await _bulk(client, "add_group", [a.id, b.id], group_id=g.id)
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == [a.id]
    assert [s["reason"] for s in r.json()["skipped"]] == ["Already in the group"]
    members = set((await db_session.execute(select(user_groups.c.user_id)
                                            .where(user_groups.c.group_id == g.id))).scalars())
    assert members == {a.id, b.id}

    r = await _bulk(client, "remove_group", [a.id, b.id, admin.id], group_id=g.id)
    assert r.status_code == 200, r.text
    assert sorted(r.json()["updated"]) == sorted([a.id, b.id])
    assert r.json()["skipped"][0]["user_id"] == admin.id  # never yourself
    members = set((await db_session.execute(select(user_groups.c.user_id)
                                            .where(user_groups.c.group_id == g.id))).scalars())
    assert not members
    evs = await _events(db_session, "user_updated")
    assert len(evs) == 3 and all(e.details["via"] == "bulk" and "groups" in e.details["changes"] for e in evs)

    assert (await _bulk(client, "add_group", [a.id])).status_code == 422
    assert (await _bulk(client, "add_group", [a.id], group_id=str(uuid.uuid4()))).status_code == 404


async def test_bulk_disable_enable(client, db_session, make_user, authenticate_as, revoked, security_events_on):
    from models.user import User
    admin = await make_user(role="admin")
    a, b = await make_user(), await make_user()
    authenticate_as(admin)

    r = await _bulk(client, "disable", [a.id, b.id, admin.id])
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(body["updated"]) == sorted([a.id, b.id])
    assert body["skipped"] == [{"user_id": admin.id, "username": admin.username, "reason": "Your own account"}]
    assert sorted(revoked) == sorted([a.id, b.id])  # sessions ended with the disable
    actives = dict((await db_session.execute(select(User.id, User.is_active)
                                             .where(User.id.in_([a.id, b.id, admin.id])))).all())
    assert actives == {a.id: False, b.id: False, admin.id: True}
    evs = await _events(db_session, "user_updated")
    assert {e.user_id for e in evs} == {a.id, b.id}
    assert all(e.details["sessions_revoked"] is True and e.details["changes"]["is_active"]["new"] is False
               for e in evs)

    r = await _bulk(client, "enable", [a.id, admin.id])
    assert r.json()["updated"] == [a.id]
    assert r.json()["skipped"][0]["reason"] == "Already enabled"


async def test_bulk_disable_keeps_the_last_admin(client, db_session, make_user, authenticate_as, revoked,
                                                  monkeypatch):
    from sqlalchemy import update
    from models.user import User, UserRole
    import routers.admin as admin_router
    # An admin caller is never its own target, so it always remains; and a
    # delegated manager can't touch an admin (ceiling). The guard stands on
    # its own anyway: lift the ceiling and let a manager try.
    async def _no_ceiling(*_a, **_k):
        return None
    monkeypatch.setattr(admin_router, "_guard_user_admin_action", _no_ceiling)
    last = await make_user(role="admin")
    await db_session.execute(update(User).where(User.role == UserRole.ADMIN, User.id != last.id)
                             .values(is_active=False))
    mgr = await make_user()
    await _grant(db_session, mgr, "manage_users")
    await db_session.commit()
    authenticate_as(mgr)
    r = await _bulk(client, "disable", [last.id])
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == []
    assert "only active admin" in r.json()["skipped"][0]["reason"]
    assert revoked == []

    second = await make_user(role="admin")
    r = await _bulk(client, "disable", [last.id, second.id])  # both would leave none
    assert r.json()["updated"] == []
    r = await _bulk(client, "disable", [last.id])  # `second` remains
    assert r.json()["updated"] == [last.id]
    assert revoked == [last.id]


async def test_bulk_revoke_sessions(client, db_session, make_user, authenticate_as, revoked, security_events_on):
    mgr = await make_user()
    await _grant(db_session, mgr, "manage_security_center")
    a, admin = await make_user(), await make_user(role="admin")
    await db_session.commit()
    authenticate_as(mgr)
    r = await _bulk(client, "revoke_sessions", [a.id, admin.id, mgr.id])
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == [a.id]
    reasons = {s["user_id"]: s["reason"] for s in r.json()["skipped"]}
    assert reasons[mgr.id] == "Your own account"
    assert "admin" in reasons[admin.id]  # outside the user-manager ceiling
    assert revoked == [a.id]
    (ev,) = await _events(db_session, "sessions_revoked")
    assert ev.user_id == a.id and ev.actor_id == mgr.id and ev.details == {"via": "bulk"}


async def test_bulk_revoke_failure_is_a_500(client, db_session, make_user, authenticate_as, monkeypatch):
    import auth.sessions
    monkeypatch.setattr(auth.sessions, "revoke_all_user_tokens", lambda uid: False)
    authenticate_as(await make_user(role="admin"))
    a = await make_user()
    r = await _bulk(client, "disable", [a.id])
    assert r.status_code == 500 and "revocation failed" in r.json()["detail"]
    await db_session.refresh(a)
    assert a.is_active is False  # the disable stands; the caller retries the sign-out


@pytest.mark.parametrize("action,perm", [
    ("disable", "manage_users"), ("enable", "manage_users"), ("add_group", "manage_users"),
    ("remove_group", "manage_users"), ("revoke_sessions", "manage_security_center"),
])
async def test_bulk_permission_gates(action, perm, client, db_session, make_user, authenticate_as, revoked):
    g = await _group(db_session)
    target = await make_user(is_active=action != "enable")
    if action == "remove_group":
        await _join(db_session, target, g)
    other_perm = "manage_security_center" if perm == "manage_users" else "manage_users"
    without = await make_user()
    await _grant(db_session, without, "view_all_users", other_perm)
    with_ = await make_user()
    await _grant(db_session, with_, perm)
    await db_session.commit()
    extra = {"group_id": g.id} if "group" in action else {}

    authenticate_as(without)
    assert (await _bulk(client, action, [target.id], **extra)).status_code == 403
    authenticate_as(await make_user(role="read_only_admin"))
    assert (await _bulk(client, action, [target.id], **extra)).status_code == 403
    authenticate_as(with_)
    r = await _bulk(client, action, [target.id], **extra)
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == [target.id]


async def test_bulk_add_group_respects_grant_ceiling(client, db_session, make_user, authenticate_as):
    mgr = await make_user()
    await _grant(db_session, mgr, "manage_users")
    rich = await _group(db_session, "manage_site_settings")
    a = await make_user()
    await db_session.commit()
    authenticate_as(mgr)
    r = await _bulk(client, "add_group", [a.id], group_id=rich.id)
    assert r.status_code == 200 and r.json()["updated"] == []
    assert "permissions you do not hold" in r.json()["skipped"][0]["reason"]


def test_bulk_ids_capped():
    from pydantic import ValidationError
    from schemas._field_limits import ID_LIST
    from schemas.admin import AdminUserBulkAction
    AdminUserBulkAction(action="enable", user_ids=[str(uuid.uuid4()) for _ in range(ID_LIST)])
    with pytest.raises(ValidationError):
        AdminUserBulkAction(action="enable", user_ids=[str(uuid.uuid4()) for _ in range(ID_LIST + 1)])
    with pytest.raises(ValidationError):
        AdminUserBulkAction(action="enable", user_ids=[])
    with pytest.raises(ValidationError):
        AdminUserBulkAction(action="delete", user_ids=["x"])
