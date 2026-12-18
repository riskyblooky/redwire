"""Presence on library items (finding / test case templates, runbooks, report
layout templates, report themes): the "someone else is editing" banner on
their editors. Only a user who can read the item — by the same rule as its
GET — may join its channel, and the open socket keeps re-checking that."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

import database
import routers.websocket as wsmod
from models.template_status import TemplateStatus


@pytest.fixture
def same_session(db_session, monkeypatch):
    class _Ctx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False
    monkeypatch.setattr(database, "AsyncSessionLocal", lambda: _Ctx())
    monkeypatch.setattr(wsmod, "_ACCESS_RECHECK_S", 0.02)


async def _library_rows(db_session, author, status=TemplateStatus.DRAFT):
    from models.finding_template import FindingTemplate
    from models.report_layout_template import ReportLayoutTemplate
    from models.report_theme import ReportTheme
    from models.runbook import Runbook
    from models.testcase_template import TestCaseTemplate
    rows = {
        "finding_template": FindingTemplate(title="ft", description="d", status=status, created_by=author.id),
        "testcase_template": TestCaseTemplate(title="tt", category="Recon", description="d", status=status,
                                              created_by=author.id),
        "runbook": Runbook(name="rb", status=status, created_by=author.id),
        "report_layout_template": ReportLayoutTemplate(name="lt", created_by=author.id),
        "report_theme": ReportTheme(name="th", created_by=author.id),
    }
    db_session.add_all(rows.values())
    await db_session.flush()
    return {k: v.id for k, v in rows.items()}


async def test_library_types_resolve_as_global(db_session, make_user):
    author = await make_user()
    ids = await _library_rows(db_session, author)
    for rtype, rid in ids.items():
        assert await wsmod._resolve_presence_resource(rtype, rid, db_session) == (True, None), rtype
        assert await wsmod._resolve_presence_resource(rtype, str(uuid.uuid4()), db_session) == (False, None), rtype


async def test_read_gate_matches_the_get(db_session, make_user):
    author = await make_user()
    other = await make_user()
    auditor = await make_user(role="read_only_admin")
    ids = await _library_rows(db_session, author)
    workflow = ("finding_template", "testcase_template", "runbook")

    for rtype, rid in ids.items():
        assert await wsmod._library_item_visible(author, rtype, rid, db_session), rtype
        # Drafts are the author's alone; layouts / themes have no draft state.
        assert await wsmod._library_item_visible(other, rtype, rid, db_session) is (rtype not in workflow), rtype

    from models.finding_template import FindingTemplate
    ft = await db_session.get(FindingTemplate, ids["finding_template"])
    ft.status = TemplateStatus.SUBMITTED
    await db_session.flush()
    assert not await wsmod._library_item_visible(other, "finding_template", ft.id, db_session)
    assert await wsmod._library_item_visible(auditor, "finding_template", ft.id, db_session)  # a reviewer

    ft.status = TemplateStatus.PUBLISHED
    await db_session.flush()
    assert await wsmod._library_item_visible(other, "finding_template", ft.id, db_session)
    assert not await wsmod._library_item_visible(other, "finding_template", str(uuid.uuid4()), db_session)


class _WS:
    def __init__(self):
        self.closed_with, self.sent = None, []

    async def accept(self):
        pass

    async def receive_json(self):
        from fastapi import WebSocketDisconnect
        raise WebSocketDisconnect(1000)

    async def send_json(self, payload):
        self.sent.append(payload)

    async def close(self, code=1000):
        self.closed_with = code


async def test_socket_refuses_a_user_who_cannot_read_the_item(same_session, db_session, make_user, monkeypatch):
    author = await make_user()
    other = await make_user()
    ids = await _library_rows(db_session, author)
    joined = []

    async def _connect(ws, rtype, rid, info):
        joined.append((info["id"], rtype))

    async def _nop(*_a, **_k):
        return None
    monkeypatch.setattr(wsmod.manager, "connect", _connect)
    for name in ("leave", "broadcast_to_resource", "refresh_presence"):
        monkeypatch.setattr(wsmod.manager, name, _nop)

    for who in (other, author):
        async def _auth(ws, db, _u=who):
            return _u, _u.role.value
        monkeypatch.setattr(wsmod, "_auth_via_first_frame", _auth)
        ws = _WS()
        await wsmod.websocket_endpoint(ws, "testcase_template", ids["testcase_template"])
        if who is other:
            assert ws.closed_with == 1008 and not joined
    assert joined == [(author.id, "testcase_template")]


async def test_recheck_closes_once_the_item_is_hidden(same_session, db_session, make_user):
    author = await make_user()
    other = await make_user()
    ids = await _library_rows(db_session, author, status=TemplateStatus.PUBLISHED)
    lib = ("runbook", ids["runbook"])
    assert await wsmod._presence_still_allowed(other.id, None, lib)

    ws = _WS()
    task = asyncio.create_task(wsmod._presence_recheck_loop(ws, other.id, None, lib))
    await asyncio.sleep(0.1)
    assert ws.closed_with is None and not task.done()

    from models.runbook import Runbook
    rb = await db_session.get(Runbook, ids["runbook"])
    rb.status = TemplateStatus.DRAFT   # sent back to the author's drafts
    await db_session.flush()
    await asyncio.wait_for(task, timeout=5)
    assert ws.sent == [{"type": "access_revoked"}] and ws.closed_with == 1008
