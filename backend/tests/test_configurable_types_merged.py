"""Engagement and client types are served by /configurable-types/{category}
like every other type list (the old /engagement-types and /client-types are
gone). Each category keeps its gate: client types need manage_clients, the
rest manage_configurable_types. A type still in use can't be deleted."""

from __future__ import annotations

import uuid

import pytest

from models.client import Client
from models.engagement import Engagement
from tests.test_security_center import _grant


@pytest.fixture
def as_user(db_session, make_user, authenticate_as):
    async def _as(role="operator", *perms):
        u = await make_user(role=role)
        if perms:
            await _grant(db_session, u, *perms)
            await db_session.commit()
        authenticate_as(u)
        return u
    return _as


def _name():
    return f"T-{uuid.uuid4().hex[:6]}"


async def test_old_type_routes_are_gone(client, as_user):
    await as_user("admin")
    for path in ("/engagement-types", "/client-types"):
        assert (await client.get(path)).status_code == 404


@pytest.mark.parametrize("category,perm,other", [
    ("client", "manage_clients", "manage_configurable_types"),
    ("engagement", "manage_configurable_types", "manage_clients"),
])
async def test_each_category_keeps_its_gate(client, as_user, category, perm, other):
    base = f"/configurable-types/{category}"
    await as_user("operator", other)
    assert (await client.post(base, json={"name": _name()})).status_code == 403

    await as_user("operator", perm)
    created = await client.post(base, json={"name": _name()})
    assert created.status_code == 201, created.text
    tid = created.json()["id"]
    assert any(t["id"] == tid for t in (await client.get(base)).json())
    assert (await client.put(f"{base}/{tid}", json={"description": "d"})).json()["description"] == "d"
    assert (await client.delete(f"{base}/{tid}")).status_code == 204


async def test_types_in_use_are_kept(client, db_session, as_user):
    admin = await as_user("admin")
    eng_type = (await client.post("/configurable-types/engagement", json={"name": _name()})).json()
    client_type = (await client.post("/configurable-types/client", json={"name": _name()})).json()
    db_session.add(Engagement(id=str(uuid.uuid4()), name=_name(), client_name="ACME",
                              engagement_type=eng_type["name"], created_by=admin.id))
    db_session.add(Client(id=str(uuid.uuid4()), name=_name(), client_type_id=client_type["id"]))
    await db_session.commit()

    r = await client.delete(f"/configurable-types/engagement/{eng_type['id']}")
    assert r.status_code == 400 and "engagements" in r.json()["detail"]
    r = await client.delete(f"/configurable-types/client/{client_type['id']}")
    assert r.status_code == 400 and "clients" in r.json()["detail"]
