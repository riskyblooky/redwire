"""A rule naming a deleted user doesn't roll back the event's other
notifications: unknown / inactive recipients are skipped."""

from __future__ import annotations
import uuid
from sqlalchemy import select
from models.notification import Notification
from utils.automation_engine import _execute_notify_users
from tests.factories import _assign, _make_engagement, _make_engagement_role


async def test_stale_recipient_skipped(db_session, make_user):
    alive = await make_user(role="operator")
    gone = str(uuid.uuid4())
    await _execute_notify_users(db_session, {"user_ids": [gone, alive.id], "message": "hi"},
                                {"action": "manual"}, "rule")
    await db_session.flush()           # used to fail the FK for `gone`
    rows = (await db_session.execute(select(Notification.user_id).where(
        Notification.user_id.in_([gone, alive.id])))).scalars().all()
    assert rows == [alive.id]


async def test_notify_role_skips_users_who_cannot_see(db_session, make_user, monkeypatch):
    from utils import automation_engine
    import utils.collaboration as collab
    sent = []

    async def fake_notify(db, user_id, **kw):
        sent.append(user_id)
    monkeypatch.setattr(collab, "create_notification", fake_notify)
    eng = await _make_engagement(db_session)
    member = await make_user(role="operator")
    outsider = await make_user(role="operator")
    await _assign(db_session, member, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await automation_engine._execute_notify_role(
        db_session, {"role": "operator"}, {"engagement_id": eng.id}, "r")
    assert member.id in sent and outsider.id not in sent
