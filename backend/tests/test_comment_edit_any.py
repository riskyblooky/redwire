"""Comment edit follows the owner rule: the author needs discussion_edit,
anyone else discussion_edit_any (before, nobody but admins and team leads
could edit someone else's comment, and discussion_edit_any did nothing)."""

from __future__ import annotations

import uuid

from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role


async def test_comment_edit_owner_rule(client, db_session, make_user, authenticate_as):
    from models.discussion import Comment, Thread
    author, member, lead = await make_user(), await make_user(), await make_user()
    eng = await _make_engagement(db_session)
    base = ["engagement_view", "discussion_view", "discussion_edit"]
    await _assign(db_session, author, eng, await _make_engagement_role(db_session, base))
    await _assign(db_session, member, eng, await _make_engagement_role(db_session, base))
    await _assign(db_session, lead, eng, await _make_engagement_role(db_session, base + ["discussion_edit_any"]))
    thread = Thread(id=str(uuid.uuid4()), engagement_id=eng.id, resource_type="engagement", title="t",
                    created_by=author.id)
    db_session.add(thread)
    await db_session.flush()
    comment = Comment(id=str(uuid.uuid4()), thread_id=thread.id, content="hi", created_by=author.id)
    db_session.add(comment)
    await db_session.commit()

    url = f"/discussions/comments/{comment.id}"
    authenticate_as(member)
    assert (await client.put(url, json={"content": "nope"})).status_code == 403
    authenticate_as(author)
    assert (await client.put(url, json={"content": "mine"})).status_code == 200
    authenticate_as(lead)
    r = await client.put(url, json={"content": "edited by lead"})
    assert r.status_code == 200 and r.json()["content"] == "edited by lead"
