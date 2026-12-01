"""Every route says what it answers.

- A JSON route has a ``response_model``; a file / stream / redirect route
  declares its ``response_class`` or its ``responses`` content; a 204 has
  no body.
- Under the suite ``schemas.base.ResponseModel`` rejects undeclared keys
  (REDWIRE_STRICT_RESPONSES, set in conftest), so a handler that drifts
  from its model fails the test that calls it instead of silently losing
  the key in production.
- The smoke test calls every GET it can fill in, as an admin on a seeded
  engagement, so routes no other test reaches are still checked against
  their model.
"""

from __future__ import annotations

import re
import uuid

from fastapi.routing import APIRoute
from starlette.responses import JSONResponse

from main import app
from models.engagement import Engagement


def _app_routes():
    # Plugin routers are the plugin's own business (the loader tags them
    # "plugin:<slug>").
    return [r for r in app.routes if isinstance(r, APIRoute)
            and not any(str(t).startswith("plugin:") for t in (r.tags or []))]


def _declared(r: APIRoute) -> bool:
    if r.status_code == 204 or r.response_model is not None:
        return True
    rc = getattr(r.response_class, "value", r.response_class)
    if isinstance(rc, type) and not issubclass(rc, JSONResponse):
        return True
    return bool((r.responses or {}).get(200, {}).get("content"))


def test_every_route_declares_its_response():
    bad = [f"{sorted(r.methods)[0]} {r.path}" for r in _app_routes() if not _declared(r)]
    assert not bad, bad


def test_response_models_are_strict_under_test():
    from schemas.base import ResponseModel
    assert ResponseModel.model_config["extra"] == "forbid"


# GETs the smoke test leaves out: they reach a service the suite doesn't run
# (the MCP server) or need a stored file.
_SKIP = re.compile(r"/mcp/|/download|/uploads/|/templates/(csv|xlsx)$|/export$|/navigator$|/saml/")
_QUERY = {
    "start": "2026-01-01T00:00:00", "end": "2026-12-31T00:00:00",
    "q": "a", "resource_type": "finding",
}


async def test_get_routes_answer_their_model(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    eng = Engagement(id=str(uuid.uuid4()), name=f"S-{uuid.uuid4().hex[:6]}", client_name="ACME",
                     engagement_type="external_pentest", created_by=admin.id)
    db_session.add(eng)
    await db_session.flush()
    authenticate_as(admin)

    failures, called = [], 0
    for r in _app_routes():
        if "GET" not in r.methods or _SKIP.search(r.path):
            continue
        path_params = {p.name for p in r.dependant.path_params}
        if path_params - {"engagement_id"}:
            continue
        params, ok = {}, True
        for p in r.dependant.query_params:
            if not p.field_info.is_required():
                continue
            if p.name == "engagement_id":
                params[p.name] = eng.id
            elif p.name in _QUERY:
                params[p.name] = _QUERY[p.name]
            else:
                ok = False
        if not ok:
            continue
        url = r.path.replace("{engagement_id}", eng.id)
        called += 1
        try:
            resp = await client.get(url, params=params)
        except Exception as e:  # a response-model mismatch raises in-process
            failures.append(f"{r.path}: {type(e).__name__}: {str(e)[:300]}")
            continue
        if resp.status_code >= 500:
            failures.append(f"{r.path}: {resp.status_code} {resp.text[:300]}")
    assert called > 50, called
    assert not failures, "\n".join(failures)


def test_schema_names_are_unique_and_conventional():
    """Two models with one name make OpenAPI fall back to module-qualified
    names (``schemas__vault__LinkedAssetResponse``); responses are named
    ``*Response``, not ``*Out``."""
    names = app.openapi()["components"]["schemas"]
    bad = [n for n in names if "__" in n and not n.startswith("Body_")]
    bad += [n for n in names if n.endswith("Out")]
    assert not bad, bad
