"""One report preview at a time per worker (docs/report-engine-weasyprint.md
8.5), shared by the theme editor's preview (``POST /report-themes/preview``)
and the block preview (``POST /reports/preview-block``). A preview is small
(a few pages, a couple of seconds, under ~150 MB) and does not take the
cross-worker report render slot: a long report must not make an editor
wait, and an editor must not delay a report. A request that waits longer
than ``PREVIEW_WAIT_S`` gets 503 with Retry-After."""
import asyncio
import weakref

PREVIEW_WAIT_S = 20

# One lock per event loop: a worker runs one loop, so this is one lock per
# worker. A module-level asyncio.Lock binds to the first loop that waits on
# it and then fails on any other loop (tests run one loop each).
_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()


def preview_lock() -> asyncio.Lock:
    """The preview lock for the running event loop."""
    loop = asyncio.get_running_loop()
    lock = _LOCKS.get(loop)
    if lock is None:
        lock = _LOCKS[loop] = asyncio.Lock()
    return lock
