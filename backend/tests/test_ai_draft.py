"""POST /ai/draft (Draft with AI): gating, the record's view check, the
context it sends the provider, and that it writes nothing."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import func, select

from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding, _make_testcase

pytestmark = pytest.mark.asyncio

_ON = {"ai_enabled": "true", "ai_api_key": "k", "ai_streaming_enabled": "false"}


@pytest.fixture
def provider(monkeypatch):
    """Replace the provider HTTP call: records each request body and answers
    with a fixed draft (non-streaming or streaming, per the settings)."""
    from routers import ai

    calls: list[dict] = []
    state = {"settings": dict(_ON)}

    async def _settings(db):
        return dict(state["settings"])
    monkeypatch.setattr(ai, "_get_ai_settings", _settings)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body.get("stream"):
            chunks = [{"choices": [{"delta": {"content": part}}]} for part in ("Drafted ", "text.")]
            sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Drafted text."},
                                                      "finish_reason": "stop"}]})

    monkeypatch.setattr(ai, "_ai_http_client",
                        lambda cfg: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return type("P", (), {"calls": calls, "state": state})


def _system(call: dict) -> str:
    return call["messages"][0]["content"]


def _drafted(text: str) -> str:
    """The content the SSE stream carried, as the frontend parser reads it."""
    out, event = "", "chunk"
    for line in text.splitlines():
        if line.startswith("event: "):
            event = line[7:].strip()
        elif line.startswith("data: ") and event == "chunk":
            data = json.loads(line[6:])
            assert "error" not in data, data
            out += data["choices"][0]["delta"].get("content") or ""
    return out


async def _member(db_session, make_user, engagement, *perms):
    user = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [p.value for p in perms])
    await _assign(db_session, user, engagement, role)
    return user


async def _rich_finding(db_session, eng):
    return await _make_finding(
        db_session, eng, title="Unauthenticated invoice export", category="Access control",
        description="The billing portal returns any invoice.", impact="Read every customer's invoices.",
        technical_details="Handler loads by primary key.", cvss_score=7.5,
        cvss_vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N",
    )


async def test_refused_when_ai_disabled(client, db_session, make_user, authenticate_as, provider):
    provider.state["settings"] = {"ai_enabled": "false", "ai_api_key": "k"}
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/ai/draft", json={"resource_type": "finding", "field": "impact"})
    assert r.status_code == 403
    assert r.json()["detail"] == "AI assistant is disabled"
    assert provider.calls == []


async def test_refused_without_api_key(client, db_session, make_user, authenticate_as, provider):
    provider.state["settings"] = {"ai_enabled": "true", "ai_api_key": ""}
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/ai/draft", json={"resource_type": "finding", "field": "impact"})
    assert r.status_code == 400
    assert r.json()["detail"] == "API key not configured"
    assert provider.calls == []


async def test_finding_draft_uses_the_records_other_fields(client, db_session, make_user, authenticate_as,
                                                           provider):
    eng = await _make_engagement(db_session)
    f = await _rich_finding(db_session, eng)
    user = await _member(db_session, make_user, eng, Permission.FINDING_VIEW)
    authenticate_as(user)

    r = await client.post("/ai/draft", json={"resource_type": "finding", "resource_id": f.id,
                                             "field": "Steps to Reproduce"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    assert _drafted(r.text) == "Drafted text."
    assert "event: done" in r.text

    (call,) = provider.calls
    system = _system(call)
    for fact in ("Unauthenticated invoice export", "HIGH", "7.5", "Access control",
                 "The billing portal returns any invoice.", "Read every customer's invoices.",
                 "Handler loads by primary key."):
        assert fact in system, fact
    assert '"Steps to reproduce" field' in system
    assert "**Steps to reproduce.**" in system          # field-writing.md guidance for this field
    assert "[affected host]" in system                  # placeholder rule
    assert "tools" not in call                          # no tool calls
    assert call["messages"][1] == {"role": "user", "content": "Draft the steps to reproduce field."}


async def test_redraft_keeps_the_current_text_and_streams(client, db_session, make_user, authenticate_as,
                                                          provider):
    provider.state["settings"] = {**_ON, "ai_streaming_enabled": "true"}
    eng = await _make_engagement(db_session)
    f = await _rich_finding(db_session, eng)
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/ai/draft", json={
        "resource_type": "finding", "resource_id": f.id, "field": "impact",
        "current_text": "Operator read 14 invoices from `fs02`.", "instruction": "Tighten it."})
    assert r.status_code == 200, r.text
    assert _drafted(r.text) == "Drafted text."
    (call,) = provider.calls
    assert call["stream"] is True
    assert "Operator read 14 invoices from `fs02`." in _system(call)
    assert "REDRAFT" in _system(call)
    assert call["messages"][1]["content"] == "Tighten it."


@pytest.mark.parametrize("perms", [(), (Permission.TESTCASE_VIEW,)])
async def test_no_view_gets_the_same_status_as_get(client, db_session, make_user, authenticate_as,
                                                   provider, perms):
    eng = await _make_engagement(db_session)
    f = await _rich_finding(db_session, eng)
    authenticate_as(await _member(db_session, make_user, eng, *perms))

    got = await client.get(f"/findings/{f.id}")
    drafted = await client.post("/ai/draft", json={"resource_type": "finding", "resource_id": f.id,
                                                   "field": "impact"})
    assert got.status_code == 403
    assert (drafted.status_code, drafted.json()) == (got.status_code, got.json())

    missing = str(uuid.uuid4())
    got = await client.get(f"/findings/{missing}")
    drafted = await client.post("/ai/draft", json={"resource_type": "finding", "resource_id": missing,
                                                   "field": "impact"})
    assert got.status_code == drafted.status_code == 404
    assert provider.calls == []


async def test_draft_template_hidden_like_get(client, db_session, make_user, authenticate_as, provider):
    from models.finding_template import FindingTemplate
    from models.template_status import TemplateStatus
    owner = await make_user()
    t = FindingTemplate(id=str(uuid.uuid4()), title="Draft tpl", description="d", status=TemplateStatus.DRAFT,
                        created_by=owner.id)
    db_session.add(t)
    await db_session.flush()
    authenticate_as(await make_user())
    got = await client.get(f"/finding-templates/{t.id}")
    drafted = await client.post("/ai/draft", json={"resource_type": "finding_template", "resource_id": t.id,
                                                   "field": "impact"})
    assert got.status_code == drafted.status_code == 404
    authenticate_as(owner)
    r = await client.post("/ai/draft", json={"resource_type": "finding_template", "resource_id": t.id,
                                             "field": "impact"})
    assert r.status_code == 200, r.text
    assert "Draft tpl" in _system(provider.calls[-1])
    assert "Templates:" in _system(provider.calls[-1])


async def _layout(db_session, eng):
    from models.report_layout import ReportLayout, ReportSection, SectionType
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Final report")
    db_session.add(layout)
    await db_session.flush()
    summary = ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.TEXT,
                            title="Executive Summary", content="", sort_order=0)
    scope = ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.TEXT,
                          title="Scope & Methodology", content="Internal network, 3-14 March.", sort_order=1)
    db_session.add_all([summary, scope])
    await db_session.flush()
    return summary


async def test_report_section_includes_engagement_facts_but_not_unviewable_findings(
        client, db_session, make_user, authenticate_as, provider):
    eng = await _make_engagement(db_session, name="Operation Lantern", client_name="Globex",
                                 scope="All of 10.0.0.0/8", objectives="Reach the payroll database.")
    await _rich_finding(db_session, eng)
    await _make_testcase(db_session, eng.id, title="Kerberoast")
    section = await _layout(db_session, eng)

    # report_view only: engagement facts, no findings.
    authenticate_as(await _member(db_session, make_user, eng, Permission.REPORT_VIEW,
                                  Permission.TESTCASE_VIEW))
    r = await client.post("/ai/draft", json={"resource_type": "report_section", "resource_id": section.id,
                                             "field": "content"})
    assert r.status_code == 200, r.text
    system = _system(provider.calls[-1])
    for fact in ("Operation Lantern", "Globex", "All of 10.0.0.0/8", "Reach the payroll database.",
                 "Internal network, 3-14 March.", "**Executive summary.**"):
        assert fact in system, fact
    assert "## Test cases" in system and "Total: 1" in system
    assert "Unauthenticated invoice export" not in system
    assert "## Findings" not in system

    # With finding_view the findings summary appears.
    authenticate_as(await _member(db_session, make_user, eng, Permission.REPORT_VIEW, Permission.FINDING_VIEW))
    r = await client.post("/ai/draft", json={"resource_type": "report_section", "resource_id": section.id,
                                             "field": "content"})
    assert r.status_code == 200, r.text
    system = _system(provider.calls[-1])
    assert "Unauthenticated invoice export" in system
    assert "High 1" in system
    assert "## Test cases" not in system


async def test_report_section_without_report_view_is_refused_like_get(client, db_session, make_user,
                                                                       authenticate_as, provider):
    eng = await _make_engagement(db_session)
    section = await _layout(db_session, eng)
    authenticate_as(await _member(db_session, make_user, eng, Permission.FINDING_VIEW))
    got = await client.get(f"/engagements/{eng.id}/report-layouts/{section.report_layout_id}")
    drafted = await client.post("/ai/draft", json={"resource_type": "report_section", "resource_id": section.id,
                                                   "field": "content"})
    assert got.status_code == drafted.status_code == 403
    assert provider.calls == []


async def test_actual_result_is_never_a_draft_target(client, db_session, make_user, authenticate_as, provider):
    eng = await _make_engagement(db_session)
    tc = await _make_testcase(db_session, eng.id)
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/ai/draft", json={"resource_type": "testcase", "resource_id": tc.id,
                                             "field": "actual_result"})
    assert r.status_code == 400
    assert "actual result" in r.json()["detail"]
    r = await client.post("/ai/draft", json={"resource_type": "testcase", "resource_id": tc.id,
                                             "field": "Actual Result"})
    assert r.status_code == 400
    assert provider.calls == []


async def test_testcase_draft_reads_actual_result_as_context(client, db_session, make_user, authenticate_as,
                                                             provider):
    eng = await _make_engagement(db_session)
    tc = await _make_testcase(db_session, eng.id, title="Kerberoast svc accounts")
    tc.actual_result = "Cracked svc_backup in 4 minutes."
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/ai/draft", json={"resource_type": "testcase", "resource_id": tc.id,
                                             "field": "Execution Steps"})
    assert r.status_code == 200, r.text
    system = _system(provider.calls[-1])
    assert "Kerberoast svc accounts" in system and "Cracked svc_backup in 4 minutes." in system
    assert '"Steps" field' in system


async def test_new_record_draft_uses_the_form_values(client, db_session, make_user, authenticate_as, provider):
    authenticate_as(await make_user())
    r = await client.post("/ai/draft", json={
        "resource_type": "finding", "field": "description",
        "record_context": {"Title": "SMB signing disabled", "Severity": "MEDIUM", "Nested": {"x": 1}}})
    assert r.status_code == 200, r.text
    system = _system(provider.calls[-1])
    assert "SMB signing disabled" in system and "not saved yet" in system
    assert "Nested" not in system


async def test_draft_writes_nothing(client, db_session, make_user, authenticate_as, provider):
    from models.discussion import ActivityLog
    from models.finding import Finding
    eng = await _make_engagement(db_session)
    f = await _rich_finding(db_session, eng)
    await db_session.commit()
    snapshot = select(Finding.impact, Finding.description, Finding.updated_at).where(Finding.id == f.id)
    before = (await db_session.execute(snapshot)).one()
    logs = (await db_session.execute(select(func.count()).select_from(ActivityLog))).scalar_one()

    authenticate_as(await make_user(role="admin"))
    r = await client.post("/ai/draft", json={"resource_type": "finding", "resource_id": f.id,
                                             "field": "impact", "current_text": "Something else"})
    assert r.status_code == 200, r.text

    assert (await db_session.execute(snapshot)).one() == before
    assert (await db_session.execute(select(func.count()).select_from(ActivityLog))).scalar_one() == logs
