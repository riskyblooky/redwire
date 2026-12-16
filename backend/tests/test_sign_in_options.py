"""GET /auth/sign-in-options: the public flags the sign-in pages use to hide
"Forgot password?" and "Register".

- unauthenticated, two booleans and nothing else;
- password reset follows SMTP (enabled + host + from address);
- registration follows whether any code can still be redeemed (active,
  unexpired, uses left);
- the answer is cached briefly, and the writes that change it invalidate.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete, update

from models.auth_settings import AuthSetting
from models.registration_code import RegistrationCode
from utils import sign_in_options as sio


@pytest.fixture(autouse=True)
def _fresh_cache():
    sio.invalidate()
    yield
    sio.invalidate()


async def _smtp(db, **values):
    await db.execute(delete(AuthSetting).where(AuthSetting.key.like("smtp_%")))
    for k, v in values.items():
        db.add(AuthSetting(key=f"smtp_{k}", value=v))
    await db.flush()


async def _no_codes(db):
    await db.execute(update(RegistrationCode).values(is_active=False))
    await db.flush()


async def _code(db, code="SIO-TEST-0001", **kw):
    row = RegistrationCode(code=code, **{"max_uses": 1, "used_count": 0, "is_active": True, **kw})
    db.add(row)
    await db.flush()
    return row


async def _get(client):
    sio.invalidate()
    r = await client.get("/auth/sign-in-options")
    assert r.status_code == 200, r.text
    return r.json()


async def test_public_and_exactly_two_booleans(client, db_session):
    await _smtp(db_session, enabled="true", host="mail.internal.example", from_email="rw@example.com",
                password="hunter2")
    await _no_codes(db_session)
    await _code(db_session, max_uses=5, used_count=1)
    r = await client.get("/auth/sign-in-options")  # no Authorization header
    assert r.status_code == 200
    body = r.json()
    assert body == {"password_reset_available": True, "registration_available": True}
    raw = r.text
    for leak in ("mail.internal.example", "rw@example.com", "hunter2", "SIO-TEST", "5", "1"):
        assert leak not in raw


@pytest.mark.parametrize("cfg,expected", [
    ({}, False),
    ({"enabled": "false", "host": "smtp.example.com", "from_email": "a@example.com"}, False),
    ({"enabled": "true", "host": "", "from_email": "a@example.com"}, False),
    ({"enabled": "true", "host": "smtp.example.com", "from_email": ""}, False),
    ({"enabled": "true", "host": "   ", "from_email": "a@example.com"}, False),
    ({"enabled": "TRUE", "host": "smtp.example.com", "from_email": "a@example.com"}, True),
])
async def test_password_reset_follows_smtp(client, db_session, cfg, expected):
    await _smtp(db_session, **cfg)
    assert (await _get(client))["password_reset_available"] is expected


async def test_registration_closed_without_codes(client, db_session):
    await _no_codes(db_session)
    assert (await _get(client))["registration_available"] is False


async def test_registration_open_with_a_usable_code(client, db_session):
    await _no_codes(db_session)
    await _code(db_session)
    assert (await _get(client))["registration_available"] is True


async def test_registration_open_with_a_future_expiry(client, db_session):
    await _no_codes(db_session)
    await _code(db_session, expires_at=datetime.utcnow() + timedelta(days=1))
    assert (await _get(client))["registration_available"] is True


@pytest.mark.parametrize("kw", [
    {"is_active": False},
    {"used_count": 1, "max_uses": 1},
    {"used_count": 3, "max_uses": 2},
    {"expires_at": datetime(2000, 1, 1)},
])
async def test_unusable_codes_do_not_open_registration(client, db_session, kw):
    await _no_codes(db_session)
    await _code(db_session, **kw)
    assert (await _get(client))["registration_available"] is False


async def test_answer_is_cached_until_invalidated(client, db_session):
    await _no_codes(db_session)
    sio.invalidate()
    assert (await client.get("/auth/sign-in-options")).json()["registration_available"] is False
    await _code(db_session)
    # Within the TTL the cached answer stands ...
    assert (await client.get("/auth/sign-in-options")).json()["registration_available"] is False
    # ... until a write invalidates it.
    sio.invalidate()
    assert (await client.get("/auth/sign-in-options")).json()["registration_available"] is True


async def test_registering_with_the_last_use_closes_registration(client, db_session):
    await _no_codes(db_session)
    await _code(db_session, code="SIO-LAST-USE")
    assert (await _get(client))["registration_available"] is True
    r = await client.post("/auth/register", json={
        "username": "siolastuse", "email": "siolastuse@example.com",
        "password": "abcd1234!", "registration_code": "SIO-LAST-USE",
    }, headers={"X-Real-IP": "10.9.8.7-sio"})
    assert r.status_code == 201, r.text
    # register invalidated the cache, so this read is fresh without a manual reset
    assert (await client.get("/auth/sign-in-options")).json()["registration_available"] is False


async def test_register_still_refuses_without_a_code_when_codes_exist(client, db_session):
    # Hiding the link is cosmetic: the register endpoint keeps its own check.
    await _no_codes(db_session)
    await _code(db_session)
    r = await client.post("/auth/register", json={
        "username": "sionocode", "email": "sionocode@example.com", "password": "abcd1234!",
    }, headers={"X-Real-IP": "10.9.8.8-sio"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Registration failed"


async def test_route_is_get_only_and_has_no_auth_dependency():
    from fastapi.routing import APIRoute
    from main import app
    from auth import get_current_user
    routes = [r for r in app.routes if isinstance(r, APIRoute) and r.path == "/auth/sign-in-options"]
    assert len(routes) == 1 and routes[0].methods == {"GET"}
    deps = {d.call for d in routes[0].dependant.dependencies}
    assert get_current_user not in deps
