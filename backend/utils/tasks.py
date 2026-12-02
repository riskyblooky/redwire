"""Fire-and-forget work, done one way.

``spawn(coro)`` starts a task the request doesn't wait for. The event loop
keeps only weak references to tasks, so one nobody holds can be
garbage-collected half-way; every spawned task is held here until it
finishes, and a failure is logged rather than lost as "Task exception was
never retrieved". ``group`` also adds it to a caller's own set, for code that
waits on its tasks (``drain`` in tests, shutdown).

Long blocking jobs (a wordlist import, the NTLM backfill) use
``spawn_thread``: a daemon thread, so shutdown doesn't wait for it the way
the default executor behind ``asyncio.to_thread`` would. FastAPI ``BackgroundTasks`` stay where the work belongs to
one response (the password e-mails in ``routers/auth.py``); the long-running
service loops in ``main.py``'s lifespan are started and cancelled there.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Coroutine, Optional

logger = logging.getLogger(__name__)

_tasks: "set[asyncio.Task]" = set()


def spawn(coro: Coroutine, *, name: Optional[str] = None, group: "Optional[set]" = None,
          loop: Optional[asyncio.AbstractEventLoop] = None) -> asyncio.Task:
    task = (loop or asyncio.get_running_loop()).create_task(coro, name=name)
    _tasks.add(task)
    if group is not None:
        group.add(task)

    def _done(t: asyncio.Task) -> None:
        _tasks.discard(t)
        if group is not None:
            group.discard(t)
        if not t.cancelled() and t.exception() is not None:
            logger.error("background task %s failed", t.get_name(), exc_info=t.exception())

    task.add_done_callback(_done)
    return task


async def drain(timeout: float = 5.0) -> None:
    """Wait (bounded) for every task spawned so far."""
    if _tasks:
        await asyncio.wait(set(_tasks), timeout=timeout)


def spawn_thread(fn, *args, name: str) -> threading.Thread:
    """Run a blocking ``fn(*args)`` on a daemon thread, logging a failure."""
    def _run():
        try:
            fn(*args)
        except Exception:
            logger.exception("background thread %s failed", name)
    thread = threading.Thread(target=_run, name=name, daemon=True)
    thread.start()
    return thread
