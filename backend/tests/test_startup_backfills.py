"""utils/startup_backfills: the encryption backfills run from one table; a
failing step is logged and skipped, the rest still run."""

from __future__ import annotations

from contextlib import asynccontextmanager

from utils.startup_backfills import ENCRYPTION_BACKFILLS, Backfill, run_encryption_backfills


def test_every_real_step_resolves():
    for step in ENCRYPTION_BACKFILLS:
        count, run = step.load()
        assert callable(count) and callable(run), step.tag
        if step.before:
            assert callable(step.before())


async def test_runner_skips_clean_runs_pending_and_survives_failures():
    calls = []

    @asynccontextmanager
    async def factory():
        yield object()

    async def none_pending(db): return 0
    async def two_pending(db): return 2
    async def run(db):
        calls.append("run")
        return {"re_encrypted": 2}
    async def boom(db): raise RuntimeError("minio down")

    steps = (
        Backfill("a", "x", "", lambda: (boom, run)),
        Backfill("b", "x", "", lambda: (none_pending, run)),
        Backfill("c", "x", "", lambda: (two_pending, run)),
    )
    assert await run_encryption_backfills(factory, steps) == {"a": "failed", "b": None, "c": {"re_encrypted": 2}}
    assert calls == ["run"]


async def test_real_steps_are_clean_on_a_fresh_db(db_session):
    @asynccontextmanager
    async def factory():
        yield db_session

    results = await run_encryption_backfills(factory)
    assert set(results) == {s.tag for s in ENCRYPTION_BACKFILLS}
    assert "failed" not in results.values()
