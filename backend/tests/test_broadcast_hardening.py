"""ConnectionManager.broadcast_to_resource hardening regressions.

Two properties this file pins:

  (a) ``broadcast_to_resource("dashboard", "global", ..., db=None)`` is a
      programming error and raises ``ValueError`` rather than silently
      delivering the event to every subscriber. The per-recipient
      engagement-membership filter only engages when ``db`` is supplied
      (it needs a session for the rbac check), so falling through with
      ``db=None`` is the exact disclosure shape the gate was added to
      prevent. GHSA-pqj4-49q4-rw4f follow-up.

  (b) When a recipient's ``send_text`` raises, the dead socket gets
      purged from *every* channel it's registered in, not just the
      channel the broadcast was iterating. Previously the cleanup was
      per-channel and a dead socket lingered in any other channel it
      had joined until that channel's next broadcast. GHSA-c96m-c63f-3f2c
      follow-up.
"""

from __future__ import annotations
import asyncio
import pytest
import uuid
from utils.collaboration import ConnectionManager
from sqlalchemy import select
from models.discussion import ActivityLog
from tests.factories import _make_engagement, _make_finding


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class _LiveSocket:
    """Stand-in for ``starlette.websockets.WebSocket``. ``send_text``
    succeeds; broadcasts to a manager holding one of these will deliver
    cleanly."""

    def __init__(self):
        self.sent: list[str] = []

    async def send_text(self, payload: str) -> None:
        self.sent.append(payload)


class _DeadSocket:
    """Send raises — modelling a client that disconnected without the
    handler running ``manager.disconnect`` for it."""

    async def send_text(self, payload: str) -> None:
        raise RuntimeError("socket closed")


def test_dashboard_global_with_engagement_id_but_no_db_raises():
    """Engagement-scoped event on dashboard:global without ``db`` is the
    exact disclosure shape the fail-closed guard exists to prevent — the
    filter would have run, but can't, so the loop must not silently
    fall through to all subscribers."""
    mgr = ConnectionManager()
    ws = _LiveSocket()
    mgr.active_connections["dashboard"] = {"global": [ws]}
    mgr.connection_info[ws] = {"id": "u1"}

    with pytest.raises(ValueError) as exc:
        _run(mgr.broadcast_to_resource(
            "dashboard", "global", {"type": "activity_log", "engagement_id": "eng-A"},
        ))
    assert "requires a db session" in str(exc.value)
    # Subscriber must not have received the message.
    assert ws.sent == []


def test_dashboard_global_without_engagement_id_does_not_need_db():
    """Messages without ``engagement_id`` are intentionally fanned out
    to every subscriber and don't need filtering. This is the shape
    that ``ConnectionManager.connect()`` itself produces (the join
    presence_update has no engagement payload) — the previous version
    of the guard fired on every dashboard:global subscribe and killed
    the channel."""
    mgr = ConnectionManager()
    ws = _LiveSocket()
    mgr.active_connections["dashboard"] = {"global": [ws]}
    mgr.connection_info[ws] = {"id": "u1"}

    # No exception, no db, no engagement_id → broadcast freely.
    _run(mgr.broadcast_to_resource(
        "dashboard", "global", {"type": "notification", "title": "platform-wide"},
    ))
    assert len(ws.sent) == 1


def test_dashboard_global_connect_succeeds_without_db():
    """Regression: ``connect()`` calls broadcast_to_resource for a
    presence_update without db. Before the guard tightening, that
    raised ValueError mid-connect and killed every dashboard:global
    subscription. Pin the fix."""
    mgr = ConnectionManager()
    ws = _LiveSocket()
    # connect() must not raise. dashboard:global carries no presence (see
    # collaboration._presence_free), so nothing is sent on join; the socket
    # is subscribed and receives the channel's later broadcasts.
    _run(mgr.connect(ws, "dashboard", "global", {"id": "u1"}))
    assert ws.sent == [] and ws in mgr.active_connections["dashboard"]["global"]
    _run(mgr.broadcast_to_resource("dashboard", "global", {"type": "notification"}))
    assert len(ws.sent) == 1


def test_dashboard_engagement_scope_does_not_need_db():
    """The fail-closed guard is specifically ``dashboard:global`` — other
    channels are subscribe-time scoped and broadcast cleanly without db."""
    mgr = ConnectionManager()
    ws = _LiveSocket()
    _run(mgr.connect(ws, "dashboard", "eng-A", {"id": "u1"}))
    # First broadcast was the `joined` presence_update from connect();
    # clear and broadcast our own event.
    ws.sent.clear()
    _run(mgr.broadcast_to_resource(
        "dashboard", "eng-A", {"type": "hello"},
    ))
    assert len(ws.sent) == 1


