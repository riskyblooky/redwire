"""The in-app AI tools and dashboard widgets read what the REST lists show:
the engagements and record types the user holds the view permission for.
Both scoped by assignment, so a view-all user (VIEW_ALL_ENGAGEMENTS from a
group, not a member) got nothing, and a member without finding_view still
counted findings on a dashboard."""

from __future__ import annotations

import uuid

from models.finding import Severity
from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role, _make_finding
from tests.test_view_all_engagements import _view_all_user


async def _world(db_session, make_user):
    eng = await _make_engagement(db_session)
    await _make_finding(db_session, eng, severity=Severity.HIGH)
    no_findings, with_findings = await make_user(), await make_user()
    await _assign(db_session, no_findings, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await _assign(db_session, with_findings, eng, await _make_engagement_role(
        db_session, ["engagement_view", "finding_view"]))
    view_all = await _view_all_user(db_session, make_user)
    await db_session.commit()
    return eng, no_findings, with_findings, view_all


async def _tool(client, authenticate_as, user, name, args):
    authenticate_as(user)
    r = await client.post("/ai/mcp/call-tool", json={"tool_name": name, "arguments": args})
    assert r.status_code == 200, r.text
    return r.json()["result"]


async def test_ai_tools_follow_view_permissions(client, db_session, make_user, authenticate_as):
    eng, no_findings, with_findings, view_all = await _world(db_session, make_user)
    tool = lambda *a: _tool(client, authenticate_as, *a)  # noqa: E731

    ids = {e["id"] for e in (await tool(view_all, "list_engagements", {}))["items"]}
    assert eng.id in ids
    found = await tool(view_all, "list_findings", {"engagement_id": eng.id})
    assert found["total"] == 1
    stats = await tool(view_all, "get_global_stats", {})
    assert stats["overview"]["total_engagements"] >= 1 and stats["overview"]["total_findings"] >= 1
    assert "findings" in (await tool(view_all, "get_engagement_stats", {"engagement_id": eng.id}))["counts"]

    outsider = await make_user()
    assert eng.id not in {e["id"] for e in (await tool(outsider, "list_engagements", {}))["items"]}


async def test_dashboard_widget_counts_follow_view_permissions(client, db_session, make_user, authenticate_as):
    from models.dashboard_widget import DashboardWidget
    eng, no_findings, with_findings, view_all = await _world(db_session, make_user)
    widget = DashboardWidget(id=str(uuid.uuid4()), name="Findings by severity", widget_type="bar",
                             data_source="custom_query", config={"query": {
                                 "table": "findings", "group_by": "severity",
                                 "aggregation": "count", "value_column": "id",
                                 "filters": [{"column": "engagement_id", "operator": "eq", "value": eng.id}]}})
    db_session.add(widget)
    await db_session.commit()

    async def total(user):
        authenticate_as(user)
        r = await client.get(f"/dashboard/widgets/{widget.id}/data")
        assert r.status_code == 200, r.text
        return sum(d["value"] for d in r.json()["data"])

    assert await total(view_all) == 1
    assert await total(with_findings) == 1
    assert await total(no_findings) == 0


async def test_activity_widget_counts_follow_row_type(client, db_session, make_user, authenticate_as):
    from models.dashboard_widget import DashboardWidget
    from models.discussion import ActivityLog
    eng, no_findings, with_findings, view_all = await _world(db_session, make_user)
    for rtype in ("vault", "finding", "spray", "engagement"):
        db_session.add(ActivityLog(engagement_id=eng.id, action=f"created_{rtype}", resource_type=rtype,
                                   resource_id=str(uuid.uuid4()), resource_name=rtype))
    widget = DashboardWidget(id=str(uuid.uuid4()), name="Activity by type", widget_type="bar",
                             data_source="custom_query", config={"query": {
                                 "table": "activity_logs", "group_by": "resource_type",
                                 "aggregation": "count", "value_column": "id"}})
    db_session.add(widget)
    await db_session.commit()

    async def types(user):
        authenticate_as(user)
        r = await client.get(f"/dashboard/widgets/{widget.id}/data")
        assert r.status_code == 200, r.text
        return sorted(d["label"] for d in r.json()["data"])

    assert await types(no_findings) == ["engagement"]
    assert await types(with_findings) == ["engagement", "finding"]
