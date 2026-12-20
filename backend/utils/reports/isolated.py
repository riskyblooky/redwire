"""Run a heavy report render in a separate, bounded process.

Shared by the Word renderer (``word/render.py``) and the paged PDF engine
(``paged/``). The render runs in a child process started from a fork server
(modules are preloaded once, each render is a cheap fork), so that:

- a render that loops, or grows without end, is killed instead of hanging or
  exhausting a web worker: a wall-clock timeout, an optional resident-memory
  watchdog (the parent reads ``/proc/<pid>/status`` every half second), and
  ``RLIMIT_AS`` / ``RLIMIT_CPU`` / ``RLIMIT_FSIZE`` as backstops;
- the memory it used goes back to the system when it exits;
- it holds no credentials: the first thing the child does is clear its
  environment (the database URL, ``JWT_SECRET`` and ``VAULT_ENCRYPTION_KEY``
  live there), and it gets only plain data, never a database or object-store
  client;
- if the container does run out of memory, the kernel picks the render, not
  a web worker (``oom_score_adj`` 1000).

The target is a module-level function (pickled by reference) called with
plain arguments. Small results come back over the pipe; a large output
(a PDF) is better written to a file in ``workdir`` and its name returned.

Errors come back as ``error_cls(kind, message)`` (``RenderError`` by default):
``timeout``, ``memory`` (the child died or ran out of address space),
``too_large`` (the watchdog stopped it), ``internal`` (an unexpected exception
in the child; ``message`` is for the log, not the user) or whatever kind the
target's own ``RenderError`` carries.
"""
from __future__ import annotations

import logging
import multiprocessing
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# How often the parent looks at the child's resident memory.
WATCH_INTERVAL_S = 0.5


