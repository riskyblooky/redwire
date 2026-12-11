"""``q`` on GET /calendar/events (title, description) and GET
/discussions/comments (content) filters case-insensitively, like every other
list; LIKE metacharacters in the term are literal. Also: refusing to touch
someone else's OOO names the permission that would allow it."""

from __future__ import annotations

import uuid

from tests.factories import _assign, _make_engagement, _make_engagement_role


def _event(title, description=None, event_type="EVENT"):
    return {"title": title, "description": description, "event_type": event_type,
            "start_time": "2026-12-01T09:00:00", "end_time": "2026-12-01T10:00:00"}


async def test_calendar_events_q(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    ids = {}
    for key, body in {"title": _event("Quarterly KICKOFF"), "desc": _event("Standup", "kickoff prep"),
                      "other": _event("Retro", "nothing"), "pct": _event("100% done")}.items():
        r = await client.post("/calendar/events", json=body)
        assert r.status_code == 201, r.text
        ids[key] = r.json()["id"]

    async def hits(q):
        r = await client.get("/calendar/events", params={"q": q})
        assert r.status_code == 200, r.text
        return {e["id"] for e in r.json()["items"]} & set(ids.values()), r.json()["total"]

    got, total = await hits("kickoff")
    assert got == {ids["title"], ids["desc"]}
    assert total >= 2
    assert (await hits("%"))[0] == {ids["pct"]}, "% is literal"
    assert len((await hits(""))[0]) == 4, "an empty q is no filter"


async def test_discussion_comments_q(client, db_session, make_user, authenticate_as):
    from models.discussion import Comment, Thread
    user = await make_user()
    eng = await _make_engagement(db_session)
    await _assign(db_session, user, eng, await _make_engagement_role(db_session, ["engagement_view", "discussion_view"]))
    thread = Thread(id=str(uuid.uuid4()), engagement_id=eng.id, resource_type="engagement", title="t",
                    created_by=user.id)
    db_session.add(thread)
    await db_session.flush()
    ids = {}
    for text in ("Found the DC", "dc is down", "unrelated", "50_50"):
        c = Comment(id=str(uuid.uuid4()), thread_id=thread.id, content=text, created_by=user.id)
        db_session.add(c)
        ids[text] = c.id
    await db_session.commit()

    authenticate_as(user)
    r = await client.get("/discussions/comments", params={"thread_id": thread.id, "q": "dc"})
    assert r.status_code == 200, r.text
    assert {c["id"] for c in r.json()["items"]} == {ids["Found the DC"], ids["dc is down"]}
    assert r.json()["total"] == 2
    r = await client.get("/discussions/comments", params={"thread_id": thread.id, "q": "_"})
    assert {c["id"] for c in r.json()["items"]} == {ids["50_50"]}, "_ is literal"
    r = await client.get("/discussions/comments", params={"thread_id": thread.id})
    assert r.json()["total"] == 4


async def test_other_users_ooo_refusal_names_the_permission(client, make_user, authenticate_as):
    me, other = await make_user(role="operator"), await make_user(role="operator")
    authenticate_as(me)
    eid = (await client.post("/calendar/events", json=_event("Leave", event_type="OOO"))).json()["id"]
    authenticate_as(other)
    for r in (await client.put(f"/calendar/events/{eid}", json={"title": "x"}),
              await client.delete(f"/calendar/events/{eid}")):
        assert r.status_code == 403
        assert "calendar_manage_ooo" in r.json()["detail"]


async def test_engagements_unknown_status_is_422(client, make_user, authenticate_as):
    """An unknown status filter is a 422 on /engagements, as on every other
    list that filters by status (it was a hand-raised 400 here)."""
    authenticate_as(await make_user(role="admin"))
    assert (await client.get("/engagements", params={"status": "NOPE"})).status_code == 422
    assert (await client.get("/engagements", params={"status": "IN_PROGRESS"})).status_code == 200
    assert (await client.get("/engagements", params={"start_date_from": "garbage"})).status_code == 422
