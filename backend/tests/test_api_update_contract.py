"""Update/action contract (1.9.8, API uniformity chunk 2):

- updates are PUT with partial semantics: a field that was sent applies,
  null clears an optional field and is a 400 on a required one;
- state changes are explicit action pairs (POST /{id}/enable + /disable,
  /resolve + /reopen, ...), never a toggle that flips on each call;
- no route takes a raw ``dict`` body (no 422s, no OpenAPI schema).
"""

from __future__ import annotations

import inspect
import uuid

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import BaseModel
from typing import Optional


def _routes():
    from main import app
    return [r for r in app.routes if isinstance(r, APIRoute)]


def test_no_patch_routes():
    bad = [r.path for r in _routes() if "PATCH" in r.methods]
    assert not bad, f"updates are PUT: {bad}"


def test_no_toggle_routes():
    bad = [r.path for r in _routes() if r.path.rstrip("/").endswith("/toggle")]
    assert not bad, f"use an explicit action pair, not a toggle: {bad}"


def test_actions_are_post():
    verbs = ("enable", "disable", "resolve", "reopen", "remediate", "activate", "read", "unread")
    bad = [f"{sorted(r.methods)} {r.path}" for r in _routes()
           if r.path.rsplit("/", 1)[-1] in verbs and r.methods - {"POST"}]
    assert not bad, bad


def test_no_raw_dict_bodies():
    bad = []
    for r in _routes():
        for name, p in inspect.signature(r.endpoint).parameters.items():
            if p.annotation in (dict, "dict") and name not in ("request",):
                bad.append(f"{r.path} {name}")
    assert not bad, f"give the body a schema: {bad}"


def test_sent_fields_rule():
    from utils.partial_update import sent_fields

    class M(BaseModel):
        name: Optional[str] = None
        note: Optional[str] = None

    assert sent_fields(M(note=None)) == {"note": None}
    assert sent_fields(M(name="x")) == {"name": "x"}
    with pytest.raises(HTTPException) as e:
        sent_fields(M(name=None), required=("name",))
    assert e.value.status_code == 400


async def test_automation_enable_disable_is_idempotent(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    created = await client.post("/automations", json={"name": "r", "trigger_type": "created_finding",
                                                      "conditions": [], "actions": [{"type": "notify_users", "user_ids": []}]})
    assert created.status_code in (200, 201), created.text
    rid = created.json()["id"]
    for path, want in (("disable", False), ("disable", False), ("enable", True), ("enable", True)):
        r = await client.post(f"/automations/{rid}/{path}")
        assert r.status_code == 200 and r.json()["is_enabled"] is want, (path, r.text)


async def test_thread_resolve_reopen_is_idempotent(client, db_session, make_user, authenticate_as):
    from models.discussion import Thread
    from tests.test_authz_boundaries import _make_engagement
    admin = await make_user(role="admin")
    authenticate_as(admin)
    eng = await _make_engagement(db_session)
    t = Thread(id=str(uuid.uuid4()), engagement_id=eng.id, resource_type="engagement", title="t", created_by=admin.id)
    db_session.add(t)
    await db_session.flush()
    for path, want in (("resolve", True), ("resolve", True), ("reopen", False), ("reopen", False)):
        r = await client.post(f"/discussions/threads/{t.id}/{path}")
        assert r.status_code == 200 and r.json()["is_resolved"] is want, (path, r.text)


async def test_note_null_clears_content_but_not_title(client, db_session, make_user, authenticate_as):
    from tests.test_authz_boundaries import _make_engagement
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    n = (await client.post(f"/engagements/{eng.id}/notes", json={"title": "t", "content": "body"})).json()
    r = await client.put(f"/notes/{n['id']}", json={"content": None})
    assert r.status_code == 200 and r.json()["content"] == "" and r.json()["title"] == "t", r.text
    assert (await client.put(f"/notes/{n['id']}", json={"title": None})).status_code == 400


def test_every_ai_tool_targets_a_live_route():
    """The in-app AI and MCP tools call the REST routes by method + path;
    a renamed route (PATCH -> PUT, /toggle -> /enable) must not strand one."""
    import re
    from utils.ai_tool_registry import TOOLS
    live = {(m, re.sub(r"\{\w+\}", "{}", r.path)) for r in _routes() for m in r.methods}
    stale = [f"{t.method} {t.path}" for t in TOOLS if t.path and (t.method, re.sub(r"\{\w+\}", "{}", t.path)) not in live]
    assert not stale, stale
