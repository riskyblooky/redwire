"""Each server-paged list's row cap in frontend/src/lib/list-row-caps.ts is at
most its endpoints' ``limit`` cap, so an infinite-scroll list never asks for
more rows than the server allows (a 422 that replaces the list with an error).

Reads the frontend source; skipped where frontend/ isn't mounted. The dev
backend container mounts frontend/src read-only at /frontend/src.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

ROOT = Path(__file__).resolve().parents[2]
CAPS = ROOT / "frontend" / "src" / "lib" / "list-row-caps.ts"

pytestmark = pytest.mark.skipif(not CAPS.exists(), reason="frontend/ not mounted")

_ENTRY = re.compile(r"^\s*(\w+):\s*\{\s*routes:\s*\[([^\]]*)\],\s*max:\s*(\d+)\s*\},", re.M)


def _entries():
    body = CAPS.read_text(encoding="utf-8").split("export const LIST_ROW_CAPS = {", 1)[1].split("} as const", 1)[0]
    out = [(k, re.findall(r"'([^']+)'", routes), int(mx)) for k, routes, mx in _ENTRY.findall(body)]
    # Every non-blank line in the table parsed: a reformatted entry fails here, not silently.
    lines = [ln for ln in body.splitlines() if ln.strip()]
    assert len(out) == len(lines), "list-row-caps.ts: keep one `key: { routes: [...], max: N },` per line"
    return out


def _limit_cap(route: APIRoute) -> int | None:
    for p in route.dependant.query_params + [q for d in route.dependant.dependencies for q in d.query_params]:
        if p.name != "limit":
            continue
        for meta in getattr(p.field_info, "metadata", []):
            if getattr(meta, "le", None) is not None:
                return int(meta.le)
    return None


def test_frontend_list_caps_fit_the_endpoints():
    from main import app

    routes = {}
    for r in app.routes:
        if isinstance(r, APIRoute):
            for m in r.methods:
                routes[f"{m} {r.path}"] = r

    entries = _entries()
    assert len(entries) >= 10
    problems = []
    for key, names, mx in entries:
        for name in names:
            route = routes.get(name)
            if route is None:
                problems.append(f"{key}: no route {name}")
                continue
            cap = _limit_cap(route)
            if cap is None:
                problems.append(f"{key}: {name} has no limit cap")
            elif mx > cap:
                problems.append(f"{key}: max {mx} > {name} cap {cap}")
    assert problems == []
