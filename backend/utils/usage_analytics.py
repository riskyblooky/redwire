"""Anonymous feature-usage analytics (Admin → Usage).

The browser reports page views and tagged clicks as fixed feature names
(``page.engagement.vault``, ``report.generate.pdf``) with a count; the
names come from a list in the frontend code (src/lib/usage-features.ts),
never from what's on screen.

What is kept:
  * ``usage_daily``: per UTC day, feature and kind, how many events and how
    many different people (``users_1d/7d/30d``). No user ids.
  * Redis, for people counts only: one HyperLogLog per day and feature,
    fed ``HMAC(salt, user_id)``. A HyperLogLog holds a cardinality sketch,
    not a member list, so it can't be read back into users. The salt is
    random, lives only in Redis and is replaced every 90 days; the sketches
    expire after 35 days.

Write path: each worker adds events to an in-memory buffer and flushes it
every minute with an additive upsert, so two workers flushing at once is
fine. Every 15 minutes one worker (cluster claim) copies today's and
yesterday's people counts into the table.

Off by default (``usage_analytics_enabled``); when off nothing is stored.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, distinct, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

logger = logging.getLogger(__name__)

KINDS = ("VIEW", "CLICK")
ACTIVE_KEY = "_active"       # "anyone did anything" baseline, never sent by a client
ACTIVE_KIND = "ACTIVE"

MAX_EVENTS_PER_BATCH = 100
MAX_COUNT_PER_EVENT = 1000
MAX_KEYS_PER_DAY = 1000       # per worker; bounds what a hostile client can add

SETTING_ENABLED = "usage_analytics_enabled"
SETTING_RETENTION = "usage_retention_days"
DEFAULT_RETENTION_DAYS = 730

FLUSH_INTERVAL_S = 60
PEOPLE_INTERVAL_S = 15 * 60
HLL_TTL_S = 35 * 86400
SALT_TTL_S = 90 * 86400
_SALT_KEY = "rw:usage:salt"
_HLL_PREFIX = "rw:usage:hll:"

# area.feature[.variant...]: lowercase words, 2-5 segments, at most 64 chars.
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+){1,4}$")
# A segment that looks like data rather than a name: 4+ digits in a row, or a
# hex run of 8+ with a digit in it (ids, hashes, UUID pieces).
_DATA_RE = re.compile(r"\d{4,}|(?=[0-9a-f]*\d)[0-9a-f]{8,}")


def valid_key(key) -> bool:
    if not isinstance(key, str) or len(key) > 64 or not _KEY_RE.match(key):
        return False
    return not any(_DATA_RE.search(seg) for seg in key.split("."))


def today() -> date:
    return datetime.now(timezone.utc).date()


# ── Settings (cached per worker) ────────────────────────────────────────────

_enabled_cache: tuple[float, bool] = (0.0, False)
_ENABLED_TTL_S = 30


async def is_enabled(db) -> bool:
    global _enabled_cache
    at, value = _enabled_cache
    if time.monotonic() - at < _ENABLED_TTL_S:
        return value
    from models.auth_settings import AuthSetting
    row = await db.get(AuthSetting, SETTING_ENABLED)
    value = bool(row and (row.value or "").lower() == "true")
    _enabled_cache = (time.monotonic(), value)
    return value


def forget_enabled() -> None:
    global _enabled_cache
    _enabled_cache = (0.0, False)


async def get_settings(db) -> dict:
    from models.auth_settings import AuthSetting
    rows = (await db.execute(select(AuthSetting).where(
        AuthSetting.key.in_((SETTING_ENABLED, SETTING_RETENTION))))).scalars().all()
    stored = {r.key: r.value for r in rows}
    try:
        retention = int(stored.get(SETTING_RETENTION) or DEFAULT_RETENTION_DAYS)
    except ValueError:
        retention = DEFAULT_RETENTION_DAYS
    return {"enabled": (stored.get(SETTING_ENABLED) or "").lower() == "true", "retention_days": retention}


async def save_settings(db, values: dict, user_id: str) -> dict:
    """Save enabled / retention_days. Commits the caller's session."""
    from models.auth_settings import set_auth_setting
    if "enabled" in values and values["enabled"] is not None:
        await set_auth_setting(db, SETTING_ENABLED, "true" if values["enabled"] else "false", user_id)
    if values.get("retention_days") is not None:
        await set_auth_setting(db, SETTING_RETENTION, str(int(values["retention_days"])), user_id)
    await db.commit()
    forget_enabled()
    return await get_settings(db)


# ── Ingest ──────────────────────────────────────────────────────────────────

_buffer: dict[tuple[date, str, str], int] = {}
_keys_today: tuple[date | None, set] = (None, set())


def _admit(day: date, key: str) -> bool:
    global _keys_today
    d, seen = _keys_today
    if d != day:
        _keys_today = (day, set())
        d, seen = _keys_today
    if key in seen:
        return True
    if len(seen) >= MAX_KEYS_PER_DAY:
        return False
    seen.add(key)
    return True


