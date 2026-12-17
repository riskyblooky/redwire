"""Renaming or deleting an infrastructure type in use (relapse review D12):
servers are checked against the configured types on every save, so a rename
carries through to them and a delete in use is refused, as for the other
name-referenced type categories."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from models.infra_item import InfraItem


async def test_rename_carries_through_and_delete_in_use_is_refused(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    old = f"Relay {uuid.uuid4().hex[:6]}"
    t = (await client.post("/configurable-types/infra", json={"name": old})).json()
    item = InfraItem(id=str(uuid.uuid4()), name="redir-1", infra_type=old)
    db_session.add(item)
    await db_session.flush()
    item_id = item.id

    new = f"Redirector {uuid.uuid4().hex[:4]}"
    r = await client.put(f"/configurable-types/infra/{t['id']}", json={"name": new})
    assert r.status_code == 200, r.text
    assert (await db_session.execute(select(InfraItem.infra_type).where(InfraItem.id == item_id))).scalar_one() == new
    # The server still saves with the form it had (now the new name).
    r = await client.put(f"/infra/items/{item_id}", json={"name": "redir-1b", "infra_type": new})
    assert r.status_code == 200, r.text

    r = await client.delete(f"/configurable-types/infra/{t['id']}")
    assert r.status_code == 400 and "infrastructure items" in r.json()["detail"]

    # Longer than the servers' type column holds: refused up front.
    r = await client.put(f"/configurable-types/infra/{t['id']}", json={"name": "x" * 21})
    assert r.status_code == 400


async def test_unconfigured_type_still_saves_unchanged(client, db_session, make_user, authenticate_as):
    """A server whose type is no longer configured (removed before the
    in-use check) saves as long as the type isn't changed."""
    authenticate_as(await make_user(role="admin"))
    await client.post("/configurable-types/infra", json={"name": f"Real {uuid.uuid4().hex[:6]}"})
    item = InfraItem(id=str(uuid.uuid4()), name="orphan", infra_type="Gone type")
    db_session.add(item)
    await db_session.flush()
    r = await client.put(f"/infra/items/{item.id}", json={"name": "orphan-2", "infra_type": "gone type"})
    assert r.status_code == 200, r.text
    assert r.json()["infra_type"] == "Gone type"
    r = await client.put(f"/infra/items/{item.id}", json={"infra_type": "Still not configured"})
    assert r.status_code == 400
