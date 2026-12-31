"""Admin → Email → Templates: who may edit, what is refused, and that no edit
can touch the reset link."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image
from sqlalchemy import select

from models.auth_settings import AuthSetting, set_auth_setting
from models.discussion import ActivityLog
from utils import email_service
from utils import email_templates as E

BASE = "/admin/email-templates"
URL = "https://rw.example.com/reset-password?token=abc"


def _png(size=(600, 200), mode="RGBA", fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, "red").save(out, fmt)
    return out.getvalue()


@pytest.fixture
async def admin(make_user, authenticate_as):
    user = await make_user(role="admin")
    authenticate_as(user)
    return user


async def test_only_administrators_get_in(client, make_user, authenticate_as):
    for role in ("operator", "team_lead"):
        authenticate_as(await make_user(role=role))
        assert (await client.get(BASE)).status_code == 403
        assert (await client.post(f"{BASE}/preview", json={"key": "notification"})).status_code == 403
        assert (await client.put(f"{BASE}/branding", json={"product_name": "X"})).status_code == 403
        assert (await client.put(f"{BASE}/types/notification", json={"fields": {}})).status_code == 403


async def test_text_is_saved_used_and_reset(client, db_session, admin):
    r = await client.put(f"{BASE}/types/password_reset", json={"fields": {
        "subject": "Reset for {{ recipient.username }}", "button_label": "Go"}})
    assert r.status_code == 200, r.text
    t = next(t for t in r.json()["types"] if t["key"] == "password_reset")
    assert {f["name"]: f["override"] for f in t["fields"]} == {
        "subject": "Reset for {{ recipient.username }}", "intro": None, "button_label": "Go", "closing": None}
    assert t["updated_by_username"] == admin.username

    mail = E.password_reset(await E.load_config(db_session), URL, username="amy")
    assert mail.subject == "Reset for amy" and URL in mail.html and URL in mail.text

    # null, or the default text typed back in, is no override.
    r = await client.put(f"{BASE}/types/password_reset", json={"fields": {
        "subject": None, "button_label": "Reset password"}})
    assert r.status_code == 200
    assert (await db_session.execute(select(AuthSetting).where(
        AuthSetting.key == "email_template.password_reset"))).scalar_one_or_none() is None
    logs = (await db_session.execute(select(ActivityLog.details).where(
        ActivityLog.action == "updated_email_templates"))).scalars().all()
    assert "Password reset email: button_label, subject changed" in logs


async def test_reset_drops_every_override(client, admin):
    await client.put(f"{BASE}/types/automation", json={"fields": {"button_label": "Look"}})
    assert (await client.delete(f"{BASE}/types/automation")).status_code == 204
    t = next(t for t in (await client.get(BASE)).json()["types"] if t["key"] == "automation")
    assert all(f["override"] is None for f in t["fields"])
    assert (await client.delete(f"{BASE}/types/automation")).status_code == 404


@pytest.mark.parametrize("key,fields,why", [
    ("password_reset", {"intro": "Go to https://evil.example.com"}, "web address"),
    ("password_reset", {"intro": "Go to evil.example"}, "web address"),
    ("account_security", {"contact": "See www.evil.example"}, "web address"),
    ("notification", {"subject": "{{ client.name }}"}, "client.name"),
    ("notification", {"subject": "{{ 7*7 }}"}, "7*7"),
    ("notification", {"subject": "a\nBcc: x@example.com"}, "line breaks"),
    ("notification", {"subject": "  "}, "empty"),
    ("notification", {"button_label": "x" * 29}, "too long"),
    ("notification", {"link": "x"}, "not a field"),
])
async def test_bad_text_is_refused_and_nothing_saved(client, db_session, admin, key, fields, why):
    r = await client.put(f"{BASE}/types/{key}", json={"fields": {"button_label": "Fine", **fields}
                                                      if key != "account_security" else fields})
    assert r.status_code == 400 and why in r.json()["detail"]
    assert (await db_session.execute(select(AuthSetting).where(
        AuthSetting.key.like("email_template.%")))).scalars().all() == []


async def test_an_email_address_is_not_a_web_address(client, admin):
    r = await client.put(f"{BASE}/types/account_security", json={"fields": {"contact": "Write to it@example.com."}})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("branding,why", [
    ({"accent": "#ffee00"}, "too light"), ({"accent": "red;x"}, "colour"), ({"product_name": " "}, "empty"),
    ({"footer": "Visit evil.example"}, "web address"), ({"logo": "custom"}, "Upload a logo"),
    ({"tagline": None}, "can't be empty"),
])
async def test_bad_branding_is_refused(client, admin, branding, why):
    r = await client.put(f"{BASE}/branding", json=branding)
    assert r.status_code == 400 and why in r.json()["detail"], r.text


async def test_no_stored_text_can_break_or_redirect_a_reset(db_session):
    """Written straight to the table, past every check at save time."""
    await set_auth_setting(db_session, "email_template.password_reset", json.dumps({
        "subject": "x\r\nBcc: evil@example.com", "intro": "https://evil.example.com {{ product.name }}",
        "button_label": '"><script>', "closing": ["not text"]}))
    await set_auth_setting(db_session, "email_branding", json.dumps({
        "accent": "url(https://evil.example.com)", "product_name": "<script>", "logo": "custom"}))
    await set_auth_setting(db_session, "email_logo", "not base64")
    mail = E.password_reset(await E.load_config(db_session), URL, username="amy")
    assert mail.subject == "&lt;script&gt;: Reset your password".replace("&lt;", "<").replace("&gt;", ">")
    assert "evil.example.com" not in mail.html + mail.text and "<script>" not in mail.html
    assert URL in mail.html and URL in mail.text and mail.logo is None


async def test_logo_is_reencoded_small_and_removable(client, db_session, admin):
    r = await client.post(f"{BASE}/logo", files={"file": ("l.jpg", _png(mode="RGB", fmt="JPEG"), "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["has_custom_logo"] and r.json()["branding"]["logo"] == "custom"
    logo = (await E.load_config(db_session)).brand.logo
    with Image.open(io.BytesIO(logo)) as im:
        assert im.format == "PNG" and im.size == (480, 160)
    preview = (await client.post(f"{BASE}/preview", json={"key": "notification"})).json()
    assert "data:image/png;base64," in preview["html"] and "cid:" not in preview["html"]
    assert (await client.delete(f"{BASE}/logo")).status_code == 204
    body = (await client.get(BASE)).json()
    assert not body["has_custom_logo"] and body["branding"]["logo"] == "default"


async def test_logo_refuses_other_files(client, admin):
    for data in (b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"GIF89a....", b"\x89PNG\r\n\x1a\nnope", _png((2400, 10))):
        r = await client.post(f"{BASE}/logo", files={"file": ("l.png", data, "image/png")})
        assert r.status_code == 400, data[:10]
    r = await client.post(f"{BASE}/logo", files={"file": ("l.png", b"\x89PNG\r\n\x1a\n" + b"0" * E.LOGO_UPLOAD_MAX, "image/png")})
    assert r.status_code == 413


async def test_preview_shows_drafts_and_names_what_is_wrong(client, admin):
    r = await client.post(f"{BASE}/preview", json={
        "key": "notification", "fields": {"button_label": "Take me there", "subject": "{{ nope }}"},
        "branding": {"product_name": "Acme Ops", "accent": "#ffffff"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["errors"]) == {"subject", "branding.accent"}
    assert "Take me there" in body["html"] and body["subject"].startswith("Acme Ops: ")
    assert (await client.get(BASE)).json()["branding"]["product_name"] == "RedWire"
    assert (await client.post(f"{BASE}/preview", json={"key": "nope"})).status_code == 404


async def test_the_test_send_goes_to_the_admin_only(client, admin, monkeypatch):
    sent = []

    async def _send(db, to, subject, html, text=None, logo=None):
        sent.append((to, subject, html))
        return True
    monkeypatch.setattr(email_service, "send_email", _send)
    r = await client.post(f"{BASE}/types/password_reset/test", json={"to_email": "other@example.com"})
    assert r.status_code == 200 and r.json()["success"], r.text
    [(to, subject, html)] = sent
    assert to == admin.email and subject.startswith("[Test] ") and "token=example" in html