class RenderError(Exception):
    """A render failed. ``kind`` says why; ``message`` is for the author
    (except for ``internal``, which is for the log)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True)
class Limits:
    timeout_s: float
    max_as_mb: Optional[int] = None      # RLIMIT_AS in the child (backstop)
    max_rss_mb: Optional[int] = None     # the parent's watchdog
    cpu_s: Optional[float] = None        # RLIMIT_CPU (backstop)
    max_file_mb: Optional[int] = None    # RLIMIT_FSIZE (backstop)


@dataclass
class Stats:
    """Filled in by ``run``: wall time and the highest resident memory the
    parent saw (or the child reported) in MB."""
    elapsed_s: float = 0.0
    peak_rss_mb: int = 0
    exitcode: Optional[int] = None


# Modules the fork server imports once, so each render's fork has them.
# WeasyPrint is not here: importing it costs 0.2 s and keeping it in the
# fork server would hold its memory in every worker for nothing.
_PRELOAD = ['utils.reports.isolated', 'utils.reports.word.render', 'docxtpl', 'docx',
            'utils.reports.word.markdown_docx', 'utils.reports.richtext', 'jinja2',
            'utils.reports.paged.worker']

_ctx_lock = threading.Lock()
_mp_ctx = None


def _context():
    global _mp_ctx
    with _ctx_lock:
        if _mp_ctx is None:
            method = 'forkserver' if 'forkserver' in multiprocessing.get_all_start_methods() else 'spawn'
            ctx = multiprocessing.get_context(method)
            if method == 'forkserver':
                ctx.set_forkserver_preload(_PRELOAD)
            _mp_ctx = ctx
        return _mp_ctx


# ── the child ───────────────────────────────────────────────────────────────

def _limit_self(limits: Limits) -> None:
    try:
        import resource
    except ImportError:
        return

    def _set(which, value):
        try:
            resource.setrlimit(which, (value, value))
        except (ValueError, OSError):
            pass

    if limits.max_as_mb:
        _set(resource.RLIMIT_AS, int(limits.max_as_mb) * 1024 * 1024)
    if limits.cpu_s:
        _set(resource.RLIMIT_CPU, max(1, int(limits.cpu_s)))
    if limits.max_file_mb:
        _set(resource.RLIMIT_FSIZE, int(limits.max_file_mb) * 1024 * 1024)


def _harden_self(workdir: Optional[str]) -> None:
    # No credentials in the child: the parent's environment holds the
    # database URL and the app's keys.
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin')   # written, not read
    # If the container runs out of memory, take the render, not a worker.
    try:
        with open('/proc/self/oom_score_adj', 'w') as fh:
            fh.write('1000')
    except OSError:
        pass
    if workdir:
        os.chdir(workdir)


def _peak_rss_self_mb() -> int:
    try:
        import resource
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    except (ImportError, OSError, ValueError):
        return 0


def _child(conn, target, args, limits: Limits, workdir: Optional[str]):
    try:
        _harden_self(workdir)
        _limit_self(limits)
        try:
            result = target(*args)
            conn.send(('ok', result, _peak_rss_self_mb()))
        except RenderError as exc:
            conn.send(('error', exc.kind, exc.message, _peak_rss_self_mb()))
        except MemoryError:
            conn.send(('error', 'memory', 'The render ran out of memory.', _peak_rss_self_mb()))
        except Exception as exc:  # anything else is a bug, not the author's
            conn.send(('error', 'internal', f'{exc.__class__.__name__}: {str(exc)[:300]}', _peak_rss_self_mb()))
    finally:
        conn.close()


# ── the parent ──────────────────────────────────────────────────────────────

def _rss_mb(pid: int) -> int:
    """Resident memory of ``pid`` in MB (0 when it can't be read)."""
    try:
        with open(f'/proc/{pid}/status') as fh:
            for line in fh:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def run(target: Callable, args: tuple, limits: Limits, *, workdir: Optional[str] = None,
        error_cls: type = RenderError, stats: Optional[Stats] = None,
        timeout_message: Optional[str] = None, died_message: Optional[str] = None,
        too_large_message: Optional[str] = None) -> Any:
    """Call ``target(*args)`` in a bounded child process and return its
    result. Blocking: call it from a worker thread. Raises ``error_cls``."""
    stats = stats if stats is not None else Stats()
    ctx = _context()
    recv, send = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(send, target, args, limits, workdir), daemon=True)
    started = time.monotonic()
    proc.start()
    send.close()
    result: Any = None
    try:
        while True:
            remaining = limits.timeout_s - (time.monotonic() - started)
            if remaining <= 0:
                raise error_cls('timeout', timeout_message
                                or f'The render took longer than {int(limits.timeout_s)} s.')
            if recv.poll(min(WATCH_INTERVAL_S, remaining)):
                break
            if limits.max_rss_mb or stats is not None:
                rss = _rss_mb(proc.pid) if proc.pid else 0
                stats.peak_rss_mb = max(stats.peak_rss_mb, rss)
                if limits.max_rss_mb and rss > limits.max_rss_mb:
                    proc.kill()
                    logger.warning('Render process %s stopped at %d MB resident (limit %d MB)',
                                   proc.pid, rss, limits.max_rss_mb)
                    raise error_cls('too_large', too_large_message
                                    or 'The render needed more memory than it is allowed.')
            if not proc.is_alive() and not recv.poll(0):
                break
        try:
            result = recv.recv()
        except EOFError:
            proc.join(2)
            stats.exitcode = proc.exitcode
            raise error_cls('memory', died_message
                            or 'The render process stopped (out of memory?) before finishing.')
    finally:
        recv.close()
        proc.join(2)
        if proc.is_alive():
            proc.kill()
            proc.join(2)
        stats.elapsed_s = time.monotonic() - started
        if stats.exitcode is None:
            stats.exitcode = proc.exitcode
    stats.peak_rss_mb = max(stats.peak_rss_mb, int(result[-1] or 0))
    if result[0] == 'ok':
        return result[1]
    _, kind, message, _rss = result
    raise error_cls(kind, message)
