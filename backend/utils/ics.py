"""A small RFC 5545 (iCalendar) writer for the calendar subscribe feed.

Hand-written rather than a dependency: the feed only needs VEVENTs with a
handful of properties. What it guarantees:

- CRLF line endings, and content lines folded at 75 octets (a fold is CRLF
  plus one space; a UTF-8 sequence is never split).
- TEXT values escape backslash, semicolon, comma and newlines; other
  control characters (which TEXT can't carry) are dropped.
- All-day events are ``VALUE=DATE`` with an exclusive ``DTEND`` (the day
  after the last day).
- Timed events are UTC (``...Z``) when the caller passes a zone to read the
  wall-clock values in, else floating local time (RFC 5545 form #1), which
  shows the same wall clock RedWire does.
- ``DTSTAMP`` is always UTC.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

CRLF = "\r\n"
FOLD_AT = 75  # octets per physical line, CRLF excluded

# TEXT can't hold control characters other than HTAB (newlines are escaped
# before this runs).
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def escape_text(value: str) -> str:
    """Escape a TEXT property value (RFC 5545 3.3.11)."""
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    value = value.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")
    return _CONTROL.sub("", value)


def fold(line: str) -> str:
    """Fold one content line at 75 octets (RFC 5545 3.1). Continuation lines
    start with a single space, which counts toward their 75."""
    data = line.encode("utf-8")
    if len(data) <= FOLD_AT:
        return line
    parts: list[str] = []
    start, limit = 0, FOLD_AT
    while start < len(data):
        end = min(start + limit, len(data))
        # Back off so a multi-byte UTF-8 sequence stays whole: a byte of the
        # form 10xxxxxx continues the character before it.
        while end < len(data) and end > start and (data[end] & 0xC0) == 0x80:
            end -= 1
        parts.append(data[start:end].decode("utf-8"))
        start, limit = end, FOLD_AT - 1
    return (CRLF + " ").join(parts)


def _utc_stamp(dt: datetime) -> str:
    """A naive-UTC (the column convention) or aware datetime as UTC."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y%m%dT%H%M%SZ")


def _date(d: date) -> str:
    return d.strftime("%Y%m%d")


@dataclass
class IcsEvent:
    uid: str
    summary: str
    start: datetime
    end: datetime
    all_day: bool = False
    description: Optional[str] = None
    location: Optional[str] = None
    url: Optional[str] = None
    categories: Optional[str] = None
    transparent: bool = False
    last_modified: Optional[datetime] = None  # naive UTC


def _timed(dt: datetime, tz: Optional[ZoneInfo]) -> str:
    if tz is None:
        return dt.replace(tzinfo=None).strftime("%Y%m%dT%H%M%S")  # floating
    return _utc_stamp(dt.replace(tzinfo=tz))


def event_lines(ev: IcsEvent, *, now: datetime, tz: Optional[ZoneInfo] = None) -> list[str]:
    stamp = ev.last_modified or now
    lines = ["BEGIN:VEVENT", f"UID:{escape_text(ev.uid)}", f"DTSTAMP:{_utc_stamp(stamp)}"]
    if ev.all_day:
        first = ev.start.date()
        # Stored all-day ranges are inclusive of their last day; DTEND is
        # exclusive, so it is the day after (and at least a day after start).
        last = max(ev.end.date(), first)
        lines.append(f"DTSTART;VALUE=DATE:{_date(first)}")
        lines.append(f"DTEND;VALUE=DATE:{_date(last + timedelta(days=1))}")
    else:
        end = ev.end if ev.end >= ev.start else ev.start
        lines.append(f"DTSTART:{_timed(ev.start, tz)}")
        lines.append(f"DTEND:{_timed(end, tz)}")
    lines.append(f"SUMMARY:{escape_text(ev.summary)}")
    if ev.description:
        lines.append(f"DESCRIPTION:{escape_text(ev.description)}")
    if ev.location:
        lines.append(f"LOCATION:{escape_text(ev.location)}")
    if ev.url:
        lines.append(f"URL;VALUE=URI:{ev.url}")
    if ev.categories:
        lines.append(f"CATEGORIES:{escape_text(ev.categories)}")
    if ev.last_modified:
        lines.append(f"LAST-MODIFIED:{_utc_stamp(ev.last_modified)}")
    lines.append(f"TRANSP:{'TRANSPARENT' if ev.transparent else 'OPAQUE'}")
    lines.append("END:VEVENT")
    return lines


def render_calendar(name: str, events: Iterable[IcsEvent], *, now: datetime,
                    tz: Optional[ZoneInfo] = None) -> str:
    """A whole VCALENDAR as text, CRLF-terminated and folded."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//RedWire//Calendar Feed//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_text(name)}",
        "X-PUBLISHED-TTL:PT1H",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
    ]
    if tz is not None:
        lines.append(f"X-WR-TIMEZONE:{escape_text(tz.key)}")
    for ev in events:
        lines.extend(event_lines(ev, now=now, tz=tz))
    lines.append("END:VCALENDAR")
    return CRLF.join(fold(line) for line in lines) + CRLF
