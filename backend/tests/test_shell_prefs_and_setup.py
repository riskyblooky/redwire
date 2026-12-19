"""Sidebar pins (GET/PUT /users/me/preferences) and the first-run setup
checklist (GET /admin/setup-checklist)."""

from __future__ import annotations

import uuid

import pytest

from tests.factories import _grant

PIN = {"kind": "engagement", "key": "e1", "label": "Acme external", "href": "/engagements/e1"}

NOTE_PIN = {"kind": "note", "key": "n1", "label": "Recon notes",
            "href": "/engagements/e1?tab=notes&noteId=n1", "engagement_name": "Acme external"}


def out(*pins):
    """Pins as the response returns them (engagement_name always present)."""
    return [{"engagement_name": None, **p} for p in pins]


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
                        "changelog_seen_version": None, "collapsed_sections": [],
                        "list_paging": "pages", "dashboard_quick_actions": ["finding", "asset"]}

    nav = {"kind": "nav", "key": "/stats", "label": "Stats", "href": "/stats"}
    r = await client.put("/users/me/preferences", json={"pins": [PIN, nav, PIN]})
    assert r.status_code == 200, r.text
    assert r.json()["pins"] == out(PIN, nav)  # duplicate (kind, key) dropped

    # Partial: sending only the dismissal keeps the pins.
    r = await client.put("/users/me/preferences", json={"setup_checklist_dismissed": True})
    assert r.json()["pins"] == out(PIN, nav) and r.json()["setup_checklist_dismissed"] is True
    assert (await client.get("/users/me/preferences")).json()["pins"] == out(PIN, nav)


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
    {"pins": [{**PIN, "kind": "report"}]},
    {"pins": [{**NOTE_PIN, "engagement_name": "x" * 256}]},
    {"pins": [{**NOTE_PIN, "engagement_name": ""}]},
    {"pins": [{**NOTE_PIN, "engagement_name": 5}]},
    {"pins": [{**PIN, "engagement_name": "Acme"}]},  # an engagement has no engagement line
    {"pins": [{**PIN, "kind": "nav", "engagement_name": "Acme"}]},
    {"collapsed_sections": ["work", "nowhere"]},
    {"collapsed_sections": ["More"]},
    {"collapsed_sections": "work"},
    {"collapsed_sections": ["work"] * 8},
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
    {"list_paging": "scroll"},
    {"list_paging": ""},
    {"list_paging": True},
    {"dashboard_quick_actions": ["finding", "asset", "testcase", "note"]},
    {"dashboard_quick_actions": ["finding", "finding"]},
    {"dashboard_quick_actions": ["report"]},
    {"dashboard_quick_actions": ["FINDING"]},
    {"dashboard_quick_actions": "finding"},
    {"dashboard_quick_actions": [{"id": "finding"}]},
])
async def test_preferences_limits(client, make_user, authenticate_as, bad):
    authenticate_as(await make_user(role="operator"))
    assert (await client.put("/users/me/preferences", json=bad)).status_code == 422


async def test_record_pins_engagement_name_and_order(client, make_user, authenticate_as):
    """Every pinnable record kind round-trips with its engagement line, in the
    order sent (the sidebar's drag / move up-down writes the reordered list)."""
    authenticate_as(await make_user(role="operator"))
    pins = [
        NOTE_PIN,
        {"kind": "vault_item", "key": "v1", "label": "DA creds",
         "href": "/engagements/e1?tab=vault&vaultItemId=v1", "engagement_name": "Acme external"},
        {"kind": "asset", "key": "a1", "label": "dc01", "href": "/assets/a1", "engagement_name": "x" * 255},
        {"kind": "evidence", "key": "ev1", "label": "shot.png", "href": "/engagements/e1/evidence/ev1",
         "engagement_name": "Acme external"},
        {"kind": "cleanup", "key": "c1", "label": "Implant on dc01",
         "href": "/engagements/e1?tab=cleanup&cleanupId=c1", "engagement_name": "Acme external"},
        {"kind": "finding", "key": "f1", "label": "SQLi", "href": "/findings/f1"},  # no engagement line: fine
        PIN,
    ]
    r = await client.put("/users/me/preferences", json={"pins": pins})
    assert r.status_code == 200, r.text
    assert r.json()["pins"] == out(*pins)
    reordered = [pins[-1], *pins[:-1]]
    r = await client.put("/users/me/preferences", json={"pins": reordered})
    assert r.json()["pins"] == out(*reordered)
    assert (await client.get("/users/me/preferences")).json()["pins"] == out(*reordered)


