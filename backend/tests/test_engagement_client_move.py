"""Moving an engagement to another client needs manage_clients (or a role
that writes every engagement). Resending the current client is no change, and
a refused move is a 403 naming the permission, not a silently dropped field
(GHSA-rh65-78qj-3mg2 follow-up)."""

from __future__ import annotations
import uuid
from models.client import Client
from models.permission import Permission
from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role
from sqlalchemy import select


async def _setup(db_session, make_user, authenticate_as, *global_perms):
    a, b = (Client(id=str(uuid.uuid4()), name=f"client {uuid.uuid4().hex[:6]}") for _ in range(2))
    db_session.add_all([a, b])
    await db_session.flush()
    eng = await _make_engagement(db_session, client_id=a.id)
    user = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_EDIT.value, Permission.ENGAGEMENT_VIEW.value])
    await _assign(db_session, user, eng, role)
    if global_perms:
        await _grant(db_session, user, *global_perms)
    await db_session.commit()
    authenticate_as(user)
    return eng, a, b


async def test_editor_without_manage_clients_cannot_move(client, db_session, make_user, authenticate_as):
    eng, a, b = await _setup(db_session, make_user, authenticate_as)
    r = await client.put(f"/engagements/{eng.id}", json={"client_id": a.id, "description": "same client"})
    assert r.status_code == 200, r.text
    r = await client.put(f"/engagements/{eng.id}", json={"client_id": b.id})
    assert r.status_code == 403, r.text
    assert "manage_clients" in r.json()["detail"]
    r = await client.put(f"/engagements/{eng.id}", json={"client_id": ""})
    assert r.status_code == 403, r.text


async def test_manage_clients_holder_can_move(client, db_session, make_user, authenticate_as):
    eng, a, b = await _setup(db_session, make_user, authenticate_as, Permission.MANAGE_CLIENTS)
    r = await client.put(f"/engagements/{eng.id}", json={"client_id": b.id})
    assert r.status_code == 200, r.text
    assert r.json()["client_id"] == b.id


async def test_client_rename_reaches_its_engagements(client, db_session, make_user, authenticate_as):
    from models.client import Client
    from models.engagement import Engagement
    admin = await make_user(role="admin")
    c = Client(id=str(uuid.uuid4()), name=f"Old {uuid.uuid4().hex[:6]}")
    db_session.add(c)
    await db_session.flush()
    eng = await _make_engagement(db_session, client_id=c.id, client_name=c.name)
    authenticate_as(admin)
    new = f"New {uuid.uuid4().hex[:6]}"

    r = await client.put(f"/clients/{c.id}", json={"name": new})

    assert r.status_code == 200, r.text
    name = (await db_session.execute(select(Engagement.client_name).where(Engagement.id == eng.id)
                                     .execution_options(populate_existing=True))).scalar_one()
    assert name == new
