"""Sidebar pins (GET/PUT /users/me/preferences) and the first-run setup
checklist (GET /admin/setup-checklist)."""

from __future__ import annotations

import uuid

import pytest

from tests.factories import _grant

PIN = {"kind": "engagement", "key": "e1", "label": "Acme external", "href": "/engagements/e1"}


@pytest.fixture(autouse=True)
def _offline_posture(monkeypatch):
    from routers import security_center

    def no_tls(*_a, **_k):
        raise ConnectionRefusedError()
    monkeypatch.setattr(security_center, "_tls_cert_days", no_tls)
    security_center._posture_cache.update(at=0.0, data=None)


# ── Preferences ─────────────────────────────────────────────────────────────

async def test_preferences_default_and_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    r = await client.get("/users/me/preferences")
    assert r.status_code == 200
    assert r.json() == {"pins": [], "setup_checklist_dismissed": False, "setup_acknowledged": [],
                        "changelog_seen_version": None}

    nav = {"kind": "nav", "key": "/stats", "label": "Stats", "href": "/stats"}
    r = await client.put("/users/me/preferences", json={"pins": [PIN, nav, PIN]})
    assert r.status_code == 200, r.text
    assert r.json()["pins"] == [PIN, nav]  # duplicate (kind, key) dropped

    # Partial: sending only the dismissal keeps the pins.
    r = await client.put("/users/me/preferences", json={"setup_checklist_dismissed": True})
    assert r.json()["pins"] == [PIN, nav] and r.json()["setup_checklist_dismissed"] is True
    assert (await client.get("/users/me/preferences")).json()["pins"] == [PIN, nav]


async def test_preferences_are_per_user(client, make_user, authenticate_as):
    a, b = await make_user(role="operator"), await make_user(role="operator")
    authenticate_as(a)
    await client.put("/users/me/preferences", json={"pins": [PIN]})
    authenticate_as(b)
    assert (await client.get("/users/me/preferences")).json()["pins"] == []


@pytest.mark.parametrize("bad", [
    {"pins": [{**PIN, "href": "https://evil.example/x"}]},
    {"pins": [{**PIN, "href": "//evil.example/x"}]},
    {"pins": [{**PIN, "href": "/\\evil.example"}]},
    {"pins": [{**PIN, "href": "javascript:alert(1)"}]},
    {"pins": [{**PIN, "href": "/x\"><script>"}]},
    {"pins": [{**PIN, "kind": "vault"}]},
    {"pins": [{**PIN, "label": "x" * 256}]},
    {"pins": [{**PIN, "key": ""}]},
    {"pins": [{**PIN, "key": f"k{i}"} for i in range(21)]},
    {"pins": [{**PIN, "extra": 1}]},
    {"setup_acknowledged": ["anything"]},
    {"changelog_seen_version": "latest"},
    {"changelog_seen_version": "2.3.0\n"},
    {"changelog_seen_version": "2.3.0-rc1"},
    {"changelog_seen_version": "v2.3.0"},
    {"changelog_seen_version": ""},
    {"changelog_seen_version": "1." * 20 + "1"},
    {"changelog_seen_version": 230},
    {"unknown": True},
])
async def test_preferences_limits(client, make_user, authenticate_as, bad):
    authenticate_as(await make_user(role="operator"))
    assert (await client.put("/users/me/preferences", json=bad)).status_code == 422


async def test_preferences_null_is_400(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.put("/users/me/preferences", json={"pins": None})).status_code == 400


async def test_malformed_stored_preferences_read_as_defaults(client, db_session, make_user, authenticate_as):
    u = await make_user(role="operator")
    u.ui_preferences = {"pins": [PIN, {"kind": "nav", "href": "javascript:x"}, "junk"],
                        "setup_checklist_dismissed": "yes", "setup_acknowledged": ["backups", "x"],
                        "changelog_seen_version": "<script>"}
    await db_session.flush()
    authenticate_as(u)
    assert (await client.get("/users/me/preferences")).json() == {
        "pins": [PIN], "setup_checklist_dismissed": False, "setup_acknowledged": ["backups"],
        "changelog_seen_version": None}


