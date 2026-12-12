"""The MCP-only read tools (infra, runbooks, evidence, clients, discussions,
calendar): read-only, kept out of the in-app chat, and each one's planned
request is a route that answers (and refuses) as the REST API does for that
user. ``tests/test_ai_tool_registry.py`` checks their arguments and
projected fields against the routes."""

from __future__ import annotations

import uuid
from dataclasses import asdict

import pytest

from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role, _make_finding
from utils.ai_tool_registry import BY_NAME, mcp_catalog, openai_tools, plan_request, shape_result

NEW_TOOLS = (
    "list_infra_items", "get_infra_item", "list_infra_domains", "list_runbooks", "get_runbook", "list_evidence", "get_evidence",
    "list_clients", "get_client", "list_discussion_threads", "get_discussion_thread", "list_thread_comments",
    "list_calendar_events",
)


def test_read_only_and_mcp_only():
    in_app = {t["function"]["name"] for t in openai_tools()}
    mcp = {t["name"] for t in mcp_catalog()}
    for name in NEW_TOOLS:
        spec = BY_NAME[name]
        assert spec.method == "GET" and not spec.is_write, name
        assert name in mcp and name not in in_app, name


@pytest.fixture
async def world(db_session, make_user):
    from datetime import datetime

    from models.calendar import CalendarEvent
    from models.client import Client
    from models.discussion import Comment, Thread
    from models.evidence import Evidence
    from models.infra_domain import InfraDomain
    from models.infra_item import InfraItem
    from models.runbook import Runbook
    from models.template_status import TemplateStatus

    client_row = Client(id=str(uuid.uuid4()), name=f"Client {uuid.uuid4().hex[:6]}")
    db_session.add(client_row)
    await db_session.flush()
    eng = await _make_engagement(db_session, client_id=client_row.id)
    finding = await _make_finding(db_session, eng)
    ids = {"client_id": client_row.id, "engagement_id": eng.id, "infra_item_id": str(uuid.uuid4()),
           "runbook_id": str(uuid.uuid4()), "evidence_id": str(uuid.uuid4()), "thread_id": str(uuid.uuid4())}
    db_session.add_all([
        InfraItem(id=ids["infra_item_id"], name="redir-1", hostname="r.example"),
        InfraDomain(name=f"mcp-{uuid.uuid4().hex[:6]}.example"),
        Runbook(id=ids["runbook_id"], name="AD sweep", status=TemplateStatus.PUBLISHED),
        Evidence(id=ids["evidence_id"], engagement_id=eng.id, filename="a.png", original_filename="a.png",
                 file_path="k/a", file_size=1),
        CalendarEvent(title="Kickoff", start_time=datetime(2026, 3, 2, 9), end_time=datetime(2026, 3, 2, 10)),
        Thread(id=ids["thread_id"], engagement_id=eng.id, resource_type="finding", resource_id=finding.id,
               title="Is this exploitable?"),
    ])
    await db_session.flush()
    db_session.add(Comment(id=str(uuid.uuid4()), thread_id=ids["thread_id"], content="Yes, via LDAP relay."))
    await db_session.commit()
    return ids


def _args(name, ids):
    return {
        "list_infra_items": {}, "get_infra_item": {"infra_item_id": ids["infra_item_id"]},
        "list_infra_domains": {},
        "list_runbooks": {}, "get_runbook": {"runbook_id": ids["runbook_id"]},
        "list_evidence": {"engagement_id": ids["engagement_id"]},
        "get_evidence": {"evidence_id": ids["evidence_id"]},
        "list_clients": {}, "get_client": {"client_id": ids["client_id"]},
        "list_discussion_threads": {"engagement_id": ids["engagement_id"], "resource_type": "finding"},
        "get_discussion_thread": {"thread_id": ids["thread_id"]},
        "list_thread_comments": {"thread_id": ids["thread_id"]},
        "list_calendar_events": {"start_date": "2026-01-01", "end_date": "2026-12-31"},
    }[name]


async def _plan_and_get(client, name, ids):
    spec = asdict(BY_NAME[name])
    method, path, params, body = plan_request(spec, _args(name, ids))
    assert method == "GET" and body is None
    return spec, await client.get(path, params=params)


@pytest.mark.parametrize("name", NEW_TOOLS)
async def test_admin_call_answers(name, client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    spec, r = await _plan_and_get(client, name, world)
    assert r.status_code == 200, r.text
    shaped = shape_result(spec, r.json())
    if spec["fields"]:
        rows = shaped["items"] if isinstance(shaped, dict) else shaped
        assert rows, f"{name}: the seeded row isn't listed"
        assert all(set(row) == set(spec["fields"]) for row in rows)


async def test_permissions_are_the_routes(client, db_session, make_user, authenticate_as, world):
    """A user without the permissions gets the routes' refusals, not data."""
    outsider = await make_user()
    authenticate_as(outsider)
    for name in ("list_infra_items", "get_infra_item", "list_infra_domains", "list_evidence", "get_evidence",
                 "get_discussion_thread", "list_thread_comments", "list_calendar_events"):
        _, r = await _plan_and_get(client, name, world)
        assert r.status_code in (403, 404), (name, r.status_code)

    # Granted the permission, the same calls answer.
    await _grant(db_session, outsider, "infra_view", "calendar_view")
    await _assign(db_session, outsider, await _engagement(db_session, world),
                  await _make_engagement_role(db_session, ["engagement_view", "evidence_view", "discussion_view"]))
    await db_session.commit()
    for name in ("list_infra_items", "get_infra_item", "list_infra_domains", "list_evidence", "get_evidence",
                 "get_discussion_thread", "list_thread_comments", "list_calendar_events"):
        _, r = await _plan_and_get(client, name, world)
        assert r.status_code == 200, (name, r.text)


async def _engagement(db_session, ids):
    from models.engagement import Engagement
    return await db_session.get(Engagement, ids["engagement_id"])
