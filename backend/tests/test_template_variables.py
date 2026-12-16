"""Variables in template text (utils/template_variables.py): the whitelist
token replace, escaping, unknown / unavailable reporting, the resolve
endpoint's gates, runbook apply resolving server side, and import / export
carrying the raw tokens."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select

from models.asset import Asset
from models.client import Client
from models.finding_template import FindingTemplate
from models.permission import Permission
from models.runbook import Runbook, RunbookItem
from models.template_status import TemplateStatus
from models.testcase import TestCase
from models.testcase_template import TestCaseTemplate
from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role
from utils import template_variables as tv

VALUES = {n: None for n in tv.NAMES} | {
    "engagement.name": "Operation Nightfall", "engagement.client": "ACME Corp",
    "engagement.type": "Red Team", "engagement.status": "In Progress",
    "engagement.start_date": "3 November 2026", "engagement.end_date": "28 November 2026",
    "client.name": "ACME Corp", "client.contact_name": "Jane Doe",
    "asset.name": "VPN portal", "asset.identifier": "vpn.acme.example",
    "operator.name": "Alex Smith", "operator.username": "asmith",
    "today": "15 December 2026", "today_iso": "2026-12-15",
}


# ── the replacer ────────────────────────────────────────────────────────────

def test_every_variable_resolves():
    for name in tv.NAMES:
        r = tv.resolve_text(f"[{{{{ {name} }}}}]", VALUES, rich=False)
        assert r.text == f"[{VALUES[name]}]", name
        assert not r.unknown and not r.unavailable


def test_catalogue_matches_names_and_word_vocabulary():
    from utils.reports.word.variables import VARIABLES as WORD
    word = {v[0] for v in WORD}
    assert {v["name"] for v in tv.catalogue()} == tv.NAMES
    # The shared ones use the Word names exactly.
    for name in ("engagement.name", "engagement.client", "engagement.type", "engagement.status",
                 "engagement.start_date", "engagement.end_date", "client.name", "client.contact_name"):
        assert name in word and name in tv.NAMES


def test_whitespace_variants():
    for t in ("{{client.name}}", "{{ client.name }}", "{{   client.name\t}}", "{{ client.contact\\_name }}"):
        r = tv.resolve_text(t, VALUES, rich=False)
        assert r.text in ("ACME Corp", "Jane Doe"), t
    assert tv.resolve_text("{{client.name}}{{engagement.name}}", VALUES, rich=False).text == "ACME CorpOperation Nightfall"
    # The editor autolinks a typed dotted name; the token still matches...
    assert tv.resolve_text("{{ [operator.name](http://operator.name) }}", VALUES, rich=True).text == "Alex Smith"
    # ...but only when the link is just the name.
    r = tv.resolve_text("{{ [operator.name](http://evil.example) }}", VALUES, rich=True)
    assert r.text == "{{ [operator.name](http://evil.example) }}" and r.unknown


def test_unknown_left_as_is_and_reported():
    r = tv.resolve_text("Hi {{ typo }} and {{ client.nmae }} for {{ client.name }}", VALUES, rich=False)
    assert r.text == "Hi {{ typo }} and {{ client.nmae }} for ACME Corp"
    assert r.unknown == ["typo", "client.nmae"]


def test_no_expression_evaluation():
    for expr in ("{{ 7*7 }}", "{{ config }}", "{{ ''.__class__ }}", "{{ ''.__class__.__mro__ }}",
                 "{{ client.name|upper }}", "{{ client.name.__class__ }}", "{% for x in y %}",
                 "{{ request.application }}", "${7*7}", "{{ CLIENT.NAME }}", "{{ self }}"):
        r = tv.resolve_text(expr, VALUES, rich=True)
        assert r.text == expr, expr
        assert "49" not in r.text
    assert tv.resolve_text("{{ 7*7 }}", VALUES, rich=False).unknown == ["7*7"]


def test_values_are_not_re_expanded():
    vals = VALUES | {"client.name": "{{ engagement.name }}"}
    assert tv.resolve_text("{{ client.name }}", vals, rich=False).text == "{{ engagement.name }}"


def test_unavailable_left_as_is_and_reported():
    vals = VALUES | {"asset.name": None}
    r = tv.resolve_text("On {{ asset.name }}", vals, rich=True)
    assert r.text == "On {{ asset.name }}" and r.unavailable == ["asset.name"] and not r.unknown


def test_rich_fields_escape_markup():
    vals = VALUES | {"client.name": "<img src=x onerror=alert(1)> **ACME** & [x](javascript:y) `c` #1_a"}
    out = tv.resolve_text("Client: {{ client.name }}", vals, rich=True).text
    assert "<" not in out and ">" not in out.replace("&gt;", "")
    assert "&lt;img src=x onerror=alert(1)&gt;" in out
    assert "\\*\\*ACME\\*\\*" in out and "&amp;" in out and "\\[x\\]" in out and "\\`c\\`" in out
    assert "\\#1\\_a" in out
    # A value can't start a list or break onto a new line.
    assert tv.escape_markdown("- item") == "\\- item"
    assert tv.escape_markdown("1. item") == "1\\. item"
    assert tv.escape_markdown("a\nb\r\n# c") == "a b \\# c"
    # The plain title takes the value as text (rendered escaped by the UI).
    assert tv.resolve_text("{{ client.name }}", vals, rich=False).text.startswith("<img")
    assert "\n" not in tv.resolve_text("{{ client.name }}", VALUES | {"client.name": "a\nb"}, rich=False).text


def test_rich_value_renders_as_text_in_report_markdown():
    from utils.reports.html_report import _markdown_without_raw_html
    vals = VALUES | {"client.name": "<b>x</b> **y** _z_"}
    html = _markdown_without_raw_html(tv.resolve_text("{{ client.name }}", vals, rich=True).text)
    assert "<b>" not in html and "<strong>" not in html and "<em>" not in html
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "**y**" in html and "_z_" in html


# ── the resolve endpoint ────────────────────────────────────────────────────

def _url(eng_id):
    return f"/engagements/{eng_id}/template-variables/resolve"


async def test_resolve_endpoint_fills_values(client, db_session, make_user, authenticate_as):
    cl = Client(id=str(uuid.uuid4()), name="ACME Holdings", contact_name="Jane Doe")
    db_session.add(cl)
    await db_session.flush()
    eng = await _make_engagement(db_session, client_id=cl.id, client_name="ACME Corp",
                                 start_date=datetime(2026, 11, 3), end_date=None)
    a1 = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="VPN", asset_type="host", identifier="10.0.0.1")
    a2 = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="Web", asset_type="host", identifier="web.example")
    db_session.add_all([a1, a2])
    me = await make_user(role="admin", full_name="Alex Smith")
    await db_session.commit()
    authenticate_as(me)

    r = await client.post(_url(eng.id), json={
        "title": "{{ engagement.name }} — {{ client.name }}",
        "description": "Contact {{ client.contact_name }} from {{ engagement.start_date }} to {{ engagement.end_date }}; "
                       "{{ operator.name }} on {{ asset.name }} ({{ asset.identifier }}) {{ wat }}",
        "asset_ids": [a1.id, a2.id],
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fields"]["title"] == f"{eng.name} — ACME Holdings"
    assert set(body["fields"]) == {"title", "description"}
    d = body["fields"]["description"]
    assert "Contact Jane Doe from 3 November 2026 to {{ engagement.end_date }}" in d
    assert "Alex Smith on VPN, Web (10.0.0.1, web.example) {{ wat }}" in d
    assert body["unknown"] == ["wat"] and body["unavailable"] == ["engagement.end_date"]

    # Without assets, the asset variables are unavailable.
    r = await client.post(_url(eng.id), json={"steps": "{{ asset.name }}"})
    assert r.json() == {"fields": {"steps": "{{ asset.name }}"}, "unknown": [], "unavailable": ["asset.name"]}


async def test_resolve_endpoint_visibility(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    other = await _make_engagement(db_session)
    foreign_asset = Asset(id=str(uuid.uuid4()), engagement_id=other.id, name="Secret", asset_type="host",
                          identifier="secret.internal")
    db_session.add(foreign_asset)
    view_only = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value])
    op = await make_user(role="operator")
    await _assign(db_session, op, eng, view_only)
    await db_session.commit()
    authenticate_as(op)

    # An engagement the user can't see: refused, nothing about it leaks.
    r = await client.post(_url(other.id), json={"title": "{{ engagement.name }}"})
    assert r.status_code == 403 and other.name not in r.text
    assert (await client.post(_url(str(uuid.uuid4())), json={"title": "x"})).status_code == 404
    # Visible engagement: fine.
    r = await client.post(_url(eng.id), json={"title": "{{ engagement.name }}"})
    assert r.status_code == 200 and r.json()["fields"]["title"] == eng.name
    # Assets need asset_view there...
    r = await client.post(_url(eng.id), json={"title": "{{ asset.name }}", "asset_ids": [foreign_asset.id]})
    assert r.status_code == 403 and "Secret" not in r.text
    # ...and must belong to this engagement.
    role = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value, Permission.ASSET_VIEW.value])
    op2 = await make_user(role="operator")
    await _assign(db_session, op2, eng, role)
    await _assign(db_session, op2, other, role)
    await db_session.commit()
    authenticate_as(op2)
    r = await client.post(_url(eng.id), json={"title": "{{ asset.name }}", "asset_ids": [foreign_asset.id]})
    assert r.status_code == 404 and "Secret" not in r.text


async def test_resolve_endpoint_limits_and_catalogue(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    me = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(me)
    assert (await client.post(_url(eng.id), json={"title": "x" * 501})).status_code == 422
    assert (await client.post(_url(eng.id), json={"asset_ids": ["a"] * 101})).status_code == 422
    r = await client.get("/template-variables")
    assert r.status_code == 200
    names = [v["name"] for v in r.json()]
    assert names == [v[0] for v in tv.VARIABLES]
    assert all(v["description"] and v["group"] for v in r.json())
    # A resolved title is clamped to the title limit.
    long_client = "C" * 250
    eng.client_name = long_client
    await db_session.commit()
    r = await client.post(_url(eng.id), json={"title": "{{ engagement.client }} " * 3})
    assert r.status_code == 200 and len(r.json()["fields"]["title"]) == 500


async def test_unauthenticated_refused(client, db_session):
    eng = await _make_engagement(db_session)
    await db_session.commit()
    assert (await client.get("/template-variables")).status_code == 401
    assert (await client.post(_url(eng.id), json={"title": "x"})).status_code == 401


# ── runbook apply ───────────────────────────────────────────────────────────

async def test_runbook_apply_resolves_variables(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin", full_name="Alex Smith")
    eng = await _make_engagement(db_session, client_name="ACME <Corp>")
    tpl = TestCaseTemplate(id=str(uuid.uuid4()), title="Phish {{ engagement.client }}", category="Recon",
                           description="Target **{{ client.name }}** by {{ operator.name }} {{ 7*7 }}",
                           steps="Run against {{ asset.name }}", expected_result="{{ engagement.name }} detects",
                           status=TemplateStatus.PUBLISHED, created_by=admin.id)
    rb = Runbook(id=str(uuid.uuid4()), name=f"rb-{uuid.uuid4().hex[:6]}", status=TemplateStatus.PUBLISHED,
                 created_by=admin.id)
    db_session.add_all([tpl, rb])
    await db_session.flush()
    db_session.add(RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=tpl.id, sort_order=0))
    await db_session.commit()
    authenticate_as(admin)

    r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}")
    assert r.status_code == 204, r.text
    tc = (await db_session.execute(
        select(TestCase).where(TestCase.engagement_id == eng.id).execution_options(populate_existing=True)
    )).scalar_one()
    assert tc.title == "Phish ACME <Corp>"                      # plain: as text
    assert tc.description == "Target **ACME &lt;Corp&gt;** by Alex Smith {{ 7*7 }}"  # markdown: escaped
    assert tc.steps == "Run against {{ asset.name }}"          # no asset on a runbook apply
    assert tc.expected_result == f"{eng.name} detects"
    # The template itself keeps its tokens.
    await db_session.refresh(tpl)
    assert tpl.title == "Phish {{ engagement.client }}"


# ── import / export ─────────────────────────────────────────────────────────

async def test_transfer_carries_raw_tokens(client, db_session, make_user, authenticate_as):
    u = await make_user(role="admin")
    await _grant(db_session, u, "template_view")
    raw = "For {{ client.name }} ({{ typo }}) {{ 7*7 }}"
    t = FindingTemplate(id=str(uuid.uuid4()), title=f"Var {{{{ engagement.name }}}} {uuid.uuid4().hex[:6]}",
                        category="Web", description=raw, impact=raw, mitigations=raw, references=raw,
                        status=TemplateStatus.PUBLISHED, created_by=u.id)
    db_session.add(t)
    await db_session.commit()
    authenticate_as(u)
    doc = (await client.post("/template-transfer/export", json={"type": "finding", "ids": [t.id]})).json()
    exported = doc["finding_templates"][0]
    assert exported["title"] == t.title
    assert all(exported[k] == raw for k in ("description", "impact", "mitigations", "references"))
    # Re-import under a new name: the tokens arrive untouched.
    exported["title"] = "Imported {{ client.name }}"
    r = await client.post("/template-transfer/import", json={"document": doc})
    assert r.status_code == 200, r.text
    row = (await db_session.execute(
        select(FindingTemplate).where(FindingTemplate.title == "Imported {{ client.name }}")
    )).scalar_one()
    assert row.description == raw and row.references == raw
