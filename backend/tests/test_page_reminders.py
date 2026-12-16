"""Page reminders: admin-set banners per engagement tab / list page."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from models.discussion import ActivityLog
from tests.factories import _grant
from utils import page_reminders as R


@pytest.fixture(autouse=True)
def _fresh_cache():
    R.invalidate()
    yield
    R.invalidate()


async def test_defaults_ship_the_cleanup_reminder_only(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    r = await client.get("/page-reminders")
    assert r.status_code == 200, r.text
    rem = r.json()["reminders"]
    assert list(rem) == ["engagement.cleanup"]
    assert rem["engagement.cleanup"]["tone"] == "warning"
    assert "cleaned up before engagement close-out" in rem["engagement.cleanup"]["text"]

    authenticate_as(await make_user(role="admin"))
    body = (await client.get("/page-reminders/settings")).json()
    slots = {s["key"]: s for s in body["slots"]}
    assert set(slots) == set(R.SLOTS)
    assert slots["engagement.cleanup"]["enabled"] and slots["engagement.cleanup"]["default_enabled"]
    assert not slots["page.findings"]["enabled"] and slots["page.findings"]["text"] == ""
    assert body["text_max"] == R.TEXT_MAX


async def test_update_toggle_and_read_returns_only_enabled(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    r = await client.put("/page-reminders/settings", json={"reminders": {
        "page.findings": {"enabled": True, "text": "Check **scope** first", "tone": "info", "title": "Scope"},
        "engagement.vault": {"enabled": True, "text": "   "},          # on but blank → not shown
        "engagement.cleanup": {"enabled": False},
    }})
    assert r.status_code == 200, r.text
    slots = {s["key"]: s for s in r.json()["slots"]}
    assert slots["page.findings"]["text"] == "Check **scope** first"
    assert slots["engagement.cleanup"]["enabled"] is False
    # Toggling off keeps the text.
    assert slots["engagement.cleanup"]["text"] == slots["engagement.cleanup"]["default_text"]

    authenticate_as(await make_user(role="operator"))
    rem = (await client.get("/page-reminders")).json()["reminders"]
    assert rem == {"page.findings": {"title": "Scope", "text": "Check **scope** first", "tone": "info"}}

    # Partial update leaves other fields alone.
    authenticate_as(admin)
    r = await client.put("/page-reminders/settings", json={"reminders": {"page.findings": {"tone": "warning"}}})
    s = {s["key"]: s for s in r.json()["slots"]}["page.findings"]
    assert s["tone"] == "warning" and s["text"] == "Check **scope** first" and s["enabled"]

    logs = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "updated_page_reminders"))).scalars().all()
    assert len(logs) == 2
    assert all(l.user_id == admin.id and l.engagement_id is None for l in logs)
    assert any("cleanup off" in l.details.lower() for l in logs)


async def test_no_change_is_not_logged(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.put("/page-reminders/settings", json={"reminders": {"engagement.cleanup": {"enabled": True}}})
    assert r.status_code == 200
    logs = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "updated_page_reminders"))).scalars().all()
    assert logs == []


async def test_unknown_slot_bad_tone_and_length_cap_rejected(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.put("/page-reminders/settings", json={"reminders": {
        "page.bogus": {"enabled": True, "text": "x"}, "page.assets": {"enabled": True, "text": "y"}}})
    assert r.status_code == 400 and "page.bogus" in r.text
    # Nothing saved from the rejected request.
    assert "page.assets" not in (await client.get("/page-reminders")).json()["reminders"]

    too_long = "a" * (R.TEXT_MAX + 1)
    assert (await client.put("/page-reminders/settings", json={"reminders": {
        "page.assets": {"text": too_long}}})).status_code == 422
    assert (await client.put("/page-reminders/settings", json={"reminders": {
        "page.assets": {"title": "t" * (R.TITLE_MAX + 1)}}})).status_code == 422
    assert (await client.put("/page-reminders/settings", json={"reminders": {
        "page.assets": {"tone": "danger"}}})).status_code == 422
    ok = await client.put("/page-reminders/settings", json={"reminders": {
        "page.assets": {"text": "a" * R.TEXT_MAX}}})
    assert ok.status_code == 200


async def test_write_gate_is_the_permission_not_the_role(client, db_session, make_user, authenticate_as):
    op = await make_user(role="operator")
    authenticate_as(op)
    body = {"reminders": {"page.assets": {"enabled": True, "text": "hi"}}}
    assert (await client.put("/page-reminders/settings", json=body)).status_code == 403
    assert (await client.get("/page-reminders/settings")).status_code == 403

    auditor = await make_user(role="read_only_admin")
    authenticate_as(auditor)
    assert (await client.get("/page-reminders/settings")).status_code == 200
    assert (await client.put("/page-reminders/settings", json=body)).status_code == 403

    delegate = await make_user(role="operator")
    await _grant(db_session, delegate, "manage_site_settings")
    authenticate_as(delegate)
    assert (await client.put("/page-reminders/settings", json=body)).status_code == 200
    assert "page.assets" in (await client.get("/page-reminders")).json()["reminders"]


async def test_read_needs_sign_in(client):
    assert (await client.get("/page-reminders")).status_code == 401


def test_garbled_stored_values_fall_back_to_defaults():
    merged = R._merge({"engagement.cleanup": {"enabled": "yes", "tone": "loud", "text": 5},
                       "page.nope": {"enabled": True}, "page.assets": "x"})
    assert merged["engagement.cleanup"] == R.DEFAULTS["engagement.cleanup"]
    assert "page.nope" not in merged
    assert R._merge("junk") == R.DEFAULTS
