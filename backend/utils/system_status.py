"""System status probes for Admin → About (``GET /admin/system-status``).

Each probe returns one item: ``state`` ok / warn / fail / unknown, a one-line
``summary`` and label/value ``details``. Probes that leave the process (object
store, Redis, TLS, disk) run with a timeout, blocking calls in a thread, and
a probe that errors or times out reports ``unknown`` instead of failing the
page. Nothing here returns a secret, a connection string or a host path:
volumes are named by role, the object store by bucket name.

Thresholds (module constants, so tests and the help text agree):
  disk free        < 10 % warn, < 5 % fail
  TLS certificate  < 30 days or self-signed warn, < 14 days fail
  last backup      none recorded or > 7 days warn, > 30 days fail;
                   the latest restore drill failed: warn
  Redis memory     > 90 % of maxmemory warn (when maxmemory is set)
  migrations       database revision(s) != the code's head(s): fail
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from datetime import datetime
from functools import lru_cache
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

DISK_WARN_PCT = 10.0
DISK_FAIL_PCT = 5.0
TLS_WARN_DAYS = 30
TLS_FAIL_DAYS = 14
BACKUP_WARN_DAYS = 7
BACKUP_FAIL_DAYS = 30
REDIS_WARN_PCT = 90.0

PROBE_TIMEOUT = 5.0           # each fast probe
OBJECT_STORE_TIMEOUT = 25.0   # a full bucket listing (then cached)
OBJECT_STORE_TTL = 600        # seconds a listing is reused
OBJECT_STORE_MAX_OBJECTS = 200_000  # per bucket; past it the count is a lower bound

# (role label, path in the backend container). Paths stay server-side.
DISK_PATHS = (
    ("Install directory", "/app/uploads"),
    ("Docker data disk", "/"),
)

_RANK = {"ok": 0, "unknown": 0, "warn": 1, "fail": 2}


def _item(key: str, label: str, state: str, summary: str,
          details: Optional[list[tuple[str, Any]]] = None, usage_pct: Optional[float] = None) -> dict:
    return {
        "key": key, "label": label, "state": state, "summary": summary,
        "details": [{"label": k, "value": "" if v is None else str(v)} for k, v in (details or [])],
        "usage_pct": None if usage_pct is None else round(usage_pct, 1),
    }


def human_bytes(n: Optional[float]) -> str:
    if n is None:
        return "unknown"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


async def _bounded(key: str, label: str, fn: Callable[[], Awaitable[dict]], timeout: Optional[float] = None) -> dict:
    timeout = timeout or PROBE_TIMEOUT
    try:
        return await asyncio.wait_for(fn(), timeout)
    except asyncio.TimeoutError:
        return _item(key, label, "unknown", f"No answer within {timeout:.0f} s.")
    except Exception as e:  # silent: reported as an unknown item
        logger.warning("system-status probe %s failed: %s", key, e)
        return _item(key, label, "unknown", f"Probe failed ({e.__class__.__name__}).")


# ── Version & migrations ────────────────────────────────────────────────

def version_item() -> dict:
    from version import VERSION
    commit = (os.getenv("GIT_COMMIT") or "").strip()
    return _item("version", "RedWire version", "ok", f"Running {VERSION}.",
                 [("Version", VERSION)] + ([("Commit", commit[:12])] if commit else []))


@lru_cache(maxsize=1)
def expected_heads() -> tuple[str, ...]:
    """The code's migration heads: core plus plugin branches, as
    ``migrate.py upgrade heads`` sees them. Fixed for the process's life."""
    from pathlib import Path
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    import migrate

    here = Path(migrate.__file__).resolve().parent
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "alembic"))
    cfg.set_main_option("version_locations", " ".join(
        [str(here / "alembic" / "versions")] + migrate._discover_plugin_version_dirs()))
    return tuple(sorted(ScriptDirectory.from_config(cfg).get_heads()))


