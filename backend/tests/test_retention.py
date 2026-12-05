"""Retention pruning and stale-cache eviction."""

from __future__ import annotations
import asyncio
from datetime import datetime, timedelta
from sqlalchemy import select
from models.discussion import ActivityLog


async def test_retention_prunes_old_rows_only(db_session, make_user, monkeypatch):
    from models.activity_ping import ActivityPing
    from models.notification import Notification
    from utils.retention import prune_once
    monkeypatch.delenv("ACTIVITY_LOG_RETENTION_DAYS", raising=False)
    u = await make_user()
    old = datetime.utcnow() - timedelta(days=400)
    db_session.add_all([
        ActivityPing(user_id=u.id, resource_type="finding", resource_id="r", created_at=old),
        ActivityPing(user_id=u.id, resource_type="finding", resource_id="r"),
        Notification(user_id=u.id, event_type="x", title="read-old", is_read=True, created_at=old),
        Notification(user_id=u.id, event_type="x", title="unread-old", is_read=False, created_at=old),
        ActivityLog(user_id=u.id, action="a", resource_type="user", resource_id=u.id, created_at=old),
    ])
    await db_session.flush()
    await prune_once(db_session)
    pings = (await db_session.execute(select(ActivityPing).where(ActivityPing.user_id == u.id))).scalars().all()
    notes = (await db_session.execute(select(Notification.title).where(Notification.user_id == u.id))).scalars().all()
    logs = (await db_session.execute(select(ActivityLog).where(ActivityLog.user_id == u.id))).scalars().all()
    assert len(pings) == 1 and notes == ["unread-old"] and len(logs) == 1


def test_evict_stale():
    from utils.retention import evict_stale
    cache = {f"k{i}": 0.0 for i in range(20)} | {"fresh": 99.0}
    evict_stale(cache, now=100.0, max_age=30.0, max_size=10)
    assert cache == {"fresh": 99.0}


async def test_retention_loop_prunes_once_per_cluster(monkeypatch):
    """Two workers' loops: only the one holding the claim prunes."""
    import utils.cluster as cluster
    import utils.retention as retention
    held, pruned = set(), []

    async def fake_claim(name, ttl):
        if name in held:
            return False
        held.add(name)
        return True

    async def fake_prune(db):
        pruned.append(1)
        return {}

    class _Session:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(cluster, "claim", fake_claim)
    monkeypatch.setattr(retention, "prune_once", fake_prune)
    monkeypatch.setattr(retention, "_FIRST_RUN_DELAY_S", 0)
    monkeypatch.setattr(retention, "_INTERVAL_S", 3600)
    tasks = [asyncio.create_task(retention.retention_loop(_Session)) for _ in range(2)]
    await asyncio.sleep(0.05)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert pruned == [1]
