"""Fire-and-forget work goes through utils.tasks: each task is held until it
finishes (the loop holds tasks weakly) and a failure is logged, not lost."""

from __future__ import annotations

import asyncio
import logging
import threading


async def test_spawn_holds_task_until_done():
    from utils import tasks
    gate = asyncio.Event()
    done, group = [], set()

    async def work():
        await gate.wait()
        done.append(1)

    t = tasks.spawn(work(), name="t", group=group)
    assert t in tasks._tasks and t in group
    gate.set()
    for _ in range(5):
        await asyncio.sleep(0)
    assert done == [1] and t not in tasks._tasks and not group


async def test_spawn_logs_a_failure(caplog):
    from utils import tasks

    async def boom():
        raise RuntimeError("nope")
    with caplog.at_level(logging.ERROR, logger="utils.tasks"):
        tasks.spawn(boom(), name="boom")
        await tasks.drain(1)
        await asyncio.sleep(0)
    assert any("boom" in r.getMessage() for r in caplog.records)


def test_spawn_thread_logs_a_failure(caplog):
    from utils import tasks
    ran = threading.Event()

    def boom():
        ran.set()
        raise RuntimeError("nope")
    with caplog.at_level(logging.ERROR, logger="utils.tasks"):
        tasks.spawn_thread(boom, name="boom-thread").join(2)
    assert ran.is_set() and any("boom-thread" in r.getMessage() for r in caplog.records)


def test_no_hand_rolled_spawns():
    """A create_task nobody keeps (a bare statement, not a task its owner
    stores and cancels) or a hand-made thread loses the error; use
    utils.tasks.spawn / spawn_thread."""
    import ast
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    bad = []
    trees = {}

    def bare_calls(path):  # calls that are a whole statement: result dropped
        if path not in trees:
            trees[path] = ast.parse(path.read_text())
        return {id(n.value) for n in ast.walk(trees[path]) if isinstance(n, ast.Expr)}

    for p in [*root.glob("routers/*.py"), *root.glob("utils/**/*.py"), *root.glob("auth/*.py"),
              *root.glob("plugins/**/*.py"), root / "main.py"]:
        if p.name == "tasks.py":
            continue
        bare_calls(p)
        for node in ast.walk(trees[p]):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            if name == "threading.Thread" or (name.endswith("create_task") and id(node) in bare_calls(p)):
                bad.append(f"{p.name}:{node.lineno}")
    assert not bad, bad
