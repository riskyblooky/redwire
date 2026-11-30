"""Instants are converted to UTC; wall-clock values keep their reading."""

from datetime import datetime, timedelta, timezone

from utils.intel_refresh import _parse_rss_date
from utils.timeutil import parse_iso_utc, to_naive_utc, wall_clock

PLUS2 = timezone(timedelta(hours=2))


def test_instant_is_converted():
    assert to_naive_utc(datetime(2026, 5, 1, 12, 0, tzinfo=PLUS2)) == datetime(2026, 5, 1, 10, 0)
    assert to_naive_utc(datetime(2026, 5, 1, 12, 0)) == datetime(2026, 5, 1, 12, 0)
    assert to_naive_utc(None) is None


def test_wall_clock_keeps_the_reading():
    # A midnight start date must not slide onto the previous day.
    assert wall_clock(datetime(2026, 5, 1, 0, 0, tzinfo=PLUS2)) == datetime(2026, 5, 1, 0, 0)


def test_parse_iso_utc():
    assert parse_iso_utc("2026-05-01T12:00:00Z") == datetime(2026, 5, 1, 12, 0)
    assert parse_iso_utc("2026-05-01T12:00:00+02:00") == datetime(2026, 5, 1, 10, 0)
    assert parse_iso_utc("2026-05-01T12:00:00") == datetime(2026, 5, 1, 12, 0)


def test_rss_pubdate_offset_is_converted():
    # Used to drop "+0200" and store the item two hours late.
    assert _parse_rss_date("Fri, 01 May 2026 12:00:00 +0200") == datetime(2026, 5, 1, 10, 0)
