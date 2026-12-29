"""Render jobs: build reports in the background (docs/report-engine-weasyprint.md
3.6, milestone M11).

``POST /reports/jobs`` (``routers/report_jobs.py``) checks the request and
queues a job; the worker that took the request builds it, in order with
every other job of every worker, one render at a time; the creator polls
``GET /reports/jobs/{id}`` (and gets a ``report_job_updated`` nudge on their
``user`` WebSocket channel) and downloads the files when it is done. One job
can build several files ("one click, several files": the full report, an
executive brief, the findings spreadsheet, an attestation letter), each from
its own layout and format, sharing everything else.

Where things live

- **The job** (state, progress, items, files, errors): one JSON value in
  Redis, ``report:job:<id>``. While queued or running it expires after
  ``ACTIVE_TTL_S`` (refreshed by the heartbeat); once finished after
  ``RESULT_TTL_S`` (``REPORT_JOB_RESULT_TTL_S``, default one hour). Nothing
  is in the database: a job is a hand-off, not a record. (Saving a file to
  the engagement does make a record: ``store_generated_report``, while the
  job runs or later from the finished file.)
- **The order**: ``report:jobs:queue``, a sorted set of the queued and
  running jobs by the time they were queued. The job at the head runs; the
  rest wait. Queue position is the rank.
- **The lease**: ``report:job:<id>:lease``, refreshed every
  ``HEARTBEAT_S`` by the worker that owns the job, from the moment it is
  queued. A worker that dies stops refreshing it; once it lapses
  (``LEASE_S``) whoever looks next (the queue head check, a GET, the sweep)
  marks the job failed, so it never stays "running" for ever and never
  blocks the queue.
- **The files**: the object store, under ``report-jobs/<id>/<n>``. Every key
  is entered in ``report:jobs:files`` (a sorted set scored by when it may be
  deleted) *before* it is uploaded, so the sweep removes it even if the
  worker died between the upload and the job's record.
- **A cancel**: ``report:job:<id>:cancel``. A queued job is cancelled at
  once; a running one stops before its next file (the render in progress
  finishes: it runs in a child process of another worker, maybe).

The PDF password is never written to Redis or the object store: the job's
request stays in the memory of the worker that runs it (the worker that
took the request), which is also why the job is not handed to another
worker. Each built file keeps a ``record`` in the job (its settings without
the password, layout, theme, finding numbers: what saving it to the
engagement records); the API never returns it.

Concurrency: the job holds the cluster-wide render slot
(``render_slot.py``) around each file it builds, whatever the format; the
synchronous /reports/generate keeps using the slot as before, so the two
take turns. Between two files of one job a synchronous request may slip in.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


# Redis keys (module attributes so tests can isolate them).
KEY_PREFIX = 'report:job:'
QUEUE_KEY = 'report:jobs:queue'
ACTIVE_KEY = 'report:jobs:active'
FILES_KEY = 'report:jobs:files'
USER_KEY_PREFIX = 'report:jobs:user:'
STORAGE_PREFIX = 'report-jobs/'

RESULT_TTL_S = _env_int('REPORT_JOB_RESULT_TTL_S', 3600, 60)
LEASE_S = _env_int('REPORT_JOB_LEASE_S', 60, 5)
HEARTBEAT_S = max(1.0, LEASE_S / 4)
ACTIVE_TTL_S = 6 * 3600
# A file uploaded by a job that never finished: deleted this long after its
# upload (a finished job's files go RESULT_TTL_S after it finished).
ORPHAN_GRACE_S = 2 * 3600
# How often a waiting job looks at the queue and the slot.
POLL_S = 2.0
SWEEP_INTERVAL_S = 300
MAX_ACTIVE_PER_USER = _env_int('REPORT_JOB_MAX_PER_USER', 3)
MAX_QUEUE = _env_int('REPORT_JOB_MAX_QUEUE', 20)
MAX_ITEMS = 6

QUEUED, RUNNING, DONE, FAILED, CANCELLED = 'queued', 'running', 'done', 'failed', 'cancelled'
ACTIVE_STATES = (QUEUED, RUNNING)

GENERIC_ERROR = 'Report generation failed. Check server logs for details.'
DEAD_ERROR = ('The server stopped while this job was queued or being built. Start it again.')
RESTART_ERROR = 'The server restarted while this job was being built. Start it again.'


class JobsUnavailable(Exception):
    """Redis is unreachable: jobs can't be queued (generate synchronously)."""


