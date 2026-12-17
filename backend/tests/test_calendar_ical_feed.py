"""The iCal subscribe feed (GET /calendar/feed/{feed_token}.ics).

- token lifecycle: create / regenerate / revoke / settings, and only the
  SHA-256 of the token is stored;
- any bad, revoked or regenerated token, a disabled owner, or an owner who
  lost calendar_view is a 404;
- contents follow the owner's visibility now (an engagement they can't
  view isn't in it) and stay minimal (no engagement description);
- the ICS is RFC 5545: CRLF, folding at 75 octets, TEXT escaping, all-day
  DTEND exclusive, stable UIDs, DTSTAMP in UTC;
- the token never reaches the request logs.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role
from utils.ics import IcsEvent, escape_text, fold, render_calendar
from utils.timeutil import utcnow


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    from rate_limit import limiter
    limiter.reset()
    yield
    limiter.reset()


async def _subscriber(db, make_user, *extra_perms, **kw):
    u = await make_user(**kw)
    await _grant(db, u, "calendar_view", *extra_perms)
    await db.commit()
    return u


async def _new_feed(client) -> tuple[str, str]:
    r = await client.post("/calendar/feed-token")
    assert r.status_code == 201, r.text
    return r.json()["token"], r.json()["path"]


def _unfold(body: str) -> list[str]:
    return body.replace("\r\n ", "").split("\r\n")


# ── token lifecycle ───────────────────────────────────────────────────────

async def test_create_view_regenerate_revoke(client, db_session, make_user, authenticate_as):
    from models.calendar import CalendarFeedToken
    me = await _subscriber(db_session, make_user)
    authenticate_as(me)

    status = (await client.get("/calendar/feed-token")).json()
    assert status == {"active": False, "hide_client_names": False, "issued_at": None, "last_used_at": None}

    token, path = await _new_feed(client)
    assert token.startswith("rwcal_") and len(token) >= 6 + 43  # 32 random bytes, urlsafe
    assert path == f"/calendar/feed/{token}.ics"
    row = (await db_session.execute(select(CalendarFeedToken).where(CalendarFeedToken.user_id == me.id))).scalar_one()
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in {str(v) for v in row.__dict__.values()}, "the raw token is never stored"

    status = (await client.get("/calendar/feed-token")).json()
    assert status["active"] is True and "token" not in status

    assert (await client.get(path)).status_code == 200

    # Regenerate: the old URL dies at once, the new one works.
    new_token, new_path = await _new_feed(client)
    assert new_token != token
    assert (await client.get(path)).status_code == 404
    assert (await client.get(new_path)).status_code == 200

    # Settings change keeps the URL.
    r = await client.put("/calendar/feed-token", json={"hide_client_names": True})
    assert r.status_code == 200 and r.json()["hide_client_names"] is True
    assert (await client.get(new_path)).status_code == 200

    # Revoke.
    assert (await client.delete("/calendar/feed-token")).status_code == 204
    assert (await client.get(new_path)).status_code == 404
    assert (await client.get("/calendar/feed-token")).json()["active"] is False
    assert (await client.put("/calendar/feed-token", json={"hide_client_names": False})).status_code == 404


async def test_creating_a_feed_needs_calendar_view(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.post("/calendar/feed-token")).status_code == 403


@pytest.mark.parametrize("bad", [
    "nope",
    "rwcal_" + "A" * 43,                      # well formed, never issued
    "rwcal_" + "A" * 42 + "!",                # malformed
    "rwcal_" + "A" * 200,                     # too long
])
async def test_bad_tokens_are_404(client, bad):
    r = await client.get(f"/calendar/feed/{bad}.ics")
    assert r.status_code == 404


async def test_disabled_owner_or_lost_permission_is_404(client, db_session, make_user, authenticate_as):
    from models.group import user_groups
    me = await _subscriber(db_session, make_user)
    authenticate_as(me)
    _, path = await _new_feed(client)
    assert (await client.get(path)).status_code == 200

    me.is_active = False
    await db_session.commit()
    assert (await client.get(path)).status_code == 404
    me.is_active = True
    await db_session.commit()
    assert (await client.get(path)).status_code == 200

    # Leaving the group that granted calendar_view turns the feed off too.
    await db_session.execute(user_groups.delete().where(user_groups.c.user_id == me.id))
    await db_session.commit()
    assert (await client.get(path)).status_code == 404


# ── contents ──────────────────────────────────────────────────────────────

async def test_feed_contents_follow_visibility(client, db_session, make_user, authenticate_as):
    now = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    me = await _subscriber(db_session, make_user)
    viewer = await _make_engagement_role(db_session, ["engagement_view"])
    blind = await _make_engagement_role(db_session, ["finding_create"])  # assigned, no engagement_view
    mine = await _make_engagement(db_session, name="Op Nightjar", client_name="Acme; Corp",
                                  description="TOP SECRET SCOPE",
                                  start_date=now + timedelta(days=3), end_date=now + timedelta(days=5))
    hidden = await _make_engagement(db_session, name="Op Hidden", start_date=now, end_date=now + timedelta(days=2))
    unassigned = await _make_engagement(db_session, name="Op Elsewhere", start_date=now, end_date=now + timedelta(days=2))
    await _assign(db_session, me, mine, viewer)
    await _assign(db_session, me, hidden, blind)
    await db_session.commit()
    del unassigned

    authenticate_as(await make_user(role="admin"))
    ev = (await client.post("/calendar/events", json={
        "title": "Standup, daily", "description": "Line 1\nLine 2", "location": "Room; 4",
        "start_time": (now + timedelta(days=1, hours=9)).isoformat(),
        "end_time": (now + timedelta(days=1, hours=10)).isoformat()})).json()
    other_ooo = (await client.post("/calendar/events", json={
        "title": "Admin - OoO", "event_type": "OOO", "is_all_day": True,
        "start_time": now.isoformat(), "end_time": (now + timedelta(days=1)).isoformat()})).json()

    authenticate_as(me)
    _, path = await _new_feed(client)
    r = await client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/calendar; charset=utf-8"
    body = r.text
    lines = _unfold(body)

    assert f"UID:engagement-{mine.id}@redwire" in lines
    assert "SUMMARY:Op Nightjar (Acme\\; Corp)" in lines
    assert "Op Hidden" not in body and "Op Elsewhere" not in body
    assert "TOP SECRET SCOPE" not in body, "no engagement descriptions"
    start = (now + timedelta(days=3)).strftime("%Y%m%d")
    end_excl = (now + timedelta(days=6)).strftime("%Y%m%d")
    assert f"DTSTART;VALUE=DATE:{start}" in lines and f"DTEND;VALUE=DATE:{end_excl}" in lines
    assert any(ln.startswith("URL;VALUE=URI:") and ln.endswith(f"/engagements/{mine.id}") for ln in lines)

    assert f"UID:event-{ev['id']}@redwire" in lines
    assert "SUMMARY:Standup\\, daily" in lines
    assert "DESCRIPTION:Line 1\\nLine 2" in lines and "LOCATION:Room\\; 4" in lines
    assert f"UID:event-{other_ooo['id']}@redwire" in lines  # team OOO: calendar_view sees it

    # Stable UIDs across fetches; hiding client names drops "(client)".
    uids = sorted(ln for ln in lines if ln.startswith("UID:"))
    await client.put("/calendar/feed-token", json={"hide_client_names": True})
    lines2 = _unfold((await client.get(path)).text)
    assert sorted(ln for ln in lines2 if ln.startswith("UID:")) == uids
    assert "SUMMARY:Op Nightjar" in lines2 and "Acme" not in "\n".join(lines2)


async def test_timed_events_utc_with_tz_floating_without(client, db_session, make_user, authenticate_as):
    now = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    me = await _subscriber(db_session, make_user, "calendar_create")
    authenticate_as(me)
    start = now + timedelta(days=2, hours=9)
    await client.post("/calendar/events", json={"title": "T", "start_time": start.isoformat(),
                                                "end_time": (start + timedelta(hours=1)).isoformat()})
    _, path = await _new_feed(client)
    floating = _unfold((await client.get(path)).text)
    assert f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}" in floating
    utc = _unfold((await client.get(path, params={"tz": "Asia/Tokyo"})).text)  # UTC+9, no DST
    assert f"DTSTART:{(start - timedelta(hours=9)).strftime('%Y%m%dT%H%M%SZ')}" in utc
    assert "X-WR-TIMEZONE:Asia/Tokyo" in utc
    # An unknown zone falls back to floating rather than failing.
    assert (await client.get(path, params={"tz": "Not/AZone"})).status_code == 200


# ── ICS format ────────────────────────────────────────────────────────────

def test_escaping():
    assert escape_text("a,b;c\\d\ne\r\nf") == "a\\,b\\;c\\\\d\\ne\\nf"
    assert escape_text("bell\x07tab\t") == "belltab\t"


def test_folding_at_75_octets_keeps_utf8_whole():
    line = "DESCRIPTION:" + "é" * 100 + "x" * 50  # 2-byte chars straddle fold points
    folded = fold(line)
    parts = folded.split("\r\n")
    assert len(parts) > 1
    assert all(len(p.encode()) <= 75 for p in parts)
    assert all(p.startswith(" ") for p in parts[1:])
    assert folded.replace("\r\n ", "") == line
    assert fold("SUMMARY:short") == "SUMMARY:short"


def test_calendar_shape_all_day_exclusive_and_crlf():
    now = datetime(2026, 12, 14, 12, 0, 0)
    body = render_calendar("RedWire (Ann, B)", [
        IcsEvent(uid="event-1@redwire", summary="Offsite", start=datetime(2026, 12, 7),
                 end=datetime(2026, 12, 9, 23, 59, 59), all_day=True, last_modified=datetime(2026, 12, 1, 8, 30)),
        IcsEvent(uid="event-2@redwire", summary="Call", start=datetime(2026, 12, 10, 9),
                 end=datetime(2026, 12, 10, 10)),
        IcsEvent(uid="event-3@redwire", summary="One day", start=datetime(2026, 12, 11),
                 end=datetime(2026, 12, 11), all_day=True),
    ], now=now)
    assert body.endswith("\r\n")
    assert "\n" not in body.replace("\r\n", ""), "CRLF only"
    lines = _unfold(body)
    assert lines[0] == "BEGIN:VCALENDAR" and "VERSION:2.0" in lines and lines[-2] == "END:VCALENDAR"
    assert "X-WR-CALNAME:RedWire (Ann\\, B)" in lines
    assert "DTSTART;VALUE=DATE:20261207" in lines and "DTEND;VALUE=DATE:20261210" in lines
    assert "DTSTART;VALUE=DATE:20261211" in lines and "DTEND;VALUE=DATE:20261212" in lines
    assert "DTSTAMP:20261201T083000Z" in lines            # last-modified, in UTC
    assert "DTSTAMP:20261214T120000Z" in lines            # no last-modified: now
    assert "DTSTART:20261210T090000" in lines            # floating
    assert lines.count("BEGIN:VEVENT") == lines.count("END:VEVENT") == 3


# ── log redaction ─────────────────────────────────────────────────────────

TOKEN = "rwcal_" + "Q" * 43


def test_token_redacted_from_uvicorn_access_log():
    import logging_setup
    from utils.calendar_feed import RedactFeedTokenFilter, redact_feed_token

    assert redact_feed_token(f"/api/calendar/feed/{TOKEN}.ics?tz=UTC") == "/api/calendar/feed/[redacted]?tz=UTC"
    assert redact_feed_token("/calendar/feed?start_date=x") == "/calendar/feed?start_date=x"

    logging_setup.install_redaction()
    access = logging.getLogger("uvicorn.access")
    assert any(isinstance(f, RedactFeedTokenFilter) for f in access.filters)
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                               ("10.0.0.1:5555", "GET", f"/calendar/feed/{TOKEN}.ics", "1.1", 200), None)
    for f in access.filters:
        f.filter(record)
    assert TOKEN not in record.getMessage() and "/calendar/feed/[redacted]" in record.getMessage()


def test_token_redacted_from_security_center_ingest():
    import json
    from utils.http_log_ingest import parse_line
    row = parse_line(json.dumps({"ts": "2026-12-14T10:00:00+00:00", "ip": "1.2.3.4", "method": "GET",
                                 "path": f"/api/calendar/feed/{TOKEN}.ics", "status": 200}))
    assert row["path"] == "/api/calendar/feed/[redacted]"


async def test_token_redacted_from_rate_limit_event(client, monkeypatch):
    import main
    from utils import security_events
    recorded = []

    async def _record(event_type, **kw):
        recorded.append(kw)

    async def _claim(key, ttl):
        recorded.append({"key": key})
        return True

    monkeypatch.setattr(security_events, "record_security_event", _record)
    monkeypatch.setattr("utils.cluster.claim", _claim)
    from starlette.requests import Request
    from slowapi.errors import RateLimitExceeded

    class _Limit:
        error_message = None
        limit = "60 per 1 minute"

    req = Request({"type": "http", "method": "GET", "path": f"/calendar/feed/{TOKEN}.ics", "headers": [],
                   "query_string": b"", "app": main.app})
    req.state.view_rate_limit = None
    try:
        await main._rate_limited(req, RateLimitExceeded(_Limit()))
    except Exception:
        pass  # slowapi's own 429 builder needs more app state; the event is recorded first
    assert recorded and TOKEN not in repr(recorded)


async def test_feed_link_create_and_revoke_are_security_events(client, db_session, make_user, authenticate_as,
                                                               security_events_on):
    """Like API tokens: the feed link is a long-lived bearer secret, so its
    creation, regeneration and revocation are on the security log."""
    from models.security_event import SecurityEvent
    me = await _subscriber(db_session, make_user)
    authenticate_as(me)
    token, _ = await _new_feed(client)
    await _new_feed(client)
    assert (await client.delete("/calendar/feed-token")).status_code == 204
    rows = (await db_session.execute(
        select(SecurityEvent).where(SecurityEvent.event_type.like("calendar_feed_%"))
        .order_by(SecurityEvent.created_at))).scalars().all()
    assert [(e.event_type, (e.details or {}).get("regenerated")) for e in rows] == [
        ("calendar_feed_created", False), ("calendar_feed_created", True), ("calendar_feed_revoked", None)]
    assert all(e.user_id == me.id for e in rows)
    assert not any(token in str(e.details) for e in rows), "the raw token is never logged"