async def test_collapsed_sections_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    r = await client.put("/users/me/preferences", json={"collapsed_sections": ["recent", "work", "pinned", "work"]})
    assert r.status_code == 200, r.text
    # Sidebar order, once each.
    assert r.json()["collapsed_sections"] == ["pinned", "work", "recent"]
    # Partial: a pins write keeps them, and they keep the pins.
    await client.put("/users/me/preferences", json={"pins": [PIN]})
    r = await client.put("/users/me/preferences", json={"collapsed_sections": []})
    assert r.json()["collapsed_sections"] == [] and r.json()["pins"] == out(PIN)
    assert (await client.put("/users/me/preferences", json={"collapsed_sections": None})).status_code == 400


async def test_pin_ops_apply_to_the_stored_list(client, make_user, authenticate_as):
    """D5: pin edits are operations (POST /users/me/preferences/ops) applied to the list as stored, so a
    second browser's pin isn't wiped by this one's stale copy."""
    authenticate_as(await make_user(role="operator"))
    nav = {"kind": "nav", "key": "/stats", "label": "Stats", "href": "/stats"}
    patch = lambda *ops: client.post("/users/me/preferences/ops", json={"ops": list(ops)})  # noqa: E731

    r = await patch({"op": "pin_add", "item": PIN})
    assert r.status_code == 200, r.text
    # Browser B (fresh) pins nav; browser A, still holding [PIN], unpins PIN.
    assert (await patch({"op": "pin_add", "item": nav})).status_code == 200
    r = await patch({"op": "pin_remove", "kind": "engagement", "key": "e1"})
    assert r.json()["pins"] == out(nav)  # B's pin survives
    # Idempotent: adding again / removing a missing one change nothing.
    assert (await patch({"op": "pin_add", "item": nav}, {"op": "pin_remove", "kind": "finding", "key": "zz"})).json()["pins"] == out(nav)

    # Move: after an anchor, or to the top (null); a missing anchor is a no-op.
    await patch({"op": "pin_add", "item": PIN}, {"op": "pin_add", "item": NOTE_PIN})
    r = await patch({"op": "pin_move", "kind": "note", "key": "n1", "after": None})
    assert [p["key"] for p in r.json()["pins"]] == ["n1", "/stats", "e1"]
    r = await patch({"op": "pin_move", "kind": "note", "key": "n1", "after": {"kind": "engagement", "key": "e1"}})
    assert [p["key"] for p in r.json()["pins"]] == ["/stats", "e1", "n1"]
    r = await patch({"op": "pin_move", "kind": "note", "key": "n1", "after": {"kind": "asset", "key": "gone"}})
    assert [p["key"] for p in r.json()["pins"]] == ["/stats", "e1", "n1"]

    # Relabel: label, and the engagement line (left out = kept, null = cleared).
    r = await patch({"op": "pin_relabel", "kind": "note", "key": "n1", "label": "Recon v2"})
    note = r.json()["pins"][2]
    assert note["label"] == "Recon v2" and note["engagement_name"] == "Acme external"
    r = await patch({"op": "pin_relabel", "kind": "note", "key": "n1", "label": "Recon v2", "engagement_name": None})
    assert r.json()["pins"][2]["engagement_name"] is None

    # Sections: set, not toggle.
    r = await patch({"op": "section_collapse", "section": "recent", "collapsed": True},
                    {"op": "section_collapse", "section": "recent", "collapsed": True})
    assert r.json()["collapsed_sections"] == ["recent"]
    r = await patch({"op": "section_collapse", "section": "recent", "collapsed": False})
    assert r.json()["collapsed_sections"] == []
    assert (await client.get("/users/me/preferences")).json()["pins"] == r.json()["pins"]


