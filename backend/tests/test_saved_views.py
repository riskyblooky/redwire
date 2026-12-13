"""Saved views: CRUD on the caller's own views, owner isolation (another
user's view is a 404 on every route), and request validation."""

from __future__ import annotations

import uuid

import pytest


async def _create(client, **body):
    payload = {"resource": "findings", "name": f"v-{uuid.uuid4().hex[:6]}", "query": "severity=CRITICAL"}
    payload.update(body)
    return await client.post("/saved-views", json=payload)


async def test_crud(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    r = await _create(client, name="  Criticals  ", query="?severity=CRITICAL&severity=HIGH", pinned=True)
    assert r.status_code == 201, r.text
    view = r.json()
    assert view["name"] == "Criticals", "name is trimmed"
    assert view["query"] == "severity=CRITICAL&severity=HIGH", "leading ? dropped"
    assert view["pinned"] is True and view["resource"] == "findings" and view["sort_order"] == 0
    second = (await _create(client, name="Second")).json()
    assert second["sort_order"] == 1, "a new view goes last"
    other_list = (await _create(client, resource="assets", name="Criticals", query="is_pwned=true")).json()
    assert other_list["sort_order"] == 0, "the order is per list; the name may repeat across lists"

    assert (await client.get(f"/saved-views/{view['id']}")).json()["name"] == "Criticals"
    listed = (await client.get("/saved-views", params={"resource": "findings"})).json()
    assert [v["name"] for v in listed["items"]] == ["Criticals", "Second"] and listed["total"] == 2
    pinned = (await client.get("/saved-views", params={"pinned": "true"})).json()["items"]
    assert [v["id"] for v in pinned] == [view["id"]]

    r = await client.put(f"/saved-views/{view['id']}", json={"name": "Renamed", "pinned": False})
    assert r.status_code == 200 and r.json()["name"] == "Renamed" and r.json()["pinned"] is False
    assert r.json()["query"] == "severity=CRITICAL&severity=HIGH", "unsent fields keep their value"
    r = await client.put(f"/saved-views/{view['id']}", json={"query": "status=OPEN", "sort_order": 5})
    assert r.json()["query"] == "status=OPEN" and r.json()["sort_order"] == 5
    assert (await client.put(f"/saved-views/{view['id']}", json={"name": None})).status_code == 400

    assert (await client.delete(f"/saved-views/{view['id']}")).status_code == 204
    assert (await client.get(f"/saved-views/{view['id']}")).status_code == 404
    assert [v["name"] for v in (await client.get("/saved-views", params={"resource": "findings"})).json()["items"]] == ["Second"]


async def test_duplicate_name_is_409(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    a = (await _create(client, name="Mine")).json()
    assert (await _create(client, name="Mine")).status_code == 409
    b = (await _create(client, name="Other")).json()
    assert (await client.put(f"/saved-views/{b['id']}", json={"name": "Mine"})).status_code == 409
    assert (await client.get(f"/saved-views/{a['id']}")).status_code == 200


async def test_owner_isolation(client, make_user, authenticate_as):
    owner = await make_user()
    authenticate_as(owner)
    view = (await _create(client, name="Private")).json()

    # Every route answers another user's view with a 404, admins included:
    # the views are personal, not engagement data.
    for intruder in (await make_user(), await make_user(role="admin")):
        authenticate_as(intruder)
        assert (await client.get(f"/saved-views/{view['id']}")).status_code == 404
        assert (await client.put(f"/saved-views/{view['id']}", json={"name": "Taken"})).status_code == 404
        assert (await client.delete(f"/saved-views/{view['id']}")).status_code == 404
        assert (await client.get("/saved-views")).json() == {"items": [], "total": 0}
        # The same name is free for someone else.
        assert (await _create(client, name="Private")).status_code == 201

    authenticate_as(owner)
    assert (await client.get(f"/saved-views/{view['id']}")).json()["name"] == "Private"


@pytest.mark.parametrize("body", [
    {"resource": "engagements"},
    {"resource": ""},
    {"name": ""},
    {"name": "   "},
    {"name": "x" * 101},
    {"query": "a=" + "x" * 2000},
    {"query": "severity=HIGH#frag"},
    {"query": "severity=HIGH\nx=1"},
    {"query": "a b=c"},
])
async def test_validation(client, make_user, authenticate_as, body):
    authenticate_as(await make_user())
    r = await _create(client, **body)
    assert r.status_code == 422, (body, r.status_code, r.text)


async def test_update_validation(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    view = (await _create(client)).json()
    for body in ({"query": "x" * 2001}, {"name": ""}, {"sort_order": -1}, {"query": "a=1#x"}):
        assert (await client.put(f"/saved-views/{view['id']}", json=body)).status_code == 422, body


async def test_cap(client, db_session, make_user, authenticate_as, monkeypatch):
    import routers.saved_views as sv
    monkeypatch.setattr(sv, "MAX_SAVED_VIEWS", 2)
    authenticate_as(await make_user())
    assert (await _create(client)).status_code == 201
    assert (await _create(client)).status_code == 201
    assert (await _create(client)).status_code == 400


async def test_deleting_the_user_deletes_their_views(client, db_session, make_user, authenticate_as):
    from sqlalchemy import delete, func, select
    from models.saved_view import SavedView
    from models.user import User
    user = await make_user()
    authenticate_as(user)
    await _create(client)
    await db_session.execute(delete(User).where(User.id == user.id))
    await db_session.commit()
    left = (await db_session.execute(select(func.count()).select_from(SavedView).where(SavedView.user_id == user.id))).scalar_one()
    assert left == 0
