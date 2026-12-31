"""What goes to the mail server, and what each email says."""

from __future__ import annotations

import asyncio
import email
import email.policy
import re
from types import SimpleNamespace

import pytest

from tests.factories import _make_engagement
from utils import automation_engine, email_service
from utils import email_templates as E

RESET_URL = "https://rw.example.com/reset-password?token=" + "eyJhbGciOiJIUzI1NiJ9." + "a" * 400
CONFIG = E.default_config()
MINIMAL = E.EmailConfig(E.Brand(content_level="minimal"))


def _wire(e: E.RenderedEmail, **kw) -> bytes:
    args = {"from_email": "noreply@example.com", "from_name": "RedWire", "to_email": "a@example.com"} | kw
    return email_service.build_message(subject=e.subject, html_body=e.html, text_body=e.text, logo=e.logo,
                                       **args).as_bytes()


def _parse(raw: bytes):
    return email.message_from_bytes(raw, policy=email.policy.default)


def _samples():
    return [E.sample(CONFIG, k, "https://rw.example.com") for k in E.TYPES] + [
        E.password_reset(CONFIG, RESET_URL, username="amy"), E.smtp_test(CONFIG, "a@example.com")]


# ── on the wire ─────────────────────────────────────────────────────────────

def test_every_message_has_the_headers_mail_servers_expect():
    for e in _samples():
        raw = _wire(e)
        msg = _parse(raw)
        assert msg["Date"].datetime.tzinfo
        assert msg["Message-ID"].endswith("@example.com>")
        assert msg["Auto-Submitted"] == "auto-generated"
        assert max(len(line) for line in raw.split(b"\r\n")) <= 998
        assert b"\n" not in raw.replace(b"\r\n", b"")
        assert [p.get_content_type() for p in msg.walk()] == [
            "multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png"]


def test_the_reset_link_survives_encoding_in_both_parts():
    msg = _parse(_wire(E.password_reset(CONFIG, RESET_URL, username="amy")))
    assert RESET_URL in msg.get_body(("plain",)).get_content()
    # Once on the button, once for Outlook, twice as the printed link.
    assert msg.get_body(("html",)).get_content().count(RESET_URL) == 4


def test_non_ascii_names_and_long_subjects():
    title = "Ünïcode finding " * 40
    e = E.notification(CONFIG, event_type="finding_created", title=title, message="m", link=None)
    msg = _parse(_wire(e, from_name="Équipe Rouge, SA"))
    assert msg["From"].addresses[0].display_name == "Équipe Rouge, SA"
    assert msg["From"].addresses[0].addr_spec == "noreply@example.com"
    assert len(msg["Subject"]) <= E.SUBJECT_MAX and msg["Subject"].endswith("…")
    assert msg["Subject"].startswith("RedWire: Ünïcode")


def test_a_line_break_in_the_sender_name_is_not_a_header():
    msg = _parse(_wire(E.smtp_test(CONFIG, "a@example.com"), from_name="Red\r\nBcc: evil@example.com"))
    assert msg["Bcc"] is None and len(msg["From"].addresses) == 1


# ── what they say ───────────────────────────────────────────────────────────

def test_user_text_is_escaped_and_only_web_links_become_buttons():
    e = E.notification(CONFIG, event_type="mention", title="<img src=x onerror=1>", message="<script>x</script>",
                       link="javascript:alert(1)")
    assert "<img src=x" not in e.html and "<script>" not in e.html
    assert "javascript:" not in e.html and "javascript:" not in e.text


def test_reset_email_says_what_a_reset_does():
    e = E.password_reset(CONFIG, RESET_URL, username="amy", name="<b>Amy</b>")
    for part in (e.html, e.text):
        assert "works once" in part and "30 minutes" in part and "two-factor" in part
    assert "<b>Amy</b>" not in e.html and "&lt;b&gt;Amy" in e.html


def test_a_web_address_as_a_name_is_not_printed():
    for name in ("Act now: evil.example", "https://evil.example", "сайт.рф", "x" * 81):
        e = E.password_reset(CONFIG, RESET_URL, username="amy", name=name)
        assert name not in e.html + e.text and "Hi amy," in e.text
    assert "Hi J. R. O'Neil Jr.," in E.password_reset(CONFIG, RESET_URL, username="j", name="J. R. O'Neil Jr.").text


def test_only_notifications_link_to_the_settings():
    link = "https://rw.example.com/profile?tab=notifications"
    note = E.sample(CONFIG, "notification", "https://rw.example.com")
    assert link in note.html and link in note.text
    for key in ("password_reset", "account_security", "automation"):
        assert "tab=notifications" not in E.sample(CONFIG, key, "https://rw.example.com").html
    assert "Sent by the automation rule" in E.sample(CONFIG, "automation", "https://rw.example.com").text


def test_minimal_leaves_every_detail_out():
    args = {"event_type": "finding_created", "title": "New finding: SQLi at Acme", "message": "Amy created a finding",
            "link": "https://rw.example.com/findings/1"}
    for e in (E.notification(MINIMAL, **args), E.notification(CONFIG, minimal=True, **args)):
        whole = e.subject + e.html + e.text
        assert "SQLi" not in whole and "Acme" not in whole and "Amy created" not in whole
        assert e.subject == "RedWire: New finding"
        assert args["link"] in e.html