async def test_pin_add_over_the_limit_is_409_and_saves_nothing(client, make_user, authenticate_as):
    from schemas.ui_preferences import MAX_PINS
    authenticate_as(await make_user(role="operator"))
    pins = [{"kind": "finding", "key": f"f{i}", "label": f"F{i}", "href": f"/findings/f{i}"} for i in range(MAX_PINS)]
    assert (await client.put("/users/me/preferences", json={"pins": pins})).status_code == 200
    r = await client.post("/users/me/preferences/ops", json={"ops": [
        {"op": "pin_remove", "kind": "finding", "key": "f0"},
        {"op": "pin_add", "item": PIN},
        {"op": "pin_add", "item": NOTE_PIN},
    ]})
    assert r.status_code == 409, r.text
    assert len((await client.get("/users/me/preferences")).json()["pins"]) == MAX_PINS
    assert (await client.get("/users/me/preferences")).json()["pins"][0]["key"] == "f0"


@pytest.mark.parametrize("bad", [
    {"ops": []},
    {"ops": [{"op": "nope"}]},
    {"ops": [{"op": "pin_add", "item": {**PIN, "href": "//evil.example"}}]},
    {"ops": [{"op": "pin_remove", "kind": "engagement", "key": "x" * 500}]},
    {"ops": [{"op": "section_collapse", "section": "bogus", "collapsed": True}]},
    {"ops": [{"op": "pin_remove", "kind": "engagement", "key": "e1"}] * 21},
])
async def test_pin_ops_validation(client, make_user, authenticate_as, bad):
    authenticate_as(await make_user(role="operator"))
    assert (await client.post("/users/me/preferences/ops", json=bad)).status_code == 422


async def test_preferences_null_is_400(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.put("/users/me/preferences", json={"pins": None})).status_code == 400


async def test_malformed_stored_preferences_read_as_defaults(client, db_session, make_user, authenticate_as):
    u = await make_user(role="operator")
    u.ui_preferences = {"pins": [PIN, {"kind": "nav", "href": "javascript:x"}, "junk",
                                 {**NOTE_PIN, "engagement_name": "x" * 300}],
                        "setup_checklist_dismissed": "yes", "setup_acknowledged": ["backups", "x"],
                        "changelog_seen_version": "<script>",
                        "collapsed_sections": ["work", "bogus", {"x": 1}, "admin"]}
    await db_session.flush()
    authenticate_as(u)
    assert (await client.get("/users/me/preferences")).json() == {
        "pins": out(PIN), "setup_checklist_dismissed": False, "setup_acknowledged": ["backups"],
        "changelog_seen_version": None, "collapsed_sections": ["work", "admin"],
        "list_paging": "pages", "dashboard_quick_actions": ["finding", "asset"]}


async def test_changelog_seen_version_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    await client.put("/users/me/preferences", json={"pins": [PIN]})
    r = await client.put("/users/me/preferences", json={"changelog_seen_version": "2.3.0"})
    assert r.status_code == 200, r.text
    # Partial: the pins stay, and a later pins write keeps the version.
    assert r.json()["pins"] == out(PIN) and r.json()["changelog_seen_version"] == "2.3.0"
    r = await client.put("/users/me/preferences", json={"pins": []})
    assert r.json()["changelog_seen_version"] == "2.3.0"
    assert (await client.put("/users/me/preferences", json={"changelog_seen_version": None})).status_code == 400


async def test_list_paging_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    await client.put("/users/me/preferences", json={"pins": [PIN]})
    r = await client.put("/users/me/preferences", json={"list_paging": "infinite"})
    assert r.status_code == 200, r.text
    assert r.json()["list_paging"] == "infinite" and r.json()["pins"] == out(PIN)
    # Other writes keep it.
    r = await client.put("/users/me/preferences", json={"setup_checklist_dismissed": True})
    assert r.json()["list_paging"] == "infinite"
    assert (await client.put("/users/me/preferences", json={"list_paging": "pages"})).json()["list_paging"] == "pages"
    assert (await client.put("/users/me/preferences", json={"list_paging": None})).status_code == 400