async def test_changelog_seen_version_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    await client.put("/users/me/preferences", json={"pins": [PIN]})
    r = await client.put("/users/me/preferences", json={"changelog_seen_version": "2.3.0"})
    assert r.status_code == 200, r.text
    # Partial: the pins stay, and a later pins write keeps the version.
    assert r.json()["pins"] == [PIN] and r.json()["changelog_seen_version"] == "2.3.0"
    r = await client.put("/users/me/preferences", json={"pins": []})
    assert r.json()["changelog_seen_version"] == "2.3.0"
    assert (await client.put("/users/me/preferences", json={"changelog_seen_version": None})).status_code == 400


# ── Setup checklist ─────────────────────────────────────────────────────────

async def test_checklist_gate(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.get("/admin/setup-checklist")).status_code == 403
    # Delegated by permission, not role.
    viewer = await make_user(role="operator")
    await _grant(db_session, viewer, "view_security_center")
    authenticate_as(viewer)
    assert (await client.get("/admin/setup-checklist")).status_code == 200
    authenticate_as(await make_user(role="read_only_admin"))
    assert (await client.get("/admin/setup-checklist")).status_code == 200


async def test_checklist_derives_from_data(client, db_session, make_user, authenticate_as, monkeypatch):
    from models.auth_settings import AuthSetting
    from models.client import Client
    from tests.factories import _make_engagement

    monkeypatch.setenv("FRONTEND_URL", "https://localhost")
    monkeypatch.delenv("DOMAIN_NAME", raising=False)
    admin = await make_user(role="admin", username=f"setup_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    data = (await client.get("/admin/setup-checklist")).json()
    steps = {s["id"]: s for s in data["steps"]}
    assert list(steps) == ["default_password", "admin_mfa", "secrets", "site_url", "tls_cert", "smtp",
                           "invite_team", "first_client", "first_engagement", "backups"]
    assert data["total"] == 10 and data["done"] == sum(s["done"] for s in data["steps"])
    assert data["dismissed"] is False
    assert steps["admin_mfa"]["done"] is False          # posture: admin without 2FA
    assert steps["site_url"]["done"] is False           # localhost
    assert steps["tls_cert"]["done"] is False           # nginx unreachable in tests
    assert steps["backups"] == {**steps["backups"], "done": False, "manual": True}
    assert all(s["href"].startswith("/") for s in data["steps"])

    monkeypatch.setenv("FRONTEND_URL", "https://redwire.example.com")
    for k, v in (("smtp_enabled", "true"), ("smtp_host", "mail.example.com")):
        existing = await db_session.get(AuthSetting, k)
        if existing:
            existing.value = v
        else:
            db_session.add(AuthSetting(key=k, value=v))
    db_session.add(Client(id=str(uuid.uuid4()), name=f"C-{uuid.uuid4().hex[:6]}", created_by=admin.id))
    await _make_engagement(db_session, created_by=admin.id)
    await make_user(role="operator")
    await db_session.flush()
    assert (await client.put("/users/me/preferences", json={"setup_acknowledged": ["backups"],
                                                            "setup_checklist_dismissed": True})).status_code == 200
    data = (await client.get("/admin/setup-checklist")).json()
    steps = {s["id"]: s for s in data["steps"]}
    for sid in ("site_url", "smtp", "invite_team", "first_client", "first_engagement", "backups"):
        assert steps[sid]["done"] is True, steps[sid]
    assert data["dismissed"] is True


async def test_checklist_backups_from_marker(client, db_session, make_user, authenticate_as):
    import json
    from datetime import datetime, timedelta
    from models.auth_settings import AuthSetting
    from utils import backup_marker

    authenticate_as(await make_user(role="admin"))
    step = lambda d: next(s for s in d["steps"] if s["id"] == "backups")  # noqa: E731
    row = await db_session.get(AuthSetting, backup_marker.KEY_BACKUP)
    if row is None:
        row = AuthSetting(key=backup_marker.KEY_BACKUP)
        db_session.add(row)
    row.value = json.dumps({"at": (datetime.utcnow() - timedelta(days=30)).isoformat(), "name": "x", "bytes": 1})
    await db_session.flush()
    assert step((await client.get("/admin/setup-checklist")).json())["done"] is False  # stale
    row.value = json.dumps({"at": datetime.utcnow().isoformat(), "name": "x", "bytes": 1})
    await db_session.flush()
    s = step((await client.get("/admin/setup-checklist")).json())
    assert s["done"] is True and s["detail"].startswith("Last full backup")
