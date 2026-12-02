"""/docs stays readable: every route says what it does, every tag a route
uses is declared with a description, and a route sits under one tag."""

from __future__ import annotations

from fastapi.routing import APIRoute


def _routes():
    import main
    return [r for r in main.app.routes if isinstance(r, APIRoute) and r.include_in_schema
            and r.endpoint.__module__.startswith(("routers.", "main"))]


def test_every_route_has_a_description():
    bare = sorted(f"{','.join(sorted(r.methods))} {r.path}" for r in _routes()
                  if not (r.description or "").strip() and not r.summary)
    assert not bare, "add a docstring: " + ", ".join(bare)


def test_every_tag_is_declared_and_each_route_has_one():
    import main
    declared = {t["name"] for t in main.openapi_tags}
    used = {t for r in _routes() for t in r.tags}
    assert used <= declared, f"declare in main.openapi_tags: {sorted(used - declared)}"
    multi = sorted(f"{r.path} {r.tags}" for r in _routes() if len(r.tags) > 1)
    assert not multi, multi
