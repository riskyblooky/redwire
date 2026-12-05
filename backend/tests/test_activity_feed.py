"""Activity feed bucketing."""

from __future__ import annotations
from tests.factories import _make_engagement


async def test_feed_buckets_keep_comments_out_of_created(client, db_session, make_user, authenticate_as):
    import uuid
    from models.discussion import ActivityLog
    eng = await _make_engagement(db_session)
    for action, rtype in (("created_comment", "comment"), ("created_thread", "thread"), ("created_finding", "finding")):
        db_session.add(ActivityLog(engagement_id=eng.id, action=action, resource_type=rtype,
                                   resource_id=str(uuid.uuid4()), resource_name="x"))
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))

    async def feed(category):
        r = await client.get("/discussions/activity/feed", params={
            "engagement_id": eng.id, "action_category": category, "resource_types": "comment,thread,finding"})
        assert r.status_code == 200, r.text
        return sorted((i["action"], i["action_category"]) for i in r.json()["items"])

    assert await feed("created") == [("created_finding", "created")]
    assert await feed("commented") == [("created_comment", "commented"), ("created_thread", "commented")]
