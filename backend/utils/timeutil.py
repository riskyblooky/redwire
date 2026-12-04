"""Datetime normalisation for the naive-UTC DateTime columns.

Every DateTime column stores naive values. Two kinds of value land there,
and they need different handling of a client-supplied offset:

- **Instants** (created/updated stamps, feed publish times, stats ranges,
  expiries, optimistic-concurrency tokens) are naive *UTC*:
  ``to_naive_utc`` converts to UTC first, then drops the zone.
- **Wall-clock values** (calendar events from a datetime-local input,
  engagement and phase dates) mean "this date/time where the user is":
  ``wall_clock`` keeps the clock reading and drops the zone. Converting
  would move a midnight start date onto the previous day.

The API emits naive datetimes; the frontend reads instants with
``parseUTCDate`` and wall-clock values as local.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional


def utcnow() -> datetime:
    """Current time as naive UTC (the column convention)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """An instant as naive UTC: an aware value is converted, a naive one is
    taken to be UTC already."""
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def wall_clock(dt: Optional[datetime]) -> Optional[datetime]:
    """A wall-clock value with any zone dropped, the clock reading kept."""
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.replace(tzinfo=None)


def parse_iso_utc(value: str) -> datetime:
    """Parse an ISO-8601 instant (``Z`` or offset or naive-as-UTC) to naive UTC."""
    return to_naive_utc(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))


def parse_iso_range_end(value: str) -> datetime:
    """The inclusive upper bound of a date range: a bare date ("2026-12-03")
    means through the end of that day, not its first instant; a datetime is
    taken as given. Shared by stats and dashboard-widget ranges."""
    end = parse_iso_utc(value)
    if len(value.strip()) == 10:
        end = end + timedelta(days=1) - timedelta(microseconds=1)
    return end
