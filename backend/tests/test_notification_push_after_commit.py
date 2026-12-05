"""A notification's live push waits for the commit, carries the row's id,
and is dropped when the transaction rolls back."""

from __future__ import annotations
import asyncio
from utils import collaboration
from sqlalchemy import select
from tests.factories import _make_engagement


def _capture(monkeypatch):
    sent = []

    async def _fake(resource_type, resource_id, message, *a, **kw):
        sent.append((resource_type, resource_id, message))
    monkeypatch.setattr(collaboration.manager, "broadcast_to_resource", _fake)
    return sent


async def test_push_waits_for_commit_and_carries_the_id(db_session, make_user, monkeypatch):
    sent = _capture(monkeypatch)
    user = await make_user()
    notif = await collaboration.create_notification(db_session, user.id, "mention", "You were mentioned")
    await asyncio.sleep(0)
    assert sent == []

    await db_session.commit()
    await asyncio.sleep(0.05)
    assert len(sent) == 1
    rtype, rid, msg = sent[0]
    assert (rtype, rid) == ("user", user.id)
    assert msg["notification"]["id"] == notif.id and notif.id
    assert msg["notification"]["created_at"]


async def test_push_is_dropped_on_rollback(db_session, make_user, monkeypatch):
    sent = _capture(monkeypatch)
    user = await make_user()
    await db_session.flush()
    await collaboration.create_notification(db_session, user.id, "mention", "Never committed")
    await db_session.rollback()
    await asyncio.sleep(0.05)
    assert sent == []


async def test_site_muted_event_is_stored_read_and_not_pushed(db_session, make_user, monkeypatch):
    """Site-muted used to skip only the toast: the row still counted as
    unread and topped the bell list."""
    from models.notification import NotificationPreference
    sent = _capture(monkeypatch)
    user = await make_user()
    db_session.add(NotificationPreference(user_id=user.id, event_type="mention", site_muted=True, email_muted=True))
    await db_session.flush()
    muted = await collaboration.create_notification(db_session, user.id, "mention", "Muted")
    loud = await collaboration.create_notification(db_session, user.id, "finding_assigned", "Not muted")
    await db_session.commit()
    await asyncio.sleep(0.05)
    assert muted.is_read is True and loud.is_read is False
    assert [m["notification"]["id"] for _, _, m in sent] == [loud.id]


def _boom(*a, **k):
    raise RuntimeError("notification backend down")


async def test_create_finding_survives_notification_failure(client, db_session, make_user, authenticate_as, monkeypatch):
    from models.finding import Finding
    from utils import collaboration
    monkeypatch.setattr(collaboration, "notify_engagement_users", _boom)
    e = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post("/findings", json={"engagement_id": e.id, "title": "kept", "severity": "LOW",
                                             "description": "d"})
    assert r.status_code in (200, 201), r.text
    assert (await db_session.execute(select(Finding).where(Finding.id == r.json()["id"]))).scalar_one()


async def test_engagement_status_change_survives_notification_failure(client, db_session, make_user, authenticate_as, monkeypatch):
    from utils import collaboration
    monkeypatch.setattr(collaboration, "notify_engagement_users", _boom)
    e = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.put(f"/engagements/{e.id}", json={"status": "SCOPING"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SCOPING"
