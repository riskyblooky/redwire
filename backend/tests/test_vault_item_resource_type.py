"""Vault items have one resource_type, "vault_item": on threads, activity
rows and the feed. "vault" (the pre-rename spelling) is still accepted from
clients as a deprecated alias, and responses only ever say "vault_item".

Everything here is written through the API or the models, so it holds
whether or not the 7c1e4a9b2d58 data migration has run on the database."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from tests.factories import _assign, _make_engagement, _make_engagement_role


@pytest.fixture
async def vault_world(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    role = await _make_engagement_role(db_session, [
        "engagement_view", "vault_view", "vault_create", "vault_edit",
        "discussion_view", "discussion_create",
    ])
    user = await make_user()
    await _assign(db_session, user, eng, role)
    await db_session.commit()
    authenticate_as(user)
    r = await client.post("/vault", json={"engagement_id": eng.id, "name": "svc account",
                                          "item_type": "Credential", "description": "found in share"})
    assert r.status_code == 201, r.text
    return eng, r.json()


@pytest.mark.parametrize("sent", ["vault_item", "vault"])
async def test_thread_on_vault_item_is_vault_item(sent, client, db_session, vault_world):
    from models.discussion import Thread
    eng, item = vault_world
    r = await client.post("/discussions/threads", json={
        "engagement_id": eng.id, "resource_type": sent, "resource_id": item["id"], "title": "rotate?"})
    assert r.status_code == 201, r.text
    assert r.json()["resource_type"] == "vault_item"
    stored = (await db_session.execute(select(Thread.resource_type).where(Thread.id == r.json()["id"]))).scalar_one()
    assert stored == "vault_item"

    for filt in ("vault_item", "vault"):
        listed = (await client.get("/discussions/threads", params={
            "engagement_id": eng.id, "resource_type": filt, "resource_id": item["id"]})).json()["items"]
        assert [t["id"] for t in listed] == [r.json()["id"]], filt


async def test_activity_and_feed_use_vault_item(client, db_session, vault_world):
    from models.discussion import ActivityLog
    eng, item = vault_world
    db_session.expunge_all()
    rows = (await db_session.execute(select(ActivityLog.resource_type).where(
        ActivityLog.resource_id == item["id"]))).scalars().all()
    assert rows and set(rows) == {"vault_item"}

    feed = (await client.get("/discussions/activity/feed", params={"engagement_id": eng.id})).json()["items"]
    mine = [i for i in feed if i["resource_id"] == item["id"]]
    assert mine and {i["resource_type"] for i in mine} == {"vault_item"}
    # The description (non-secret) is the feed content for a vault item.
    assert any(i.get("content") == "found in share" for i in mine)

    # A saved filter / old client asking for the deprecated name still matches.
    for types in ("vault_item", "vault", "finding,vault"):
        got = (await client.get("/discussions/activity/feed", params={
            "engagement_id": eng.id, "resource_types": types})).json()["items"]
        assert {i["resource_id"] for i in got} == {item["id"]}, types
        assert {i["resource_type"] for i in got} == {"vault_item"}, types
    log = (await client.get("/discussions/activity", params={
        "engagement_id": eng.id, "resource_type": "vault"})).json()["items"]
    assert log and {i["resource_type"] for i in log} == {"vault_item"}


def test_saved_filters_accept_the_deprecated_name():
    from schemas.automation import ConditionSchema
    from schemas.dashboard import QueryFilter
    assert ConditionSchema(field="resource_type", operator="equals", value="vault").value == "vault_item"
    assert ConditionSchema(field="resource_type", operator="in", value="finding, Vault").value == "finding,vault_item"
    assert ConditionSchema(field="title", operator="equals", value="vault").value == "vault"
    assert QueryFilter(column="resource_type", value="vault").value == "vault_item"
    assert QueryFilter(column="name", value="vault").value == "vault"
