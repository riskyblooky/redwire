"""The per-user iCal subscribe feed: token handling, log redaction, and the
feed contents (GET /calendar/feed/{token}.ics).

Token: ``rwcal_`` + 32 random bytes urlsafe-base64. Only its SHA-256 hex is
stored (models.calendar.CalendarFeedToken), the same scheme as API tokens.
The lookup is by hash, so the stored value is never compared against the
raw token; the final ``hmac.compare_digest`` is belt and braces.

The token sits in the URL path, so every place that logs request paths
redacts it: uvicorn's access log (``RedactFeedTokenFilter`` in
logging_setup), the 429 security event (main.py), the Security Center's
nginx-log ingest (utils/http_log_ingest), and nginx's own access logs (the
``$log_path`` map in nginx/nginx.conf).

Contents are built at request time from what the owner can see right now,
and kept to what the calendar page shows:
- engagements the owner is assigned to and may view (engagement_view on
  that engagement, or a role that reads every engagement): name, client
  name (unless hidden), dates as an all-day span, and a link back;
- shared calendar events (title, description, location, times), which
  every calendar_view holder sees on the calendar page;
- out-of-office blocks, which calendar_view holders also see there.
No scope, targets, contacts, findings or engagement descriptions.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from utils.ics import IcsEvent, render_calendar

TOKEN_PREFIX = "rwcal_"
# The prefix plus token_urlsafe(32) (43 chars); anything else is refused
# before it reaches the database.
_TOKEN_RE = re.compile(r"^rwcal_[A-Za-z0-9_-]{43}$")

# How far back / ahead the feed reaches. A subscription is for planning;
# years of history only make every poll heavier.
PAST = timedelta(days=180)
AHEAD = timedelta(days=730)


def new_token() -> tuple[str, str]:
    """(raw token, its SHA-256 hex)."""
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def well_formed(raw: str) -> bool:
    return bool(_TOKEN_RE.match(raw or ""))


def hashes_match(stored: str, raw: str) -> bool:
    return hmac.compare_digest(stored, hash_token(raw))


# ── log redaction ─────────────────────────────────────────────────────────

_FEED_PATH = re.compile(r"(/calendar/feed/)[^/?#\s\"']+")


def redact_feed_token(text: str) -> str:
    """``/api/calendar/feed/<token>.ics`` → ``/api/calendar/feed/[redacted]``."""
    if not isinstance(text, str) or "/calendar/feed/" not in text:
        return text
    return _FEED_PATH.sub(r"\1[redacted]", text)


class RedactFeedTokenFilter(logging.Filter):
    """Redacts feed tokens from a record's message and string args.
    uvicorn's access log passes the path as an arg:
    ``'%s - "%s %s HTTP/%s" %d'`` with (client, method, path, version, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_feed_token(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact_feed_token(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: redact_feed_token(v) if isinstance(v, str) else v for k, v in record.args.items()}
        return True


# ── feed contents ─────────────────────────────────────────────────────────

def parse_tz(name: Optional[str]) -> Optional[ZoneInfo]:
    """An IANA zone name from the feed URL, or None (floating times)."""
    if not name or len(name) > 64 or not re.fullmatch(r"[A-Za-z0-9_+\-/]+", name):
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


async def build_feed(db: AsyncSession, user, *, hide_client_names: bool,
                     tz: Optional[ZoneInfo], now: datetime) -> str:
    """The owner's feed as ICS text. The caller has already checked the
    owner is active and holds calendar_view."""
    from auth.rbac import scope_filter
    from models.associations import EngagementAssignment
    from models.calendar import CalendarEvent
    from models.engagement import Engagement
    from models.permission import Permission
    from utils.site_url import frontend_url

    window_start, window_end = now - PAST, now + AHEAD
    base = frontend_url()
    events: list[IcsEvent] = []

    # Engagements: the owner's own (assigned), and only those they may view.
    eng_q = (
        select(Engagement)
        .join(EngagementAssignment, EngagementAssignment.engagement_id == Engagement.id)
        .where(
            EngagementAssignment.user_id == user.id,
            Engagement.start_date.is_not(None),
            Engagement.start_date <= window_end,
            or_(Engagement.end_date >= window_start,
                and_(Engagement.end_date.is_(None), Engagement.start_date >= window_start)),
        )
        .order_by(Engagement.start_date, Engagement.id)
    )
    clause = scope_filter(user, Engagement.id, Permission.ENGAGEMENT_VIEW)
    if clause is not None:
        eng_q = eng_q.where(clause)
    for eng in (await db.execute(eng_q)).scalars().unique().all():
        title = eng.name if hide_client_names or not eng.client_name else f"{eng.name} ({eng.client_name})"
        link = f"{base}/engagements/{eng.id}"
        events.append(IcsEvent(
            uid=f"engagement-{eng.id}@redwire",
            summary=title,
            start=eng.start_date,
            end=eng.end_date or eng.start_date,
            all_day=True,
            description=f"Open in RedWire: {link}",
            url=link,
            categories="Engagement",
            transparent=True,  # a weeks-long span shouldn't block free/busy
            last_modified=getattr(eng, "updated_at", None),
        ))

    # Shared events and out-of-office blocks, as the calendar page shows them
    # to any calendar_view holder.
    ev_q = (
        select(CalendarEvent)
        .where(CalendarEvent.start_time <= window_end, CalendarEvent.end_time >= window_start)
        .order_by(CalendarEvent.start_time, CalendarEvent.id)
    )
    for ev in (await db.execute(ev_q)).scalars().all():
        is_ooo = ev.event_type == "OOO"
        events.append(IcsEvent(
            uid=f"event-{ev.id}@redwire",
            summary=ev.title,
            start=ev.start_time,
            end=ev.end_time,
            all_day=bool(ev.is_all_day),
            description=None if is_ooo else ev.description,
            location=ev.location,
            categories="Out of office" if is_ooo else "Event",
            # Someone else's OOO isn't the subscriber's busy time; their own is.
            transparent=is_ooo and ev.created_by != user.id,
            last_modified=ev.updated_at,
        ))

    name = f"RedWire ({user.full_name or user.username})"
    return render_calendar(name, events, now=now, tz=tz)