def test_dead_socket_is_purged_from_every_channel():
    mgr = ConnectionManager()
    dead = _DeadSocket()
    live = _LiveSocket()

    # Same socket subscribes to three channels. (`connect` itself
    # broadcasts a presence_update which triggers our send and finds
    # the dead socket — so the purge runs during connect already. To
    # make the test deterministic we register the dead socket via
    # direct manager-state manipulation, bypassing the connect-time
    # presence broadcast.)
    for resource_id in ("eng-A", "eng-B", "eng-C"):
        mgr.active_connections.setdefault("engagement", {}).setdefault(resource_id, []).append(dead)
        mgr.active_connections["engagement"][resource_id].append(live)
    mgr.connection_info[dead] = {"id": "dead-user"}
    mgr.connection_info[live] = {"id": "live-user"}

    # Broadcast to one channel — that's enough to discover ``dead`` is dead.
    _run(mgr.broadcast_to_resource(
        "engagement", "eng-A", {"type": "hello"},
    ))

    # ``dead`` must be gone from every channel it was in, not just eng-A.
    for resource_id in ("eng-A", "eng-B", "eng-C"):
        sockets = mgr.active_connections.get("engagement", {}).get(resource_id, [])
        assert dead not in sockets, (
            f"dead socket still in engagement:{resource_id} — purge was "
            f"per-channel instead of global (GHSA-c96m follow-up regressed)"
        )
    assert dead not in mgr.connection_info
    # ``live`` is untouched.
    assert mgr.connection_info[live] == {"id": "live-user"}


def test_purge_collapses_empty_channels():
    """After a purge, channels with no subscribers should be deleted so
    the manager state doesn't grow unbounded keys."""
    mgr = ConnectionManager()
    dead = _DeadSocket()
    mgr.active_connections.setdefault("note", {}).setdefault("n-1", []).append(dead)
    mgr.connection_info[dead] = {"id": "u"}

    _run(mgr.broadcast_to_resource("note", "n-1", {"type": "hello"}))

    assert "n-1" not in mgr.active_connections.get("note", {})
    # And since "note" had only n-1, the whole resource_type should be gone too.
    assert "note" not in mgr.active_connections


async def test_activity_log_without_engagement_not_broadcast(db_session, make_user, monkeypatch):
    from utils import collaboration
    calls = []

    async def fake_broadcast(*a, **kw):
        calls.append(a)
    monkeypatch.setattr(collaboration.manager, "broadcast_to_resource", fake_broadcast)
    u = await make_user()
    await collaboration.create_activity_log(db_session, engagement_id=None, user_id=u.id,
                                            action="regenerated_recovery_codes", resource_type="user",
                                            resource_id=u.id)
    assert calls == []
    rows = (await db_session.execute(select(ActivityLog).where(ActivityLog.user_id == u.id))).scalars().all()
    assert len(rows) == 1  # still audited


def u():
    return str(uuid.uuid4())


async def test_infra_link_and_vault_writes_nudge_open_pages(client, db_session, make_user, authenticate_as, monkeypatch):
    import routers.infra as infra
    from models.infra_item import InfraItem
    sent = []

    async def capture(resource, rid, payload, **kw):
        sent.append(payload.get("type"))
    from utils.collaboration import manager
    monkeypatch.setattr(manager, "broadcast_to_resource", capture)
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng)
    item = InfraItem(id=u(), name="redirector", infra_type="OTHER")
    db_session.add(item)
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))

    async def nudged(call):
        sent.clear()
        r = await call
        assert r.status_code < 300, r.text
        assert sent == ["infra_updated"], sent
        return r
    await nudged(client.post(f"/infra/items/{item.id}/links/finding/{finding.id}"))
    await nudged(client.delete(f"/infra/items/{item.id}/links/finding/{finding.id}"))
    vi = (await nudged(client.post(f"/infra/items/{item.id}/vault",
                                   json={"name": "ssh key", "item_type": "NOTE", "content": "x"}))).json()
    await nudged(client.put(f"/infra/items/{item.id}/vault/{vi['id']}", json={"name": "ssh key 2"}))
    await nudged(client.delete(f"/infra/items/{item.id}/vault/{vi['id']}"))
