"""The "New finding" notification links to the finding's page. It linked
to /engagements/{id}/findings/{id}, a route the frontend doesn't have."""

from __future__ import annotations

from sqlalchemy import select

from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role


async def test_new_finding_notification_opens_the_finding(client, db_session, make_user, authenticate_as):
    from models.notification import Notification
    eng = await _make_engagement(db_session)
    author, teammate = await make_user(), await make_user()
    role = await _make_engagement_role(db_session, ["engagement_view", "finding_view", "finding_create"])
    await _assign(db_session, author, eng, role)
    await _assign(db_session, teammate, eng, role)
    await db_session.commit()

    authenticate_as(author)
    r = await client.post("/findings", json={"engagement_id": eng.id, "title": "Open SMB share",
                                             "severity": "HIGH", "description": "d"})
    assert r.status_code in (200, 201), r.text
    finding_id = r.json()["id"]

    links = (await db_session.execute(select(Notification.link).where(
        Notification.user_id == teammate.id, Notification.event_type == "finding_created"))).scalars().all()
    assert links == [f"/findings/{finding_id}?engagementId={eng.id}"]