async def test_quick_actions_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    r = await client.put("/users/me/preferences", json={"dashboard_quick_actions": ["vault", "finding", "engagement"]})
    assert r.status_code == 200, r.text
    assert r.json()["dashboard_quick_actions"] == ["vault", "finding", "engagement"]  # the user's order
    r = await client.put("/users/me/preferences", json={"list_paging": "infinite"})
    assert r.json()["dashboard_quick_actions"] == ["vault", "finding", "engagement"]
    # An empty pick hides them (it doesn't fall back to the default pair).
    r = await client.put("/users/me/preferences", json={"dashboard_quick_actions": []})
    assert r.json()["dashboard_quick_actions"] == []
    assert (await client.get("/users/me/preferences")).json()["dashboard_quick_actions"] == []
    assert (await client.put("/users/me/preferences", json={"dashboard_quick_actions": None})).status_code == 400


async def test_malformed_stored_paging_and_quick_actions(client, db_session, make_user, authenticate_as):
    u = await make_user(role="operator")
    u.ui_preferences = {"list_paging": "<script>",
                        "dashboard_quick_actions": ["note", "bogus", "note", 7, "asset", "cleanup", "evidence"]}
    await db_session.flush()
    authenticate_as(u)
    body = (await client.get("/users/me/preferences")).json()
    # Unknown / repeated ids dropped, then capped at three.
    assert body["list_paging"] == "pages"
    assert body["dashboard_quick_actions"] == ["note", "asset", "cleanup"]
    u.ui_preferences = {"dashboard_quick_actions": "finding"}
    await db_session.flush()
    assert (await client.get("/users/me/preferences")).json()["dashboard_quick_actions"] == ["finding", "asset"]


async def test_cleanup_pin_through_ops(client, make_user, authenticate_as):
    """A cleanup artifact pins (and unpins) through the ops endpoint like the other records."""
    authenticate_as(await make_user(role="operator"))
    item = {"kind": "cleanup", "key": "c1", "label": "Implant on dc01",
            "href": "/engagements/e1?tab=cleanup&cleanupId=c1", "engagement_name": "Acme"}
    r = await client.post("/users/me/preferences/ops", json={"ops": [{"op": "pin_add", "item": item}]})
    assert r.status_code == 200, r.text
    assert r.json()["pins"] == out(item)
    r = await client.post("/users/me/preferences/ops", json={"ops": [{"op": "pin_remove", "kind": "cleanup", "key": "c1"}]})
    assert r.json()["pins"] == []


def test_pin_kinds_match_frontend():
    """The server's pin kinds are nav plus the frontend's RECORD_KINDS, in order."""
    import pathlib
    import re as _re

    from schemas.ui_preferences import PinKind
    src = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "sidebar.ts"
    if not src.exists():
        pytest.skip("frontend source not mounted")
    block = _re.search(r"RECORD_KINDS = \[([^\]]*)\]", src.read_text())
    assert block, "RECORD_KINDS not found in sidebar.ts"
    assert ("nav", *_re.findall(r"'([a-z_]+)'", block.group(1))) == PinKind.__args__


def test_quick_action_ids_match_frontend():
    """The backend's allow-list and the frontend catalogue name the same actions."""
    import pathlib
    import re as _re

    from schemas.ui_preferences import QUICK_ACTION_IDS
    src = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "quick-actions.ts"
    if not src.exists():
        pytest.skip("frontend source not mounted")
    block = _re.search(r"QUICK_ACTION_IDS = \[([^\]]*)\]", src.read_text())
    assert block, "QUICK_ACTION_IDS not found in quick-actions.ts"
    assert tuple(_re.findall(r"'([a-z_]+)'", block.group(1))) == QUICK_ACTION_IDS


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
    async def setting(k, v):
        existing = await db_session.get(AuthSetting, k)
        if existing:
            existing.value = v
        else:
            db_session.add(AuthSetting(key=k, value=v))
        await db_session.flush()
    for k, v in (("smtp_enabled", "true"), ("smtp_host", "mail.example.com"), ("smtp_from_email", "")):
        await setting(k, v)
    # On with a host but no sender address: the mailer sends nothing, so not done.
    smtp_step = {s["id"]: s for s in (await client.get("/admin/setup-checklist")).json()["steps"]}["smtp"]
    assert smtp_step["done"] is False and "sender address" in smtp_step["detail"]
    await setting("smtp_from_email", "redwire@example.com")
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