def test_minimal_also_applies_to_the_variables_of_a_custom_text():
    config = E.EmailConfig(E.Brand(), {"notification": {"subject": "{{ notification.title }} {{ notification.message }}"}})
    e = E.notification(config, event_type="mention", title="Secret", message="Also secret", link=None, minimal=True)
    assert "secret" not in (e.subject + e.html + e.text).lower()


def test_a_broken_template_falls_back_to_the_shipped_text(monkeypatch):
    real = E.layout
    monkeypatch.setattr(E, "layout", lambda brand, c: real(brand, c) if brand.accent == E.DEFAULT_ACCENT else 1 / 0)
    broken = E.EmailConfig(E.Brand(product_name="Acme", accent="#123456", content_level="minimal"))
    e = E.password_reset(broken, RESET_URL, username="amy")
    assert RESET_URL in e.html and e.subject == "RedWire: Reset your password"
    # The privacy setting is kept.
    assert "SQLi" not in E.notification(broken, event_type="mention", title="SQLi", message=None, link=None).html


def test_accent_and_text_colours_are_readable():
    for colour in set(re.findall(r"color:(#[0-9a-f]{6})", _samples()[0].html)) - {E._BG, E._CARD, E.DEFAULT_ACCENT}:
        assert E._contrast_with_white(colour) < 4.6, colour  # light text on the dark card


# ── classification markings ─────────────────────────────────────────────────

async def test_marked_engagements_are_always_minimal(db_session):
    from models.marking_profile import MarkingProfile, MarkingScheme
    plain = await _make_engagement(db_session)
    marked = await _make_engagement(db_session)
    profile = MarkingProfile(name="TLP-test", scheme=MarkingScheme.CUSTOM, levels=[])
    db_session.add(profile)
    await db_session.flush()
    marked.marking_profile_id = profile.id
    await db_session.flush()
    assert await E.must_be_minimal(db_session, None) is False
    assert await E.must_be_minimal(db_session, plain.id) is False
    assert await E.must_be_minimal(db_session, marked.id) is True
    assert await E.must_be_minimal(db_session, "deleted") is True


# ── automation emails ───────────────────────────────────────────────────────

CONTEXT = {"action": "updated_finding", "resource_type": "finding", "resource_id": "f1", "resource_name": "SQLi {{details}}",
           "details": "Severity changed", "engagement_id": None}


def test_automation_variables_take_spaces_and_are_expanded_once():
    action = {"subject": "{{resource_name}} / {{ resource_type }}", "body_template": "{{ details }} {{ nope }}"}
    out = automation_engine._render_email(action, CONTEXT, "Rule")
    assert out == {"subject": "SQLi {{details}} / finding", "message": "Severity changed {{ nope }}"}


def test_automation_minimal_hides_content_but_keeps_the_rule_text():
    action = {"subject": "Look: {{ resource_name }}", "body_template": "{{ action }}: {{ details }}"}
    out = automation_engine._render_email(action, CONTEXT, "Rule", minimal=True)
    assert out == {"subject": "Look: [see RedWire]", "message": "updated_finding: [see RedWire]"}
    assert "Severity" not in automation_engine._render_email({}, CONTEXT, "Rule", minimal=True)["message"]


async def test_automation_email_links_to_the_record_and_names_the_engagement(db_session, monkeypatch):
    eng = await _make_engagement(db_session)
    sent = []

    async def _send(db, to, subject, html, text=None, logo=None):
        sent.append(text)
    monkeypatch.setattr(email_service, "send_email", _send)
    monkeypatch.setenv("FRONTEND_URL", "https://rw.example.com")
    await automation_engine._execute_email(
        db_session, {"recipients": ["a@example.com"]}, {**CONTEXT, "engagement_id": eng.id}, "Rule")
    assert "https://rw.example.com/" in sent[0] and f"Engagement: {eng.name}" in sent[0]


# ── notifications and security notices ──────────────────────────────────────

async def test_a_long_title_is_shortened_not_refused(db_session, make_user):
    from utils.collaboration import create_notification
    user = await make_user()
    n = await create_notification(db_session, user.id, "finding_created", "New finding: " + "x" * 500)
    await db_session.flush()
    assert len(n.title) == 255 and n.title.endswith("…")


async def test_password_change_and_admin_reset_send_a_notice(client, make_user, authenticate_as, security_notices):
    user = await make_user(password="Sup3rSecret!pw")
    authenticate_as(user)
    r = await client.put("/users/me/password", json={"old_password": "Sup3rSecret!pw", "new_password": "An0ther!Passw0rd"})
    assert r.status_code in (200, 204), r.text
    authenticate_as(await make_user(role="admin"))
    r = await client.post(f"/admin/users/{user.id}/reset-password")
    assert r.status_code == 200, r.text
    await asyncio.sleep(0)
    assert security_notices == [(user.email, "password_changed"), (user.email, "password_reset_admin")]


def test_no_notice_without_a_commit(security_notices):
    from utils.account_notices import queue_security_notice
    db = SimpleNamespace(info={})
    queue_security_notice(db, SimpleNamespace(email="a@example.com", username="a", full_name=None), "mfa_disabled")
    assert db.info and security_notices == []


@pytest.mark.parametrize("event", E.SECURITY_EVENTS)
def test_every_security_event_renders(event):
    e = E.security_notice(CONFIG, event, username="amy")
    assert E.SECURITY_EVENTS[event][0] in e.html and "this wasn't you" in e.text