async def migrations_item(db: AsyncSession) -> dict:
    key, label = "migrations", "Database migrations"
    if (await db.execute(text("select to_regclass('alembic_version')"))).scalar() is None:
        current: tuple[str, ...] = ()
    else:
        current = tuple(sorted(r[0] for r in (await db.execute(text("select version_num from alembic_version"))).all()))
    try:
        expected = await asyncio.wait_for(asyncio.to_thread(expected_heads), PROBE_TIMEOUT)
    except Exception as e:  # silent: reported as unknown
        logger.warning("system-status: couldn't read migration heads: %s", e)
        return _item(key, label, "unknown", "Couldn't read the code's migration heads.",
                     [("Database", ", ".join(current) or "none")])
    details = [("Database", ", ".join(current) or "none"), ("Expected", ", ".join(expected))]
    if not current:
        return _item(key, label, "unknown", "The database has no migration record.", details)
    if set(current) == set(expected):
        return _item(key, label, "ok", "Database is at the code's migration head.", details)
    return _item(key, label, "fail", "Database revision differs from the code's head — run python migrate.py upgrade heads "
                 "or check for a rolled-back image.", details)


# ── Database size ───────────────────────────────────────────────────────

async def database_item(db: AsyncSession) -> dict:
    size = (await db.execute(text("select pg_database_size(current_database())"))).scalar()
    ver = (await db.execute(text("show server_version"))).scalar()
    return _item("database", "PostgreSQL", "ok", f"Database size {human_bytes(size)}.",
                 [("Size", human_bytes(size)), ("Server", f"PostgreSQL {str(ver).split(' ')[0]}")])


# ── Object store ────────────────────────────────────────────────────────

_store_cache: dict = {"at": 0.0, "data": None}
_store_lock = asyncio.Lock()


def _store_client():
    """A client with short timeouts and no retries (the app's own client
    waits a minute per attempt, too long for a status page)."""
    import boto3
    from botocore.config import Config as BotoConfig
    from utils.storage import storage_service as s

    return boto3.client(
        "s3", endpoint_url=f"{'https' if s.secure else 'http'}://{s.endpoint}",
        aws_access_key_id=s.access_key, aws_secret_access_key=s.secret_key, region_name="us-east-1",
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"},
                          connect_timeout=3, read_timeout=10, retries={"max_attempts": 1}),
    )


def list_buckets_usage(deadline_s: float = OBJECT_STORE_TIMEOUT - 2) -> list[dict]:
    """Per bucket: objects, bytes, truncated (stopped at the object cap or the deadline)."""
    client = _store_client()
    stop = time.monotonic() + deadline_s
    out = []
    for b in client.list_buckets().get("Buckets", []):
        name, count, size, truncated = b["Name"], 0, 0, False
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=name, PaginationConfig={"PageSize": 1000}):
            for obj in page.get("Contents", []) or []:
                count += 1
                size += int(obj.get("Size") or 0)
            if count >= OBJECT_STORE_MAX_OBJECTS or time.monotonic() > stop:
                truncated = bool(page.get("IsTruncated"))
                break
        out.append({"bucket": name, "objects": count, "bytes": size, "truncated": truncated})
    return out


async def object_store_item(refresh: bool = False) -> dict:
    key, label = "object_store", "Object store"
    async with _store_lock:  # concurrent page loads share one listing
        fresh = _store_cache["data"] is not None and time.monotonic() - _store_cache["at"] < OBJECT_STORE_TTL
        if refresh or not fresh:
            try:
                buckets = await asyncio.wait_for(asyncio.to_thread(list_buckets_usage), OBJECT_STORE_TIMEOUT)
            except asyncio.TimeoutError:
                return _item(key, label, "unknown", f"Listing didn't finish within {OBJECT_STORE_TIMEOUT:.0f} s.")
            except Exception as e:  # silent: unreachable store reported as fail
                logger.warning("system-status: object store listing failed: %s", e)
                return _item(key, label, "fail", f"Object store unreachable ({e.__class__.__name__}) — uploads and downloads fail.")
            _store_cache.update(at=time.monotonic(), data=buckets, when=datetime.utcnow())
    buckets = _store_cache["data"]
    total_b = sum(b["bytes"] for b in buckets)
    total_n = sum(b["objects"] for b in buckets)
    more = any(b["truncated"] for b in buckets)
    details = [(f"Bucket {b['bucket']}", f"{b['objects']:,}{'+' if b['truncated'] else ''} objects, {human_bytes(b['bytes'])}")
               for b in buckets]
    details.append(("Counted at", _store_cache["when"].strftime("%Y-%m-%d %H:%M UTC")))
    return _item(key, label, "ok",
                 f"{total_n:,}{'+' if more else ''} objects, {human_bytes(total_b)}{' (partial count)' if more else ''}.",
                 details)


