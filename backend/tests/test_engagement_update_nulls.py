"""Engagement update: an explicit null / blank for a required column is a
422 and changes nothing (a null name used to be saved as "" and then 500),
and client_id "" unlinks the client instead of failing the foreign key."""

from __future__ import annotations
import uuid
from sqlalchemy import select
from models.engagement import Engagement
from tests.factories import _make_engagement


async def test_required_nulls_rejected_and_blank_client_unlinks(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    name = eng.name
    for body in ({"name": None}, {"name": "  "}, {"client_name": None}):
        r = await client.put(f"/engagements/{eng.id}", json=body)
        assert r.status_code == 422, (body, r.status_code, r.text)
    row = (await db_session.execute(select(Engagement).where(Engagement.id == eng.id)
                                    .execution_options(populate_existing=True))).scalar_one()
    assert row.name == name

    r = await client.put(f"/engagements/{eng.id}", json={"client_id": ""})
    assert r.status_code == 200, r.text
    assert r.json()["client_id"] is None


async def test_engagement_update_with_null_tag_ids_keeps_tags(client, db_session, make_user, authenticate_as):
    from models.associations import EngagementTag
    from models.finding import Tag
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    tag = Tag(id=str(uuid.uuid4()), name=f"t-{uuid.uuid4().hex[:6]}", color="#ff0000", entity_type="engagement")
    db_session.add(tag)
    await db_session.flush()
    db_session.add(EngagementTag(engagement_id=eng.id, tag_id=tag.id))
    await db_session.flush()
    authenticate_as(admin)

    r = await client.put(f"/engagements/{eng.id}", json={"description": "x", "tag_ids": None})

    assert r.status_code == 200, r.text
    tags = (await db_session.execute(select(EngagementTag.tag_id).where(EngagementTag.engagement_id == eng.id)
                                     .execution_options(populate_existing=True))).scalars().all()
    assert tags == [tag.id]
