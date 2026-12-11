"""Errors keep one shape: HTTPException is raised with keywords, a refusal
names the permission (auth.rbac.permission_denied), and an unexpected
exception's text stays in the log instead of the response."""

from __future__ import annotations
import ast
import pathlib
import re
import uuid
from tests.factories import _make_engagement


ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCES = sorted([*ROOT.glob("routers/*.py"), *ROOT.glob("auth/*.py"), *ROOT.glob("utils/**/*.py"),
                  *ROOT.glob("plugins/**/*.py")])


def _http_exception_calls():
    for path in SOURCES:
        tree = ast.parse(path.read_text(), str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "HTTPException":
                yield path.relative_to(ROOT), node


def test_http_exceptions_use_keywords():
    positional = [f"{p}:{n.lineno}" for p, n in _http_exception_calls() if n.args]
    assert not positional, "use status_code=/detail=: " + ", ".join(positional)


def test_refusals_name_the_permission():
    vague = re.compile(r'"(Insufficient permissions\.?|Insufficient permissions for this \w+\.?|Permission denied|Access denied)"')
    hits = [f"{p.relative_to(ROOT)}:{i}" for p in SOURCES
            for i, line in enumerate(p.read_text().splitlines(), 1) if vague.search(line)]
    assert not hits, "raise permission_denied(Permission.X, '<action>') instead: " + ", ".join(hits)


def test_unexpected_exception_text_isnt_returned():
    """``except Exception as e: raise HTTPException(..., detail=str(e))`` puts
    library internals in the response. A handler for a specific exception
    whose message is written for users (ValueError from a parser, ...) is fine;
    the integration probes listed here show an admin why their endpoint
    can't be reached, which is their purpose."""
    probes = {("routers/ai.py", "fetch_models"), ("routers/ai.py", "list_mcp_tools"),
              ("routers/auth_settings.py", "test_smtp")}
    leaks = []
    for path in SOURCES:
        rel = str(path.relative_to(ROOT))
        tree = ast.parse(path.read_text(), rel)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for h in ast.walk(fn):
                if not (isinstance(h, ast.ExceptHandler) and h.name and isinstance(h.type, ast.Name)
                        and h.type.id == "Exception"):
                    continue
                for c in ast.walk(h):
                    if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "HTTPException":
                        detail = next((k.value for k in c.keywords if k.arg == "detail"), None)
                        if detail is not None and any(isinstance(x, ast.Name) and x.id == h.name
                                                      for x in ast.walk(detail)):
                            if (rel, fn.name) not in probes:
                                leaks.append(f"{rel}:{c.lineno} ({fn.name})")
    assert not leaks, leaks


async def _vault_item(db, **fields):
    from models.vault import VaultItem
    eng = await _make_engagement(db)
    item = VaultItem(id=str(uuid.uuid4()), engagement_id=eng.id, name="v", **fields)
    db.add(item)
    await db.flush()
    return item


async def test_vault_update_500_does_not_reflect_the_exception(client, db_session, make_user, authenticate_as, monkeypatch):
    from routers import vault

    def _boom(*a, **k):
        raise RuntimeError('duplicate key value violates "vault_items_pkey" (password)=(hunter2)')
    monkeypatch.setattr(vault, "build_change_summary", _boom)

    admin = await make_user(role="admin")
    item = await _vault_item(db_session, item_type="CREDENTIAL", username="u", password="p")
    authenticate_as(admin)

    r = await client.put(f"/vault/{item.id}", json={"name": "renamed"})

    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error updating vault item."}
    assert "hunter2" not in r.text and "RuntimeError" not in r.text