# ── Disk ────────────────────────────────────────────────────────────────

def _disk_usage() -> list[tuple[str, Any]]:
    seen, out = set(), []
    for label, path in DISK_PATHS:
        if not os.path.isdir(path):
            continue
        u = shutil.disk_usage(path)
        sig = (u.total, u.free >> 26)  # same filesystem → same total, free within 64 MB
        if sig in seen:
            continue
        seen.add(sig)
        out.append((label, u))
    return out


def disk_state(free_pct: float) -> str:
    return "fail" if free_pct < DISK_FAIL_PCT else "warn" if free_pct < DISK_WARN_PCT else "ok"


async def disk_item() -> dict:
    disks = await asyncio.to_thread(_disk_usage)
    if not disks:
        return _item("disk", "Disk space", "unknown", "No data volume visible to the backend.")
    worst, worst_pct, details = "ok", 100.0, []
    for label, u in disks:
        pct = 100.0 * u.free / u.total if u.total else 0.0
        st = disk_state(pct)
        if _RANK[st] > _RANK[worst]:
            worst = st
        worst_pct = min(worst_pct, pct)
        details.append((label, f"{human_bytes(u.free)} free of {human_bytes(u.total)} ({pct:.0f} % free)"))
    summary = f"Lowest free space {worst_pct:.0f} %."
    if worst != "ok":
        summary += " Clear old backups or Docker images (docker system prune), or grow the disk."
    return _item("disk", "Disk space", worst, summary, details, usage_pct=100.0 - worst_pct)


# ── Redis ───────────────────────────────────────────────────────────────

async def redis_item() -> dict:
    from utils.cluster import async_redis
    key, label = "redis", "Redis"
    client = await async_redis()
    if client is None:
        return _item(key, label, "fail", "Unreachable — sign-out, token revocation, rate limits and live updates are degraded.")
    await client.ping()
    info = await client.info("memory")
    used = int(info.get("used_memory") or 0)
    peak = int(info.get("used_memory_peak") or 0)
    maxmem = int(info.get("maxmemory") or 0)
    details = [("Memory used", human_bytes(used)), ("Peak", human_bytes(peak)),
               ("Limit (maxmemory)", human_bytes(maxmem) if maxmem else "none set")]
    pct = 100.0 * used / maxmem if maxmem else None
    if pct is not None and pct > REDIS_WARN_PCT:
        return _item(key, label, "warn", f"Reachable; memory at {pct:.0f} % of its limit.", details, usage_pct=pct)
    return _item(key, label, "ok", f"Reachable; using {human_bytes(used)}.", details, usage_pct=pct)


# ── TLS certificate ─────────────────────────────────────────────────────

def tls_state(days: int, self_signed: bool) -> str:
    if days < TLS_FAIL_DAYS:
        return "fail"
    return "warn" if days < TLS_WARN_DAYS or self_signed else "ok"


async def tls_item() -> dict:
    """The certificate nginx serves for the public hostname, read over the
    compose network (``nginx:443`` with that name as SNI)."""
    from urllib.parse import urlparse
    from routers.security_center import _tls_cert_days
    from utils.site_url import frontend_url

    key, label = "tls", "TLS certificate"
    host = urlparse(frontend_url()).hostname or "localhost"
    try:
        days, issuer, self_signed = await asyncio.wait_for(asyncio.to_thread(_tls_cert_days, host), PROBE_TIMEOUT)
    except Exception as e:  # silent: unknown, not a failure — the backend may simply not reach nginx
        return _item(key, label, "unknown", f"Couldn't read the certificate from nginx ({e.__class__.__name__}).",
                     [("Hostname", host)])
    st = tls_state(days, self_signed)
    summary = f"Expires in {days} days." if days >= 0 else f"Expired {-days} days ago."
    if st != "ok":
        summary += (" Self-signed: browsers warn. Run scripts/init-ssl.sh for Let's Encrypt." if self_signed and days >= TLS_WARN_DAYS
                    else " Check the certbot container: renewals should happen ~30 days ahead.")
    return _item(key, label, st, summary,
                 [("Hostname", host), ("Issuer", (issuer or "unknown") + (" (self-signed)" if self_signed else "")),
                  ("Days left", days)])