def accept(events) -> list[str]:
    """Validate a batch and add it to this worker's buffer. Returns the keys
    taken (for the people count). Bad entries are dropped silently."""
    day = today()
    taken = []
    for ev in list(events or [])[:MAX_EVENTS_PER_BATCH]:
        key, kind, n = ev.get("k"), ev.get("t"), ev.get("n", 1)
        if kind not in KINDS or not valid_key(key):
            continue
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            continue
        if not _admit(day, key):
            continue
        b = (day, key, kind)
        _buffer[b] = _buffer.get(b, 0) + min(n, MAX_COUNT_PER_EVENT)
        taken.append(key)
    return taken


async def _write(db, batch) -> None:
    """Add a batch of counts (additive upsert). Commits the session."""
    from models.usage import UsageDaily
    for (day, key, kind), n in sorted(batch.items()):
        stmt = pg_insert(UsageDaily).values(day=day, feature_key=key, kind=kind, events=n)
        await db.execute(stmt.on_conflict_do_update(
            constraint="uq_usage_daily_day_key_kind",
            set_={"events": UsageDaily.events + stmt.excluded.events}))
    await db.commit()


async def flush_into(db) -> int:
    """Write this worker's buffer through the caller's session (commits it);
    used before reading so the page includes the latest counts."""
    global _buffer
    if not _buffer:
        return 0
    batch, _buffer = _buffer, {}
    await _write(db, batch)
    return len(batch)


async def flush(session_factory=None) -> int:
    """Write this worker's buffer with an additive upsert. On failure the
    counts go back into the buffer for the next try."""
    global _buffer
    if not _buffer:
        return 0
    batch, _buffer = _buffer, {}
    if session_factory is None:
        import database
        session_factory = database.AsyncSessionLocal
    try:
        async with session_factory() as db:
            await _write(db, batch)
    except Exception:
        logger.warning("usage analytics: flush failed; keeping %d counts for the next try", len(batch), exc_info=True)
        for k, n in batch.items():
            _buffer[k] = _buffer.get(k, 0) + n
        return 0
    return len(batch)


# ── People counts (HyperLogLog over anonymised ids) ─────────────────────────

_salt_cache: tuple[float, bytes | None] = (0.0, None)
_SALT_CACHE_S = 600


async def _salt(r) -> bytes | None:
    global _salt_cache
    at, salt = _salt_cache
    if salt and time.monotonic() - at < _SALT_CACHE_S:
        return salt
    await r.set(_SALT_KEY, os.urandom(32), nx=True, ex=SALT_TTL_S)
    salt = await r.get(_SALT_KEY)
    _salt_cache = (time.monotonic(), salt)
    return salt


def _hll(day: date, key: str) -> str:
    return f"{_HLL_PREFIX}{day.isoformat()}:{key}"


async def count_person(user_id: str, keys: list[str]) -> None:
    """Add this person, anonymised, to each key's sketch for today and to the
    "active" baseline. Best effort: without Redis the people figures for the
    period read as unknown."""
    from utils.cluster import async_redis
    r = await async_redis()
    if r is None:
        return
    try:
        salt = await _salt(r)
        if not salt:
            return
        anon = hmac.new(salt, user_id.encode(), hashlib.sha256).hexdigest()[:32]
        day = today()
        pipe = r.pipeline()
        for key in set(keys) | {ACTIVE_KEY}:
            pipe.pfadd(_hll(day, key), anon)
            pipe.expire(_hll(day, key), HLL_TTL_S)
        await pipe.execute()
    except Exception:
        logger.warning("usage analytics: people count skipped (Redis)", exc_info=True)


async def roll_up_people(session_factory=None, days=None) -> int:
    """Copy people counts for the given days (default today and yesterday)
    into usage_daily. Overwrites, so running it twice is harmless. Uses and
    commits its own session."""
    from models.usage import UsageDaily
    from utils.cluster import async_redis
    r = await async_redis()
    if r is None:
        return 0
    if session_factory is None:
        import database
        session_factory = database.AsyncSessionLocal
    days = days or (today(), today() - timedelta(days=1))
    written = 0
    async with session_factory() as db:
        for day in days:
            keys = set((await db.execute(
                select(distinct(UsageDaily.feature_key)).where(UsageDaily.day == day))).scalars())
            keys.add(ACTIVE_KEY)
            for key in sorted(keys):
                one = await r.pfcount(_hll(day, key))
                week = await r.pfcount(*[_hll(day - timedelta(days=i), key) for i in range(7)])
                month = await r.pfcount(*[_hll(day - timedelta(days=i), key) for i in range(30)])
                if key == ACTIVE_KEY:
                    if not month:
                        continue
                    stmt = pg_insert(UsageDaily).values(
                        day=day, feature_key=key, kind=ACTIVE_KIND, events=0,
                        users_1d=one, users_7d=week, users_30d=month)
                    await db.execute(stmt.on_conflict_do_update(
                        constraint="uq_usage_daily_day_key_kind",
                        set_={"users_1d": one, "users_7d": week, "users_30d": month}))
                else:
                    await db.execute(update(UsageDaily)
                                     .where(UsageDaily.day == day, UsageDaily.feature_key == key)
                                     .values(users_1d=one, users_7d=week, users_30d=month))
                written += 1
        await db.commit()
    return written


