"""A failed audit-trail write leaves a trace: no `except Exception: pass`
around create_activity_log (or around the rollback that follows one).
Best-effort is fine; silent is not."""

from __future__ import annotations
import ast
from pathlib import Path


BACKEND = Path(__file__).resolve().parent.parent


def _silent(handler: ast.ExceptHandler) -> bool:
    body = handler.body
    if len(body) == 1 and isinstance(body[0], ast.Pass):
        return True
    # except Exception: try: await db.rollback() except Exception: pass
    return (len(body) == 1 and isinstance(body[0], ast.Try)
            and all(isinstance(s, ast.Expr) for s in body[0].body)
            and all(_silent(h) for h in body[0].handlers))


def test_activity_log_failures_are_logged():
    offenders = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND)
        if rel.parts[0] in ("tests", "alembic") or "__pycache__" in rel.parts:
            continue
        tree = ast.parse(path.read_text(errors="ignore"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            calls = {n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
                     for stmt in node.body for n in ast.walk(stmt) if isinstance(n, ast.Call)}
            if "create_activity_log" not in calls:
                continue
            for h in node.handlers:
                broad = h.type is None or (isinstance(h.type, ast.Name) and h.type.id == "Exception")
                if broad and _silent(h):
                    offenders.append(f"{rel}:{h.lineno}")
    assert not offenders, f"log the failure (logger.warning(..., exc_info=True)): {offenders}"


async def test_activity_log_failure_never_reaches_the_caller(db_session, monkeypatch):
    from utils import collaboration
    from tests.factories import _make_engagement
    eng = await _make_engagement(db_session)

    def _insert_fails(*a, **k):
        raise RuntimeError("activity log down")
    monkeypatch.setattr(collaboration, "ActivityLog", _insert_fails)
    await collaboration.create_activity_log(db_session, engagement_id=eng.id, user_id=None,
                                            action="applied_runbook", resource_type="testcase",
                                            resource_id="r1", resource_name="AD")