# ── Backups ─────────────────────────────────────────────────────────────

def backup_state(age_days: Optional[float]) -> str:
    """None = no backup recorded."""
    if age_days is None:
        return "warn"
    if age_days > BACKUP_FAIL_DAYS:
        return "fail"
    return "warn" if age_days > BACKUP_WARN_DAYS else "ok"


def _age(at: datetime, now: datetime) -> str:
    secs = max(0, (now - at).total_seconds())
    if secs < 3600:
        return f"{int(secs // 60)} min ago"
    if secs < 86400 * 2:
        return f"{int(secs // 3600)} h ago"
    return f"{int(secs // 86400)} days ago"


async def backup_item(db: AsyncSession) -> dict:
    from utils import backup_marker as bm
    key, label = "backup", "Last backup"
    m = await bm.read(db)
    now = datetime.utcnow()
    full, dbonly, verify = m[bm.KEY_BACKUP], m[bm.KEY_BACKUP_DB], m[bm.KEY_VERIFY]
    details: list[tuple[str, Any]] = []
    if full:
        details.append(("Full backup", f"{full.get('name', '?')}, {human_bytes(full.get('bytes'))}, {_age(full['at'], now)}"))
    if dbonly:
        details.append(("Database-only (pre-deploy)", f"{dbonly.get('name', '?')}, {_age(dbonly['at'], now)}"))
    if verify:
        details.append(("Restore drill", f"{'passed' if verify.get('ok') else 'FAILED'} on {verify.get('name', '?')}, {_age(verify['at'], now)}"))
    if not full:
        return _item(key, label, "warn", "No full backup recorded. Install the daily job: ./backup.sh --install-cron "
                     "(backups taken with an older backup.sh aren't recorded).", details)
    age_days = (now - full["at"]).total_seconds() / 86400
    st = backup_state(age_days)
    summary = f"Last full backup {_age(full['at'], now)}."
    if st != "ok":
        summary += " Check the backup cron job and backups/backup.log."
    if verify and not verify.get("ok"):
        st = "fail" if st == "fail" else "warn"
        summary += " The latest restore drill failed (see backups/backup.log)."
    return _item(key, label, st, summary, details)


# ── All together ────────────────────────────────────────────────────────

async def collect(db: AsyncSession, refresh: bool = False) -> dict:
    """Every probe. The DB-backed ones share the request session, so they
    run one after another; the rest run concurrently beside them."""
    others = asyncio.gather(
        _bounded("object_store", "Object store", lambda: object_store_item(refresh), OBJECT_STORE_TIMEOUT + 1),
        _bounded("disk", "Disk space", disk_item),
        _bounded("redis", "Redis", redis_item),
        _bounded("tls", "TLS certificate", tls_item, PROBE_TIMEOUT + 1),
    )
    db_items = [version_item()]
    for key, label, fn in (("migrations", "Database migrations", lambda: migrations_item(db)),
                           ("database", "PostgreSQL", lambda: database_item(db)),
                           ("backup", "Last backup", lambda: backup_item(db))):
        db_items.append(await _bounded(key, label, fn))
    store, disk, redis_, tls = await others
    items = [db_items[0], db_items[1], db_items[2], store, disk, redis_, tls, db_items[3]]
    # An unknown probe doesn't raise the overall state: it's shown as unknown.
    worst = max(_RANK[i["state"]] for i in items)
    overall = {0: "ok", 1: "warn", 2: "fail"}[worst]
    return {"overall": overall, "generated_at": datetime.utcnow(), "items": items}
