"""The "New finding" notification links to the finding's page. It linked
to /engagements/{id}/findings/{id}, a route the frontend doesn't have."""

from __future__ import annotations
from sqlalchemy import select
from tests.factories import _assign, _make_engagement, _make_engagement_role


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


def test_comment_and_automation_links_agree():
    from types import SimpleNamespace
    from routers.discussions import _comment_deep_link
    from utils.automation_engine import _build_resource_link
    cases = {
        ("finding", "f1"): "/findings/f1?engagementId=e1",
        ("testcase", "t1"): "/testcases/t1?engagementId=e1",
        ("asset", "a1"): "/assets/a1?engagementId=e1",
        ("note", "n1"): "/engagements/e1?tab=notes&noteId=n1",
        ("vault_item", "v1"): "/engagements/e1?tab=vault",
        ("vault", "v1"): "/engagements/e1?tab=vault",  # pre-rename rows
        ("cleanup_artifact", "c1"): "/engagements/e1?tab=cleanup",
        ("report_section", "s1"): "/engagements/e1?tab=reporting&sectionId=s1",
        ("evidence", "x1"): "/engagements/e1/evidence/x1",
        ("report_layout", "l1"): "/engagements/e1?tab=reporting",
        ("engagement_report", "r1"): "/engagements/e1?tab=reporting",
    }
    for (rt, rid), want in cases.items():
        assert _build_resource_link({"resource_type": rt, "resource_id": rid, "engagement_id": "e1"}) == want, rt
        thread = SimpleNamespace(resource_type=rt, resource_id=rid, engagement_id="e1")
        assert _comment_deep_link(thread, "k") == want + ("&" if "?" in want else "?") + "commentId=k", rt
    assert _build_resource_link({"resource_type": "engagement", "resource_id": "e1"}) == "/engagements/e1"
    assert _build_resource_link({"resource_type": "evidence", "engagement_id": "e1"}) == "/engagements/e1?tab=evidence"
    assert _build_resource_link({}) is None
