"""The caller's own sign-in history and "sign out everywhere".

- /auth/me/sign-ins only ever returns sign-in events recorded against the
  caller, paged, whatever the caller's role.
- /auth/me/revoke-sessions revokes every access and refresh token issued so
  far (against the container's real Redis), records the event, and answers
  500 rather than 204 when the revocation can't be stored (Redis down)."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select


async def _event(db, user, *, event_type="login", outcome="success", minutes_ago=0, **kw):
    from models.security_event import SecurityEvent
    e = SecurityEvent(event_type=event_type, outcome=outcome, user_id=user.id if user else None,
                      username=getattr(user, "username", None) or kw.pop("username", None),
                      created_at=datetime.utcnow() - timedelta(minutes=minutes_ago), **kw)
    db.add(e)
    await db.flush()
    return e


async def test_only_the_callers_own_sign_ins(client, db_session, make_user, authenticate_as):
    me, other = await make_user(), await make_user(role="admin")
    mine = await _event(db_session, me, ip="10.0.0.1", user_agent="Firefox/133.0",
                        details={"provider": "local", "mfa": True, "method": "recovery_code"})
    await _event(db_session, me, outcome="failure", reason="invalid_credentials", minutes_ago=5)
    await _event(db_session, me, event_type="mfa_challenge", outcome="failure", reason="invalid_totp_code", minutes_ago=6)
    await _event(db_session, me, event_type="password_changed", outcome="info", minutes_ago=7)  # not a sign-in
    await _event(db_session, other, ip="10.9.9.9")
    # A failure where the typed name matched no user, and one acted on by me but about someone else.
    await _event(db_session, None, outcome="failure", username=me.username)
    await _event(db_session, other, event_type="login", actor_id=me.id)

    authenticate_as(me)
    r = await client.get("/auth/me/sign-ins")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3 and r.headers["X-Total-Count"] == "3"
    assert [i["event_type"] for i in body["items"]] == ["login", "login", "mfa_challenge"]  # newest first
    top = body["items"][0]
    assert top["id"] == mine.id and top["ip"] == "10.0.0.1" and top["user_agent"] == "Firefox/133.0"
    assert top["provider"] == "local" and top["mfa"] == "recovery_code" and top["outcome"] == "success"
    assert body["items"][1]["reason"] == "invalid_credentials"

    failed = (await client.get("/auth/me/sign-ins", params={"outcome": "failure"})).json()
    assert failed["total"] == 2 and {i["outcome"] for i in failed["items"]} == {"failure"}

    # An admin sees only their own rows here too (the Security Center is the all-users view).
    authenticate_as(other)
    theirs = (await client.get("/auth/me/sign-ins")).json()
    assert theirs["total"] == 2 and {i["ip"] for i in theirs["items"]} == {"10.9.9.9", None}


async def test_sign_ins_are_paged(client, db_session, make_user, authenticate_as):
    me = await make_user()
    for i in range(7):
        await _event(db_session, me, ip=f"10.0.0.{i}", minutes_ago=i)
    authenticate_as(me)
    first = (await client.get("/auth/me/sign-ins", params={"limit": 3})).json()
    second = (await client.get("/auth/me/sign-ins", params={"limit": 3, "skip": 3})).json()
    last = (await client.get("/auth/me/sign-ins", params={"limit": 3, "skip": 6})).json()
    assert first["total"] == 7
    ips = [i["ip"] for page in (first, second, last) for i in page["items"]]
    assert ips == [f"10.0.0.{i}" for i in range(7)]
    assert (await client.get("/auth/me/sign-ins", params={"limit": 101})).status_code == 422
    assert (await client.get("/auth/me/sign-ins", params={"outcome": "info"})).status_code == 422
    assert (await client.get("/auth/me/sign-ins", params={"sort_by": "ip"})).status_code == 422


async def test_sign_ins_need_auth(client):
    assert (await client.get("/auth/me/sign-ins")).status_code in (401, 403)
    assert (await client.post("/auth/me/revoke-sessions")).status_code in (401, 403)


async def test_sign_out_everywhere_revokes_old_tokens(client, db_session, make_user, security_events_on):
    """Real JWTs through get_current_user and /auth/refresh, against Redis."""
    from auth.jwt import create_access_token, create_refresh_token
    from models.discussion import ActivityLog
    from models.security_event import SecurityEvent

    user = await make_user()
    access = create_access_token({"sub": user.id, "role": user.role.value})
    other_device = create_access_token({"sub": user.id, "role": user.role.value})
    refresh = create_refresh_token({"sub": user.id})
    h = {"Authorization": f"Bearer {access}"}
    assert (await client.get("/auth/me", headers=h)).status_code == 200

    r = await client.post("/auth/me/revoke-sessions", headers=h)
    assert r.status_code == 204, r.text
    assert "refresh_token=" in r.headers.get("set-cookie", "")  # cleared

    assert (await client.get("/auth/me", headers=h)).status_code == 401
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {other_device}"})).status_code == 401
    client.cookies.set("refresh_token", refresh)
    try:
        assert (await client.post("/auth/refresh")).status_code == 401
    finally:
        client.cookies.clear()

    # A sign-in after the revocation works.
    fresh = create_access_token({"sub": user.id, "role": user.role.value})
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {fresh}"})).status_code == 200

    ev = (await db_session.execute(select(SecurityEvent).where(
        SecurityEvent.user_id == user.id, SecurityEvent.event_type == "sessions_revoked"))).scalars().all()
    assert len(ev) == 1 and ev[0].details == {"via": "self"} and ev[0].actor_id is None
    logs = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.user_id == user.id, ActivityLog.action == "revoked_all_sessions"))).scalars().all()
    assert len(logs) == 1


async def test_sign_out_everywhere_surfaces_redis_down(client, db_session, make_user, authenticate_as,
                                                       security_events_on, monkeypatch):
    import auth.sessions
    from models.discussion import ActivityLog
    from models.security_event import SecurityEvent
    monkeypatch.setattr(auth.sessions, "revoke_all_user_tokens", lambda user_id: False)
    user = await make_user()
    authenticate_as(user)
    r = await client.post("/auth/me/revoke-sessions")
    assert r.status_code == 500
    assert "revocation failed" in r.json()["detail"].lower()
    # Nothing claims it happened.
    assert not (await db_session.execute(select(SecurityEvent).where(
        SecurityEvent.user_id == user.id, SecurityEvent.event_type == "sessions_revoked"))).scalars().all()
    assert not (await db_session.execute(select(ActivityLog).where(
        ActivityLog.user_id == user.id, ActivityLog.action == "revoked_all_sessions"))).scalars().all()


async def test_sign_out_everywhere_keeps_api_tokens(client, db_session, make_user, authenticate_as, monkeypatch):
    import uuid
    import auth.sessions
    from models.api_token import ApiToken
    monkeypatch.setattr(auth.sessions, "revoke_all_user_tokens", lambda user_id: True)
    user = await make_user()
    tok = ApiToken(name="ci", token_hash=uuid.uuid4().hex * 2, token_prefix="rw_test", permission="ro", user_id=user.id)
    db_session.add(tok)
    await db_session.flush()
    authenticate_as(user)
    assert (await client.post("/auth/me/revoke-sessions")).status_code == 204
    active = (await db_session.execute(select(ApiToken.is_active).where(ApiToken.id == tok.id)
                                       .execution_options(populate_existing=True))).scalar_one()
    assert active is True
