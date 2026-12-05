"""Test-case and note re-parenting rejects cycles; cascade delete survives
one already in the data."""

from __future__ import annotations
import uuid
import pytest
from tests.factories import _make_engagement
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from fastapi import HTTPException


async def _tc(db, eng, parent=None):
    from models.testcase import TestCase
    tc = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="t", category="c", description="d",
                  parent_id=parent.id if parent else None)
    db.add(tc)
    await db.flush()
    return tc


async def test_testcase_cannot_move_under_descendant(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    a = await _tc(db_session, eng)
    b = await _tc(db_session, eng, a)
    c = await _tc(db_session, eng, b)
    authenticate_as(await make_user(role="admin"))
    r = await client.put(f"/testcases/{a.id}", json={"parent_id": c.id})
    assert r.status_code == 400 and "sub-cases" in r.json()["detail"]


async def test_cascade_delete_terminates_on_existing_cycle(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    a = await _tc(db_session, eng)
    b = await _tc(db_session, eng, a)
    a.parent_id = b.id  # cycle that predates the check
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    r = await client.delete(f"/testcases/{a.id}", params={"cascade": True}, timeout=10)
    assert r.status_code == 204


async def test_note_cannot_move_under_descendant(client, db_session, make_user, authenticate_as):
    from models.note import Note
    eng = await _make_engagement(db_session)
    a = Note(id=str(uuid.uuid4()), engagement_id=eng.id, title="a")
    db_session.add(a)
    await db_session.flush()
    b = Note(id=str(uuid.uuid4()), engagement_id=eng.id, title="b", parent_id=a.id)
    db_session.add(b)
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    r = await client.put(f"/notes/{a.id}", json={"parent_id": b.id})
    assert r.status_code == 400


def _mock_db_with_clients(existing: dict[str, str | None]) -> MagicMock:
    """Build an AsyncSession stub whose db.execute(select(Client.id,
    Client.parent_id)) returns the supplied id → parent_id map as rows."""
    db = MagicMock()
    result = MagicMock()
    # SQLAlchemy Row-like tuples: (id, parent_id)
    result.all.return_value = list(existing.items())
    db.execute = AsyncMock(return_value=result)
    return db


class TestReorderCycleGuard:
    @pytest.fixture
    def guard(self):
        from routers.clients import _assert_no_reorder_cycle
        return _assert_no_reorder_cycle

    def _item(self, id: str, parent_id: str | None):
        return SimpleNamespace(id=id, parent_id=parent_id, sort_order=0)

    async def test_clean_reorder_permitted(self, guard):
        db = _mock_db_with_clients({"a": None, "b": None, "c": "a"})
        await guard([self._item("c", "b")], db)  # must not raise

    async def test_two_node_cycle_rejected(self, guard):
        # Two-node cycle — the canonical PoC in the advisory.
        db = _mock_db_with_clients({"a": None, "b": None})
        with pytest.raises(HTTPException) as exc:
            await guard(
                [self._item("a", "b"), self._item("b", "a")], db
            )
        assert exc.value.status_code == 400
        assert "cycle" in exc.value.detail.lower()

    async def test_self_parent_rejected(self, guard):
        db = _mock_db_with_clients({"a": None})
        with pytest.raises(HTTPException) as exc:
            await guard([self._item("a", "a")], db)
        assert exc.value.status_code == 400
        assert "own parent" in exc.value.detail.lower()

    async def test_longer_cycle_rejected(self, guard):
        # A → B → C → A. The naive fix would only catch two-node cycles.
        db = _mock_db_with_clients({"a": None, "b": None, "c": None})
        with pytest.raises(HTTPException) as exc:
            await guard(
                [
                    self._item("a", "b"),
                    self._item("b", "c"),
                    self._item("c", "a"),
                ],
                db,
            )
        assert exc.value.status_code == 400

    async def test_unknown_id_rejected(self, guard):
        # An id not present in the DB is refused before the walk so we
        # get a clean 400 rather than a confusing walk-failure.
        db = _mock_db_with_clients({"a": None})
        with pytest.raises(HTTPException) as exc:
            await guard([self._item("ghost", None)], db)
        assert exc.value.status_code == 400
        assert "unknown client" in exc.value.detail.lower()

    async def test_unknown_parent_id_rejected(self, guard):
        db = _mock_db_with_clients({"a": None})
        with pytest.raises(HTTPException) as exc:
            await guard([self._item("a", "ghost-parent")], db)
        assert exc.value.status_code == 400
        assert "unknown parent" in exc.value.detail.lower()

    async def test_batch_that_breaks_existing_cycle_permitted(self, guard):
        # Existing DB has a cycle (legacy bad data). If the incoming
        # batch BREAKS the cycle by moving one of the members to null,
        # the guard must NOT block the remediation.
        db = _mock_db_with_clients({"a": "b", "b": "a", "c": None})
        # This batch resolves the cycle by parking A at root.
        await guard([self._item("a", None)], db)


class TestReorderCycleDepthCap:
    """The depth cap defends against legacy bad data that already contains
    a cycle in the DB (post-fix data can never introduce one via this
    endpoint). Without the cap the walk would spin forever."""

    async def test_cap_engages_on_pre_existing_cycle(self):
        from routers.clients import _assert_no_reorder_cycle
        # Pre-existing cycle in the DB — the walk from any node in it
        # would loop forever without the cap.
        db = _mock_db_with_clients({"a": "b", "b": "a"})
        # A batch that touches neither of the cyclic nodes still walks
        # the ancestor chain of the mutated node. Add a node whose chain
        # leads into the pre-existing cycle: c → a → b → a → ...
        db_rows = {"a": "b", "b": "a", "c": "a"}
        db = _mock_db_with_clients(db_rows)
        # Touching c and leaving it pointing at a means walking c's chain
        # runs into the existing a↔b cycle. Cap must trip.
        item = SimpleNamespace(id="c", parent_id="a", sort_order=0)
        with pytest.raises(HTTPException) as exc:
            await _assert_no_reorder_cycle([item], db)
        assert exc.value.status_code == 400
        # Cycle detection fires before the depth cap on this shape
        # (a → b → a → cycle detected). Either error text is acceptable.
        assert (
            "cycle" in exc.value.detail.lower()
            or "cap" in exc.value.detail.lower()
        )

    def test_max_depth_is_set(self):
        from routers.clients import _MAX_CLIENT_TREE_DEPTH
        # Pin the value so a future edit doesn't accidentally drop it
        # to something absurd like 10 (would break legit deep trees) or
        # bump it to 1_000_000 (would negate the DoS defence).
        assert 100 <= _MAX_CLIENT_TREE_DEPTH <= 100_000