# ── Reading ─────────────────────────────────────────────────────────────────

async def _live_people(keys) -> dict | None:
    """{key: (last 7 days, last 30 days)} straight from the sketches, or None
    without Redis."""
    from utils.cluster import async_redis
    r = await async_redis()
    if r is None:
        return None
    day = today()
    try:
        pipe = r.pipeline()
        for key in keys:
            pipe.pfcount(*[_hll(day - timedelta(days=i), key) for i in range(7)])
            pipe.pfcount(*[_hll(day - timedelta(days=i), key) for i in range(30)])
        counts = await pipe.execute()
    except Exception:
        logger.warning("usage analytics: people counts unavailable (Redis)", exc_info=True)
        return None
    return {k: (counts[2 * i], counts[2 * i + 1]) for i, k in enumerate(keys)}


async def summary(db, days: int) -> dict:
    """Per feature: events in the window, the last day used, 12 weekly totals,
    people now (7 / 30 days) and the most people in any 30 days of the window."""
    from sqlalchemy import func
    from models.usage import UsageDaily
    end = today()
    since = end - timedelta(days=days - 1)
    weeks_since = end - timedelta(days=12 * 7 - 1)
    rows = (await db.execute(
        select(UsageDaily.feature_key, UsageDaily.kind,
               func.sum(UsageDaily.events), func.max(UsageDaily.day), func.max(UsageDaily.users_30d))
        .where(UsageDaily.day >= since, UsageDaily.kind != ACTIVE_KIND)
        .group_by(UsageDaily.feature_key, UsageDaily.kind))).all()
    weekly_rows = (await db.execute(
        select(UsageDaily.feature_key, UsageDaily.kind, UsageDaily.day, UsageDaily.events)
        .where(UsageDaily.day >= weeks_since, UsageDaily.kind != ACTIVE_KIND))).all()
    weekly: dict = {}
    for key, kind, day, n in weekly_rows:
        w = weekly.setdefault((key, kind), [0] * 12)
        w[11 - (end - day).days // 7] += n or 0
    peak_active = (await db.execute(
        select(func.max(UsageDaily.users_30d))
        .where(UsageDaily.day >= since, UsageDaily.feature_key == ACTIVE_KEY))).scalar()

    keys = sorted({r[0] for r in rows})
    live = await _live_people(keys + [ACTIVE_KEY])
    features = []
    for key, kind, events, last_day, peak in rows:
        now7, now30 = live.get(key, (None, None)) if live is not None else (None, None)
        features.append({
            "key": key, "kind": kind, "events": int(events or 0),
            "last_day": last_day.isoformat() if last_day else None,
            "weekly": weekly.get((key, kind), [0] * 12),
            "users_7d": now7, "users_30d": now30, "peak_users_30d": peak,
        })
    features.sort(key=lambda f: (-f["events"], f["key"]))
    a7, a30 = live.get(ACTIVE_KEY, (None, None)) if live is not None else (None, None)
    return {
        "days": days, "since": since.isoformat(), "until": end.isoformat(),
        "people_available": live is not None,
        "active": {"users_7d": a7, "users_30d": a30, "peak_users_30d": peak_active},
        "features": features,
    }


# ── Background loop, retention, purge ───────────────────────────────────────

async def run_forever(session_factory=None) -> None:
    """Flush every minute; roll people counts up every 15 minutes (one
    worker, by cluster claim). Flushes once more on shutdown."""
    from utils.cluster import claim
    last_people = 0.0
    try:
        while True:
            await asyncio.sleep(FLUSH_INTERVAL_S)
            await flush(session_factory)
            if time.monotonic() - last_people >= PEOPLE_INTERVAL_S:
                last_people = time.monotonic()
                try:
                    if await claim("usage-people", PEOPLE_INTERVAL_S - 60):
                        await roll_up_people(session_factory)
                except Exception:
                    logger.warning("usage analytics: people roll-up failed", exc_info=True)
    except asyncio.CancelledError:
        await flush(session_factory)
        raise


async def prune(db) -> int:
    """Delete rows older than the retention setting (0 keeps everything).
    The caller commits."""
    from models.usage import UsageDaily
    days = (await get_settings(db))["retention_days"]
    if days <= 0:
        return 0
    result = await db.execute(delete(UsageDaily).where(UsageDaily.day < today() - timedelta(days=days)))
    return result.rowcount or 0


async def purge(db) -> int:
    """Delete every row, sketch and the salt. Commits the caller's session."""
    global _buffer, _salt_cache
    from models.usage import UsageDaily
    from utils.cluster import async_redis
    _buffer = {}
    result = await db.execute(delete(UsageDaily))
    await db.commit()
    r = await async_redis()
    if r is not None:
        try:
            keys = [k async for k in r.scan_iter(match=_HLL_PREFIX + "*", count=500)]
            if keys:
                await r.delete(*keys)
            await r.delete(_SALT_KEY)
        except Exception:
            logger.warning("usage analytics: purge could not clear Redis", exc_info=True)
    _salt_cache = (0.0, None)
    return result.rowcount or 0
