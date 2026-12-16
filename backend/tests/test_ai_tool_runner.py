"""The in-app chat's tools are the REST routes they name, called in-process
as the user (utils.ai_tool_runner): a tool answers what the route answers
that user (projected to the registry's ``fields``), refuses what it refuses,
and model-supplied ids can't leave their path segment. The MCP server's
copies of the call helpers match the backend's."""

from __future__ import annotations

import ast
import pathlib
import uuid
from dataclasses import asdict

import pytest

from models.asset import Asset
from models.finding import Severity
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding
from utils.ai_tool_registry import BY_NAME, TOOLS, plan_request, shape_result

VIEW = ["engagement_view", "finding_view", "asset_view", "testcase_view", "note_view"]


async def _call(client, name, args, headers=None):
    return await client.post("/ai/mcp/call-tool", json={"tool_name": name, "arguments": args}, headers=headers)


@pytest.fixture
async def world(db_session, make_user):
    eng = await _make_engagement(db_session)
    other = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng, severity=Severity.HIGH, title="Weak domain policy",
                                  description="House style: terse.")
    await _make_finding(db_session, other, title="Elsewhere", description="Not yours.")
    db_session.add(Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="dc01", asset_type="Host",
                         identifier="10.0.0.1"))
    member = await make_user()
    await _assign(db_session, member, eng, await _make_engagement_role(db_session, VIEW))
    no_findings = await make_user()
    await _assign(db_session, no_findings, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await db_session.commit()
    return eng, other, finding, member, no_findings


def _args(name, eng, finding):
    return {"list_engagements": {}, "get_engagement": {"engagement_id": eng.id},
            "list_findings": {"engagement_id": eng.id},
            "get_finding": {"finding_id": finding.id, "engagement_id": eng.id},
            "get_finding_template_drift": {"finding_id": finding.id},
            "list_assets": {"engagement_id": eng.id}, "list_testcases": {"engagement_id": eng.id},
            "list_notes": {"engagement_id": eng.id}, "search": {"q": "domain"}}[name]


ROUTE_TOOLS = [t.name for t in TOOLS if t.in_app and t.method and t.name != "get_field_examples"]


@pytest.mark.parametrize("name", ROUTE_TOOLS)
async def test_tool_answers_what_the_route_answers(name, client, authenticate_as, world):
    eng, other, finding, member, _ = world
    authenticate_as(member)
    args = _args(name, eng, finding)
    spec = asdict(BY_NAME[name])
    method, path, params, _body = plan_request(spec, args)
    rest = await client.get(path, params=params)
    assert rest.status_code == 200, rest.text
    r = await _call(client, name, args)
    assert r.status_code == 200, r.text
    assert r.json()["result"] == shape_result(spec, rest.json())


def test_every_in_app_tool_has_a_route():
    for t in TOOLS:
        if t.in_app:
            assert t.method or t.compose, f"{t.name}: in-app tools call the REST API"


async def test_lists_are_projected(client, authenticate_as, world):
    eng, other, finding, member, _ = world
    authenticate_as(member)
    items = (await _call(client, "list_findings", {"engagement_id": eng.id})).json()["result"]["items"]
    assert [set(i) for i in items] == [set(BY_NAME["list_findings"].fields)]


async def test_refusal_is_the_routes(client, authenticate_as, world):
    eng, other, finding, member, no_findings = world
    authenticate_as(no_findings)
    rest = await client.get("/findings", params={"engagement_id": eng.id})
    tool = await _call(client, "list_findings", {"engagement_id": eng.id})
    assert rest.status_code == tool.status_code == 403
    assert tool.json()["detail"] == rest.json()["detail"]
    stats = (await _call(client, "get_engagement_stats", {"engagement_id": eng.id})).json()["result"]
    assert "findings" not in stats["counts"]


@pytest.mark.parametrize("bad", ["../../admin/users", "x/y", "not-a-uuid"])
async def test_ids_stay_in_their_segment(bad, client, authenticate_as, world):
    eng, other, finding, member, _ = world
    authenticate_as(member)
    r = await _call(client, "get_finding", {"finding_id": bad, "engagement_id": eng.id})
    assert r.status_code == 400 and "finding_id" in r.json()["detail"]


async def test_only_in_app_tools(client, authenticate_as, world):
    eng, other, finding, member, _ = world
    authenticate_as(member)
    r = await _call(client, "get_testcase", {"testcase_id": str(uuid.uuid4()), "engagement_id": eng.id})
    assert r.status_code == 400 and "Unknown tool" in r.json()["detail"]


async def test_runs_as_the_bearer(client, make_user, world, monkeypatch):
    """Production path: no test override, the caller's own token is what the
    in-process call authenticates with."""
    import auth.dependencies as deps
    from auth.jwt import create_access_token
    monkeypatch.setattr(deps, "is_token_blacklisted", lambda _t: False)
    eng, other, finding, member, _ = world
    bearer = lambda u: {"Authorization": f"Bearer {create_access_token({'sub': u.id})}"}  # noqa: E731
    r = await _call(client, "get_engagement", {"engagement_id": eng.id}, headers=bearer(member))
    assert r.status_code == 200 and r.json()["result"]["id"] == eng.id
    r = await _call(client, "get_engagement", {"engagement_id": other.id}, headers=bearer(member))
    assert r.status_code in (403, 404)


async def test_field_examples_come_from_viewable_records(client, authenticate_as, world):
    eng, other, finding, member, no_findings = world
    authenticate_as(member)
    r = await _call(client, "get_field_examples", {"resource_type": "finding", "field_name": "description"})
    assert r.status_code == 200, r.text
    texts = [e["description"] for e in r.json()["result"]["examples"]]
    assert "House style: terse." in texts and "Not yours." not in texts
    authenticate_as(no_findings)
    r = await client.get("/ai/field-examples", params={"resource_type": "finding", "field_name": "description"})
    assert r.status_code == 200 and r.json()["examples"] == []
    r = await client.get("/ai/field-examples", params={"resource_type": "finding", "field_name": "nope"})
    assert r.status_code == 400


# The MCP server can't import the backend; it keeps copies of these.
_SHARED = ("_VAULT_SECRET_FIELDS", "check_args", "plan_request", "shape_result")


def _defs(path):
    src = path.read_text()
    out = {}
    for n in ast.parse(src).body:
        name = getattr(n, "name", None) or next(
            (t.id for t in getattr(n, "targets", []) if isinstance(t, ast.Name)), None)
        if name in _SHARED:
            out[name] = ast.dump(n, include_attributes=False)
    return out


def test_mcp_server_copies_match():
    root = pathlib.Path(__file__).resolve().parents[2]
    server = root / "mcp-server" / "server.py"
    if not server.exists():
        pytest.skip("mcp-server/ isn't mounted here (CI checks the whole repo)")
    mine = _defs(root / "backend" / "utils" / "ai_tool_registry.py")
    theirs = _defs(server)
    assert set(mine) == set(_SHARED)
    assert mine == theirs, "mcp-server/server.py's call helpers differ from utils/ai_tool_registry.py"


async def test_list_tools_page_past_the_route_default(client, db_session, make_user, authenticate_as):
    """``/engagements`` answers 25 rows unless asked; the tool asks for its
    schema default (50), and the status filter reaches the route."""
    from models.engagement import EngagementStatus
    from tests.factories import _view_all_user
    for i in range(30):
        await _make_engagement(db_session, status=EngagementStatus.COMPLETED if i % 2 else EngagementStatus.IN_PROGRESS)
    viewer = await _view_all_user(db_session, make_user)
    await db_session.commit()
    authenticate_as(viewer)
    res = (await _call(client, "list_engagements", {})).json()["result"]
    assert res["total"] >= 30 and len(res["items"]) == min(res["total"], 50)
    done = (await _call(client, "list_engagements", {"status": "COMPLETED", "limit": 500})).json()["result"]
    assert done["total"] >= 15 and {e["status"] for e in done["items"]} == {"COMPLETED"}
    page2 = (await _call(client, "list_engagements", {"skip": 1, "limit": 1})).json()["result"]
    assert len(page2["items"]) == 1 and page2["items"][0]["id"] != res["items"][0]["id"]


async def test_lists_across_engagements_without_an_id(client, authenticate_as, world):
    eng, other, finding, member, _ = world
    authenticate_as(member)
    r = await _call(client, "list_findings", {})
    assert r.status_code == 200, r.text
    titles = {f["title"] for f in r.json()["result"]["items"]}
    assert "Weak domain policy" in titles and "Elsewhere" not in titles
