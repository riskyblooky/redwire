"""One heavy report render at a time, across every backend worker.

The paged PDF engine and the Word renderer each run in a child process that
can use hundreds of megabytes (docs/report-engine-weasyprint.md section 3).
Two at once could push the backend container over its memory cap, so they
share one slot:

- **Redis** (normal case): ``SET report:render:slot <token> NX EX <ttl>``
  with a random token; the expiry is longer than a render may run, so a slot
  can never stay held by a dead worker. A second key holds the holder's
  start time, so a waiting request can say how long ago the current render
  began. Release is a compare-and-delete in one Lua call: a worker never
  frees a slot it no longer owns.
  The slot opens its own connection for each render (see ``_client``).
- **Redis unreachable**: an ``fcntl.flock`` on a file in ``/tmp``. Both
  workers share the container's file system, so this still gives one at a
  time. (``cluster.claim`` deliberately returns True without Redis; that
  would allow two renders at once, so it is not used here.)

A request waits up to ``PDF_RENDER_QUEUE_WAIT_S`` (120 s) for the slot, then
gets ``SlotBusy`` (the route answers 503 with ``Retry-After``).

The light formats (Markdown, interactive HTML, ReportLab PDF, xlsx) keep the
per-worker ``_RENDER_SLOTS`` semaphore in ``routers/reports.py`` and don't
take this slot.

A render job (``utils/reports/jobs.py``) takes the slot itself around each
file it builds, whatever the format; the generation code it calls asks for
the slot again, and gets it at once: the slot is re-entrant within the task
holding it (a context variable), never across tasks.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import os
import secrets
import time
from typing import Optional

logger = logging.getLogger(__name__)

SLOT_KEY = 'report:render:slot'
STARTED_KEY = 'report:render:slot:started'
LOCK_FILE = os.path.join('/tmp', 'redwire-report-render.lock')


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


QUEUE_WAIT_S = _env_int('PDF_RENDER_QUEUE_WAIT_S', 120)
# The slot outlives the longest render (the paged engine's timeout, or
# Word's), so it expires by itself if a worker dies holding it.
SLOT_TTL_S = max(_env_int('PDF_RENDER_TIMEOUT_S', 300), _env_int('DOCX_RENDER_TIMEOUT_S', 120)) + 30

# The task holding the slot: a nested ``render_slot()`` in that same task (a
# render job calling the generate path) passes straight through. A task it
# starts inherits the value but is another task, so it still waits.
_HELD: contextvars.ContextVar[Optional[asyncio.Task]] = contextvars.ContextVar('report_render_slot_held',
                                                                                default=None)

_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  redis.call('del', KEYS[2])
  return redis.call('del', KEYS[1])
end
return 0
"""


class SlotBusy(Exception):
    """No slot within the wait. ``started_ago`` is how long the current
    render has been running (seconds), when known."""

    def __init__(self, started_ago: Optional[int] = None, retry_after: int = 30):
        self.started_ago = started_ago
        self.retry_after = retry_after
        when = f' (started {started_ago} s ago)' if started_ago is not None else ''
        super().__init__(f'Another report is being built{when}. Try again in a minute.')


async def _started_ago(r) -> Optional[int]:
    try:
        raw = await r.get(STARTED_KEY)
        return max(0, int(time.time() - float(raw))) if raw else None
    except Exception:  # silent: only the wait message's "started N s ago"; the 503 goes out without it
        return None


async def _acquire_redis(r, wait_s: float) -> bytes:
    """The slot's token once held; ``SlotBusy`` after ``wait_s``."""
    token = secrets.token_hex(16).encode()
    deadline = time.monotonic() + wait_s
    delay = 0.25
    while True:
        if await r.set(SLOT_KEY, token, nx=True, ex=SLOT_TTL_S):
            try:
                await r.set(STARTED_KEY, str(time.time()).encode(), ex=SLOT_TTL_S)
            except Exception:
                # Held, but don't leave it held by a request that is about
                # to fall back to the file lock.
                await _release_redis(r, token)
                raise
            return token
        if time.monotonic() >= deadline:
            raise SlotBusy(await _started_ago(r))
        await asyncio.sleep(min(delay, max(0.05, deadline - time.monotonic())))
        delay = min(delay * 1.5, 2.0)


async def _release_redis(r, token: bytes) -> None:
    try:
        await r.eval(_RELEASE_LUA, 2, SLOT_KEY, STARTED_KEY, token)
    except Exception:
        # It expires by itself (SLOT_TTL_S).
        logger.warning('render slot: release failed; it expires in %d s', SLOT_TTL_S, exc_info=True)


@contextlib.asynccontextmanager
async def _file_slot(wait_s: float):
    import fcntl
    fd = os.open(LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + wait_s
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    started = None
                    try:
                        started = max(0, int(time.time() - os.fstat(fd).st_mtime))
                    except OSError:
                        pass
                    raise SlotBusy(started)
                await asyncio.sleep(0.25)
        try:
            os.utime(fd)          # the holder's start time, for the wait message
        except OSError:
            pass
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


async def _client():
    """A Redis client of the slot's own, or None. Not the shared
    ``cluster.async_redis()`` one: a slot that is set but whose answer is
    lost (a broken connection) stays held until it expires, so the slot uses
    a connection made on the running event loop and closed afterwards."""
    try:
        import config
        import redis.asyncio as aioredis
        r = aioredis.from_url(config.redis_url(), socket_connect_timeout=2, socket_timeout=5)
        await r.ping()
        return r
    except Exception:
        logger.warning('render slot: Redis unreachable; using the local file lock', exc_info=True)
        return None


@contextlib.asynccontextmanager
async def render_slot(wait_s: Optional[float] = None):
    """Hold the cluster-wide render slot for the body of the ``async with``.
    Raises ``SlotBusy`` when it can't be had within ``wait_s``."""
    if _HELD.get() is not None and _HELD.get() is asyncio.current_task():
        yield
        return
    wait = QUEUE_WAIT_S if wait_s is None else wait_s
    r = await _client()
    token = None
    try:
        if r is not None:
            try:
                token = await _acquire_redis(r, wait)
            except SlotBusy:
                raise
            except Exception:
                logger.warning('render slot: Redis failed; using the local file lock', exc_info=True)
                token = None
        if token is None:
            async with _file_slot(wait):
                held = _HELD.set(asyncio.current_task())
                try:
                    yield
                finally:
                    _HELD.reset(held)
            return
        held = _HELD.set(asyncio.current_task())
        try:
            yield
        finally:
            _HELD.reset(held)
            await _release_redis(r, token)
    finally:
        if r is not None:
            try:
                await r.aclose()
            except Exception:  # silent: closing a connection we are done with
                pass
