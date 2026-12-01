"""Writes that used to answer an ack ({"status": "ok"} and kin) now answer
the resource they changed (the chunk-1 write contract), or 204 when there
is no one resource (a batch reorder)."""

from __future__ import annotations

import uuid

from models.client import Client
from models.engagement import Engagement

POS = {"asset-1": {"x": 1, "y": 2}}


async def _admin(make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    return admin


async def test_dashboard_layout_writes_answer_the_layout(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    layout = [{"widget_id": "sys-my-findings", "x": 0, "y": 0, "w": 2, "h": 1}]
    saved = (await client.put("/dashboard/layout", json={"layout": layout})).json()
    assert saved == {"layout": layout, "is_default": False}
    assert (await client.get("/dashboard/layout")).json() == saved
    reset = (await client.post("/dashboard/layout/reset")).json()
    assert reset["is_default"] is True and reset["layout"] and "status" not in reset


async def test_ai_settings_put_answers_the_settings(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    out = (await client.put("/ai/settings", json={"ai_default_model": "m-1"})).json()
    assert out["ai_default_model"] == "m-1" and "status" not in out
    assert out == (await client.get("/ai/settings")).json()


async def test_attack_graph_writes_answer_the_resource(client, db_session, make_user, authenticate_as):
    admin = await _admin(make_user, authenticate_as)
    eng = Engagement(id=str(uuid.uuid4()), name=f"W-{uuid.uuid4().hex[:6]}", client_name="ACME",
                     engagement_type="external_pentest", created_by=admin.id)
    db_session.add(eng)
    await db_session.flush()
    base = f"/engagements/{eng.id}/attack-graph"

    created = (await client.post(f"{base}/layouts", json={"positions": POS, "name": "A"})).json()
    assert created["name"] == "A" and created["pinned_by_username"] == admin.username
    renamed = (await client.put(f"{base}/layouts/{created['id']}", json={"name": "B"})).json()
    assert renamed["id"] == created["id"] and renamed["name"] == "B"
    active = (await client.post(f"{base}/layouts/{created['id']}/activate")).json()
    assert active["id"] == created["id"] and active["is_active"] is True
    pinned = (await client.put(f"{base}/layout", json={"positions": POS})).json()
    assert pinned["name"] == "Default" and pinned["is_active"] is True and pinned["pinned_by"] == admin.id

    node = (await client.post(f"{base}/attackers", json={"name": "APT"})).json()
    updated = (await client.put(f"{base}/attackers/{node['id']}", json={"name": "APT-2"})).json()
    assert updated == {**node, "name": "APT-2"}


async def test_client_reorder_is_204(client, db_session, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    c = Client(id=str(uuid.uuid4()), name=f"R-{uuid.uuid4().hex[:6]}")
    db_session.add(c)
    await db_session.flush()
    r = await client.post("/clients/reorder", json={"items": [{"id": c.id, "sort_order": 3}]})
    assert r.status_code == 204 and r.content == b""