# ── Redis ───────────────────────────────────────────────────────────────────

_client = None
_client_loop = None
_failed_at = 0.0


async def redis():
    """A client on the running event loop, or None while Redis is down."""
    global _client, _client_loop, _failed_at
    loop = asyncio.get_running_loop()
    if _client is not None and _client_loop is loop:
        return _client
    if time.monotonic() - _failed_at < 10:
        return None
    try:
        import config
        import redis.asyncio as aioredis
        c = aioredis.from_url(config.redis_url(), socket_connect_timeout=2, socket_timeout=5)
        await c.ping()
    except Exception:
        _failed_at = time.monotonic()
        logger.warning('report jobs: Redis unreachable', exc_info=True)
        return None
    _client, _client_loop = c, loop
    return c


def _key(job_id: str) -> str:
    return KEY_PREFIX + job_id


def _lease_key(job_id: str) -> str:
    return KEY_PREFIX + job_id + ':lease'


def _cancel_key(job_id: str) -> str:
    return KEY_PREFIX + job_id + ':cancel'


def _user_key(user_id: str) -> str:
    return USER_KEY_PREFIX + user_id


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat() + 'Z'


async def load(r, job_id: str) -> Optional[dict]:
    raw = await r.get(_key(job_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


async def _save(r, job: dict) -> None:
    ttl = ACTIVE_TTL_S if job['state'] in ACTIVE_STATES else RESULT_TTL_S
    await r.set(_key(job['id']), json.dumps(job), ex=ttl)


async def claim_save(r, job_id: str, n: int) -> bool:
    """One save of a file at a time (a double click must not save it twice)."""
    return bool(await r.set(f'{_key(job_id)}:save:{n}', b'1', nx=True, ex=120))


async def release_save(r, job_id: str, n: int) -> None:
    await r.delete(f'{_key(job_id)}:save:{n}')


async def mark_saved(r, job_id: str, n: int, report_id: str, evidence_id: str) -> None:
    """Record on a finished job that a file was saved. Keeps the job's expiry,
    and never brings back one deleted meanwhile."""
    job = await load(r, job_id)
    if job is None:
        return
    for f in job.get('files') or []:
        if f.get('n') == n:
            f.update(saved_report_id=report_id, saved_evidence_id=evidence_id, save_error=None)
    await r.set(_key(job_id), json.dumps(job), xx=True, keepttl=True)
    await _announce(job)


async def _announce(job: dict) -> None:
    """A live nudge to the creator's ``user`` channel (best effort)."""
    try:
        from utils.collaboration import broadcast_live
        await broadcast_live('user', job['user_id'], 'report_job_updated', job['user_id'],
                             job_id=job['id'], state=job['state'], engagement_id=job['engagement_id'])
    except Exception:  # silent: polling still finds it
        logger.debug('report job nudge failed', exc_info=True)


async def update(r, job_id: str, **changes) -> Optional[dict]:
    """Read-modify-write the job. A job already finished is left alone
    (a late heartbeat or progress write never revives it)."""
    job = await load(r, job_id)
    if job is None:
        return None
    if job['state'] not in ACTIVE_STATES:
        return job
    state_before, progress_before = job['state'], job.get('progress')
    job.update(changes)
    if job['state'] not in ACTIVE_STATES:
        job.setdefault('finished_at', None)
        job['finished_at'] = job['finished_at'] or _now_iso()
        job['expires_at'] = datetime.fromtimestamp(time.time() + RESULT_TTL_S, timezone.utc) \
            .replace(tzinfo=None).isoformat() + 'Z'
    await _save(r, job)
    if job['state'] != state_before or job.get('progress') != progress_before:
        await _announce(job)
    return job


# ── files ───────────────────────────────────────────────────────────────────

def storage_key(job_id: str, n: int) -> str:
    return f'{STORAGE_PREFIX}{job_id}/{n}'


async def _register_file(r, key: str, delete_at: float) -> None:
    await r.zadd(FILES_KEY, {key: delete_at})


async def _delete_files(r, keys) -> None:
    from utils.storage import storage_service
    for key in keys:
        try:
            await storage_service.delete_file(key)
        except Exception:
            logger.warning('report job file %s: delete failed; the sweep retries', key, exc_info=True)
            continue
        try:
            await r.zrem(FILES_KEY, key)
        except Exception:  # silent: the sweep's delete of a missing object is harmless
            pass


async def delete_results(r, job: dict) -> None:
    await _delete_files(r, [f['storage_key'] for f in job.get('files') or []])


# ── the queue and the lease ─────────────────────────────────────────────────

async def expire_if_dead(r, job_id: str, job: Optional[dict] = None) -> Optional[dict]:
    """A queued or running job whose lease lapsed: its worker died. Mark it
    failed, take it out of the queue and delete what it uploaded."""
    job = job if job is not None else await load(r, job_id)
    if job is not None and job['state'] in ACTIVE_STATES and not await r.exists(_lease_key(job_id)):
        logger.warning('report job %s: lease lapsed while %s; marking it failed', job_id, job['state'])
        job = await update(r, job_id, state=FAILED, error=DEAD_ERROR, progress=None)
        if job:
            await delete_results(r, job)
    if job is None or job['state'] not in ACTIVE_STATES:
        await r.zrem(QUEUE_KEY, job_id)
        await r.srem(ACTIVE_KEY, job_id)
    return job


async def queue_head(r) -> Optional[str]:
    """The job whose turn it is, after dropping dead ones from the head."""
    for _ in range(MAX_QUEUE + 50):
        ids = await r.zrange(QUEUE_KEY, 0, 0)
        if not ids:
            return None
        jid = ids[0].decode() if isinstance(ids[0], bytes) else ids[0]
        job = await load(r, jid)
        if job is not None and job['state'] in ACTIVE_STATES and await r.exists(_lease_key(jid)):
            return jid
        await expire_if_dead(r, jid, job)
    return None


async def queue_position(r, job_id: str) -> Optional[int]:
    """1 = its turn (or running); None = not in the queue."""
    rank = await r.zrank(QUEUE_KEY, job_id)
    return None if rank is None else rank + 1


async def current(r, job_id: str) -> Optional[dict]:
    """The job as a reader should see it: a lapsed lease is noticed here too."""
    job = await load(r, job_id)
    if job is not None and job['state'] in ACTIVE_STATES:
        job = await expire_if_dead(r, job_id, job)
    return job


async def jobs_of(r, user_id: str) -> list[dict]:
    ids = await r.zrevrange(_user_key(user_id), 0, 49)
    out = []
    for raw in ids:
        jid = raw.decode() if isinstance(raw, bytes) else raw
        job = await current(r, jid)
        if job is None:
            await r.zrem(_user_key(user_id), jid)
        else:
            out.append(job)
    return out


async def count_active(r, user_id: str) -> int:
    return sum(1 for j in await jobs_of(r, user_id) if j['state'] in ACTIVE_STATES)


# ── the plan a job runs ─────────────────────────────────────────────────────

@dataclass
class PlanItem:
    """One file of a job. ``config`` is a full ReportConfiguration (with the
    PDF password, when there is one: it stays in this process)."""
    config: Any
    label: str
    layout_name: str


@dataclass
class Plan:
    engagement_id: str
    items: list[PlanItem]
    zip: bool = False
    save: bool = False
    pin: bool = False
    tasks: set = field(default_factory=set)


def _item_view(item: PlanItem) -> dict:
    return {'label': item.label, 'layout_id': item.config.layout_id, 'layout_name': item.layout_name,
            'report_format': item.config.report_format.value, 'state': 'pending', 'error': None}


async def create(r, user, engagement, plan: Plan) -> dict:
    """Write the job, queue it and start it on this worker. Raises
    ``JobsUnavailable`` when Redis fails half-way."""
    job_id = str(uuid.uuid4())
    job = {
        'id': job_id, 'user_id': user.id, 'engagement_id': engagement.id,
        'engagement_name': engagement.name, 'state': QUEUED, 'created_at': _now_iso(),
        'started_at': None, 'finished_at': None, 'expires_at': None, 'progress': None, 'error': None,
        'cancel_requested': False, 'zip': plan.zip, 'save_to_engagement': plan.save,
        'items': [_item_view(i) for i in plan.items], 'files': [],
    }
    try:
        await r.set(_lease_key(job_id), b'1', ex=LEASE_S)
        await _save(r, job)
        await r.sadd(ACTIVE_KEY, job_id)
        await r.zadd(QUEUE_KEY, {job_id: time.time()})
        await r.zadd(_user_key(user.id), {job_id: time.time()})
        await r.expire(_user_key(user.id), ACTIVE_TTL_S + RESULT_TTL_S)
    except Exception as exc:
        raise JobsUnavailable(str(exc)) from exc
    from utils.tasks import spawn
    spawn(run(job_id, user.id, plan), name=f'report-job-{job_id[:8]}', group=_running)
    return job


async def request_cancel(r, job: dict) -> dict:
    """Cancel a queued job now; ask a running one to stop before its next file."""
    job_id = job['id']
    await r.set(_cancel_key(job_id), b'1', ex=ACTIVE_TTL_S)
    if job['state'] == QUEUED:
        job = await update(r, job_id, state=CANCELLED, progress=None) or job
        await r.zrem(QUEUE_KEY, job_id)
        await r.srem(ACTIVE_KEY, job_id)
    elif job['state'] == RUNNING:
        job = await update(r, job_id, cancel_requested=True) or job
    return job


async def forget(r, job: dict) -> None:
    """Delete a finished job's files and record."""
    await delete_results(r, job)
    await r.delete(_key(job['id']), _cancel_key(job['id']), _lease_key(job['id']))
    await r.zrem(_user_key(job['user_id']), job['id'])


# ── the runner ──────────────────────────────────────────────────────────────

# Jobs running on this worker (shutdown marks them failed).
_running: set = set()


def session_factory():
    """The runner's own database session (tests patch this)."""
    from database import AsyncSessionLocal
    return AsyncSessionLocal()


class _Cancelled(Exception):
    pass


async def _heartbeat(r, job_id: str) -> None:
    while True:
        try:
            await r.set(_lease_key(job_id), b'1', ex=LEASE_S)
            await r.expire(_key(job_id), ACTIVE_TTL_S)
        except Exception:
            logger.warning('report job %s: heartbeat failed', job_id, exc_info=True)
        await asyncio.sleep(HEARTBEAT_S)


async def _cancel_wanted(r, job_id: str) -> bool:
    return bool(await r.exists(_cancel_key(job_id)))


async def _wait_for_turn(r, job_id: str) -> None:
    while True:
        if await _cancel_wanted(r, job_id):
            raise _Cancelled()
        job = await load(r, job_id)
        if job is None or job['state'] not in ACTIVE_STATES:
            raise _Cancelled()
        if await queue_head(r) == job_id:
            return
        await asyncio.sleep(POLL_S)


async def _in_slot(r, job_id: str, fn, progress: str):
    """``await fn()`` holding the cluster-wide render slot, waiting for it as
    long as it takes (a cancel stops the wait). ``progress`` is the job's
    line while it builds; "Waiting for another report" while it waits."""
    from utils.reports.render_slot import SlotBusy, render_slot
    waited = False
    while True:
        if await _cancel_wanted(r, job_id):
            raise _Cancelled()
        try:
            async with render_slot(wait_s=POLL_S):
                if waited:
                    await update(r, job_id, progress=progress)
                return await fn()
        except SlotBusy:
            if not waited:
                waited = True
                await update(r, job_id, progress='Waiting for another report to finish')


def _filename_from(resp) -> str:
    from urllib.parse import unquote
    cd = resp.headers.get('content-disposition', '')
    if "filename*=UTF-8''" in cd:
        return unquote(cd.split("filename*=UTF-8''", 1)[1].split(';')[0].strip())
    if 'filename="' in cd:
        return cd.split('filename="', 1)[1].split('"', 1)[0]
    return 'report'


def _unique_name(name: str, layout_name: str, taken: set) -> str:
    """The filename rule's name; another file of the job already has it (two
    PDFs of one engagement and reference): the layout's name goes before the
    extension, then a number."""
    if name not in taken:
        return name
    from utils.engagement_reports import _name_part
    stem, dot, ext = name.rpartition('.')
    if not dot:
        stem, ext = name, ''
    kind = _name_part(layout_name, 40) or 'Report'
    base = f'{stem}_{kind}'
    candidate = f'{base}.{ext}' if ext else base
    n = 2
    while candidate in taken:
        candidate = f'{base}_{n}.{ext}' if ext else f'{base}_{n}'
        n += 1
    return candidate


def _settings_json(config) -> str:
    """The request as saved with a report (``generated_report_fields``): the
    password replaced by ``password_protected``."""
    stored = config.model_dump(mode='json', exclude={'pdf_password', 'pdf_engine'})
    if config.pdf_password is not None:
        stored['password_protected'] = True
    return json.dumps(stored)


def _http_detail(exc) -> str:
    d = getattr(exc, 'detail', None)
    if isinstance(d, str):
        return d
    return GENERIC_ERROR


async def run(job_id: str, user_id: str, plan: Plan) -> None:
    r = await redis()
    if r is None:
        logger.error('report job %s: Redis gone before it started', job_id)
        return
    hb = asyncio.create_task(_heartbeat(r, job_id))
    workdir = tempfile.mkdtemp(prefix='rw-report-job-')
    try:
        await _wait_for_turn(r, job_id)
        job = await update(r, job_id, state=RUNNING, started_at=_now_iso(), progress='Starting')
        if job is None or job['state'] != RUNNING:
            raise _Cancelled()
        files = await _build(r, job_id, user_id, plan, workdir)
        if await _cancel_wanted(r, job_id):
            await _delete_files(r, [f['storage_key'] for f in files])
            raise _Cancelled()
        built = [f for f in files if f['kind'] == 'report']
        job = await load(r, job_id) or {}
        errors = [i['error'] for i in job.get('items', []) if i.get('error')]
        await _expire_files(r, files, time.time() + RESULT_TTL_S)
        if built:
            await update(r, job_id, state=DONE, progress=None, files=files)
        else:
            await _delete_files(r, [f['storage_key'] for f in files])
            await update(r, job_id, state=FAILED, progress=None, files=[],
                         error=errors[0] if errors else GENERIC_ERROR)
    except _Cancelled:
        await _discard(r, job_id, CANCELLED, None)
    except asyncio.CancelledError:
        # The worker is shutting down: say so now rather than after the lease.
        try:
            await asyncio.shield(_discard(r, job_id, FAILED, RESTART_ERROR))
        finally:
            raise
    except Exception:
        logger.exception('report job %s failed', job_id)
        await _discard(r, job_id, FAILED, GENERIC_ERROR)
    finally:
        hb.cancel()
        shutil.rmtree(workdir, ignore_errors=True)
        try:
            await r.zrem(QUEUE_KEY, job_id)
            await r.srem(ACTIVE_KEY, job_id)
            await r.delete(_lease_key(job_id), _cancel_key(job_id))
        except Exception:  # silent: the lease lapses and the sweep tidies the rest
            pass


async def _discard(r, job_id: str, state: str, error: Optional[str]) -> None:
    """End the job as cancelled / failed and delete what it had uploaded."""
    job = await load(r, job_id)
    if job:
        await delete_results(r, job)
    await update(r, job_id, state=state, progress=None, files=[], error=error)


async def _expire_files(r, files: list, when: float) -> None:
    for f in files:
        await _register_file(r, f['storage_key'], when)


async def _set_item(r, job_id: str, index: int, **changes) -> None:
    job = await load(r, job_id)
    if job is None:
        return
    items = job.get('items') or []
    if 0 <= index < len(items):
        items[index].update(changes)
        await update(r, job_id, items=items)


async def _build(r, job_id: str, user_id: str, plan: Plan, workdir: str) -> list[dict]:
    """Build every item; upload each file; save it to the engagement when
    asked; then the zip. Returns the files (each also in the job record as
    it is made). A failed item is recorded on the item; the others go on."""
    from fastapi import HTTPException
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from models.engagement import Engagement
    from models.user import User
    from routers.reports import _do_generate_report, generated_report_fields, store_generated_report
    from utils.reports.report_signing import sha256_hex
    from utils.storage import storage_service
    from utils.uploads import MAX_EVIDENCE_BYTES
    from utils.storage_tx import settle

    files: list[dict] = []
    taken: set = set()
    n_items = len(plan.items)
    pin_left = plan.pin
    async with session_factory() as db:
        try:
            async def _user():
                # Again after a rollback, which expires every loaded object.
                u = (await db.execute(select(User).where(User.id == user_id)
                                      .options(selectinload(User.groups)))).scalar_one_or_none()
                if u is None or not u.is_active:
                    raise HTTPException(status_code=403, detail='Your account can no longer generate reports.')
                return u
            user = await _user()
            for i, item in enumerate(plan.items):
                if await _cancel_wanted(r, job_id):
                    raise _Cancelled()
                what = f'{item.label} ({_FORMAT_LABEL.get(item.config.report_format.value, item.config.report_format.value)})'
                progress = f'Building {i + 1} of {n_items}: {what}' if n_items > 1 else f'Building {what}'
                await update(r, job_id, progress=progress)
                await _set_item(r, job_id, i, state='running')

                async def _gen(cfg=item.config):
                    return await _do_generate_report(cfg, db, user)
                try:
                    resp = await _in_slot(r, job_id, _gen, progress)
                    # What saving it records, worked out now: findings, layout
                    # or theme may change before someone saves the file.
                    record = await generated_report_fields(
                        db, await db.get(Engagement, plan.engagement_id), _settings_json(item.config),
                        _filename_from(resp))
                except _Cancelled:
                    raise
                except HTTPException as exc:
                    await db.rollback()
                    user = await _user()
                    await _set_item(r, job_id, i, state='failed', error=_http_detail(exc))
                    continue
                except Exception:
                    logger.exception('report job %s: item %d failed', job_id, i)
                    await db.rollback()
                    user = await _user()
                    await _set_item(r, job_id, i, state='failed', error=GENERIC_ERROR)
                    continue

                body = bytes(resp.body)
                name = _unique_name(_filename_from(resp), item.layout_name, taken)
                taken.add(name)
                n = len(files)
                key = storage_key(job_id, n)
                await _register_file(r, key, time.time() + RESULT_TTL_S + ORPHAN_GRACE_S)
                await storage_service.upload_file(body, key, resp.media_type)
                path = os.path.join(workdir, f'{n}')
                with open(path, 'wb') as fh:
                    fh.write(body)
                marking = resp.headers.get('x-marking-warnings')
                entry = {
                    'n': n, 'kind': 'report', 'filename': name, 'size': len(body),
                    'media_type': resp.media_type or 'application/octet-stream',
                    'sha256': sha256_hex(body), 'storage_key': key, 'record': record,
                    'label': item.label, 'report_format': item.config.report_format.value, 'item': i,
                    'warning': resp.headers.get('x-report-warning'),
                    'marking_warnings': int(marking) if marking and marking.isdigit() else 0,
                    'saved_report_id': None, 'saved_evidence_id': None, 'save_error': None,
                    '_path': path,
                }
                if plan.save:
                    await update(r, job_id, progress=f'Saving {name} to the engagement')
                    entry.update(await _save_one(db, plan.engagement_id, body, name, record, pin_left, user,
                                                 store_generated_report, MAX_EVIDENCE_BYTES))
                    if entry['saved_report_id']:
                        pin_left = False
                    else:
                        user = await _user()
                files.append(entry)
                await _set_item(r, job_id, i, state='done')
                await update(r, job_id, files=[_public(f) for f in files])
            built = [f for f in files if f['kind'] == 'report']
            if plan.zip and len(built) > 1:
                if await _cancel_wanted(r, job_id):
                    raise _Cancelled()
                await update(r, job_id, progress='Making the zip')
                engagement = await db.get(Engagement, plan.engagement_id)
                files.append(await _zip(r, db, job_id, built, engagement, plan, workdir))
        finally:
            try:
                await settle(db)
            except Exception:  # silent: settle logs its own failures
                pass
    return [_public(f) for f in files]


_FORMAT_LABEL = {'pdf': 'PDF', 'docx': 'Word', 'html': 'HTML', 'markdown': 'Markdown', 'xlsx': 'spreadsheet'}


def _public(f: dict) -> dict:
    return {k: v for k, v in f.items() if not k.startswith('_')}


async def _save_one(db, engagement_id, body, name, record, pin, user, store, max_bytes) -> dict:
    from fastapi import HTTPException
    from models.engagement import Engagement
    if len(body) > max_bytes:
        return {'save_error': f'Too large to save ({len(body)} bytes; the limit is {max_bytes}).'}
    try:
        engagement = await db.get(Engagement, engagement_id)
        saved = await store(db, engagement, body, name, fields=record, label=None, pin=pin, user=user)
        return {'saved_report_id': saved['report_id'], 'saved_evidence_id': saved['id']}
    except HTTPException as exc:
        await db.rollback()
        return {'save_error': _http_detail(exc)}
    except Exception:
        logger.exception('report job: saving %s to the engagement failed', name)
        await db.rollback()
        return {'save_error': 'Saving it to the engagement failed; the server log has the details.'}


async def _zip(r, db, job_id: str, built: list, engagement, plan: Plan, workdir: str) -> dict:
    """Every file of the job in one zip, named by the filename rule
    (``<Client>_<Ref>_<Version>_<Engagement>_Reports.zip``)."""
    from sqlalchemy import select
    from models.report_theme import ReportTheme
    from utils.engagement_reports import report_filename, report_identity
    from utils.storage import storage_service
    cfg = plan.items[0].config
    theme = await db.get(ReportTheme, cfg.theme_id) if cfg.theme_id else None
    if theme is None:
        theme = (await db.execute(select(ReportTheme).where(ReportTheme.is_default.is_(True)))).scalars().first()
    ref, ver = report_identity(cfg, theme)
    name = report_filename(engagement, ref, ver, 'zip', 'Reports')
    path = os.path.join(workdir, 'bundle.zip')

    def _write():
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in built:
                zf.write(f['_path'], arcname=f['filename'])
        with open(path, 'rb') as fh:
            return fh.read()
    body = await asyncio.to_thread(_write)
    n = len(built)
    key = storage_key(job_id, n)
    await _register_file(r, key, time.time() + RESULT_TTL_S + ORPHAN_GRACE_S)
    await storage_service.upload_file(body, key, 'application/zip')
    from utils.reports.report_signing import sha256_hex
    return {'n': n, 'kind': 'zip', 'filename': name, 'size': len(body), 'media_type': 'application/zip',
            'sha256': sha256_hex(body), 'storage_key': key, 'label': 'All files', 'report_format': None,
            'item': None, 'warning': None, 'marking_warnings': 0, 'saved_report_id': None,
            'saved_evidence_id': None, 'save_error': None}


# ── shutdown and the sweep ──────────────────────────────────────────────────

async def shutdown(timeout: float = 5.0) -> None:
    """Cancel this worker's jobs (each marks itself failed)."""
    tasks = list(_running)
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=timeout)


async def sweep_once(r) -> dict:
    """Delete files past their time; fail jobs whose lease lapsed."""
    deleted = 0
    due = await r.zrangebyscore(FILES_KEY, '-inf', time.time(), start=0, num=500)
    keys = [k.decode() if isinstance(k, bytes) else k for k in due]
    if keys:
        await _delete_files(r, keys)
        deleted = len(keys)
    failed = 0
    for raw in await r.smembers(ACTIVE_KEY):
        jid = raw.decode() if isinstance(raw, bytes) else raw
        before = await load(r, jid)
        after = await expire_if_dead(r, jid, before)
        if before and before['state'] in ACTIVE_STATES and after and after['state'] == FAILED:
            failed += 1
    await queue_head(r)
    return {'files_deleted': deleted, 'jobs_failed': failed}


async def sweep_loop() -> None:
    from utils.cluster import claim
    await asyncio.sleep(60)
    while True:
        try:
            if await claim('report-jobs-sweep', SWEEP_INTERVAL_S - 10):
                r = await redis()
                if r is not None:
                    out = await sweep_once(r)
                    if any(out.values()):
                        logger.info('report jobs sweep: %s', out)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning('report jobs sweep failed', exc_info=True)
        await asyncio.sleep(SWEEP_INTERVAL_S)

