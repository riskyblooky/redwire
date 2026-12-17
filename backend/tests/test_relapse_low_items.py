"""Low items from the 2026-12-16 relapse review (fable_relapse_review.md):
partial updates on the newer handlers, the server triggers' dry-run events,
the expiry job and Burned, renewing an expired item, and re-linking a test
case to a template applied on its edit page."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from models.infra_domain import InfraDomain
from models.infra_item import InfraItem
from tests.factories import _grant, _make_engagement, _make_testcase


def _domain():
    return f"d{uuid.uuid4().hex[:10]}.example.org"


# ── Partial updates: null on a required field is a 400 ───────────────────

# (status / auto_renew on servers and name / status / auto_renew on domains
# are already refused by the schema's validators, a 422.)
@pytest.mark.parametrize("field", ["name", "infra_type"])
async def test_server_update_null_required_is_400(field, client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    item = InfraItem(id=str(uuid.uuid4()), name="srv", infra_type="OTHER")
    db_session.add(item)
    await db_session.flush()
    r = await client.put(f"/infra/items/{item.id}", json={field: None})
    assert r.status_code == 400 and field in r.json()["detail"]


async def test_domain_update_clears_an_optional_field(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    d = InfraDomain(id=str(uuid.uuid4()), name=_domain(), registrar="Namecheap")
    db_session.add(d)
    await db_session.flush()
    assert (await client.put(f"/infra/domains/{d.id}", json={"status": None})).status_code in (400, 422)
    r = await client.put(f"/infra/domains/{d.id}", json={"registrar": None})
    assert r.status_code == 200, r.text
    assert r.json()["registrar"] is None


async def test_page_reminder_null_is_400_not_ignored(client, make_user, authenticate_as):
    from utils.page_reminders import SLOTS
    authenticate_as(await make_user(role="admin"))
    slot = next(iter(SLOTS))
    r = await client.put("/page-reminders/settings", json={"reminders": {slot: {"text": None}}})
    assert r.status_code == 400 and "text" in r.json()["detail"]


# ── Automation dry run: server triggers have test events ─────────────────

async def test_server_trigger_dry_run_offers_events(db_session, make_user):
    from models.automation import AutomationRule
    from models.discussion import ActivityLog
    from utils.automation_dry_run import candidate_events, find_event
    item = InfraItem(id=str(uuid.uuid4()), name="c2-burned", infra_type="OTHER", status="BURNED")
    db_session.add(item)
    await db_session.flush()
    log = ActivityLog(id=str(uuid.uuid4()), engagement_id=None, user_id=None, action="updated_infra_item",
                      resource_type="infra_item", resource_id=item.id, resource_name=item.name)
    rule = AutomationRule(name="Burned server", trigger_type="server_burned", conditions=[], actions=[])
    db_session.add_all([log, rule])
    await db_session.flush()

    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view")
    events = await candidate_events(db_session, viewer, rule)
    assert [e["id"] for e in events] == [log.id]
    found = await find_event(db_session, viewer, rule, log.id)
    assert found["context"]["status"] == "BURNED"
    # Without infra_view: nothing (infrastructure is global, infra_view-gated).
    assert await candidate_events(db_session, await make_user(), rule) == []


# ── Expiry job and renewals ──────────────────────────────────────────────

async def test_expiry_job_keeps_burned(db_session):
    from utils.infra_lifecycle import run_domain_expiry_check, run_server_expiry_check
    today = date(2027, 3, 1)
    d = InfraDomain(id=str(uuid.uuid4()), name=_domain(), status="BURNED", expires_on=today - timedelta(days=1))
    s = InfraItem(id=str(uuid.uuid4()), name="burned-srv", infra_type="OTHER", status="BURNED",
                  expires_on=today - timedelta(days=1))
    db_session.add_all([d, s])
    await db_session.commit()
    [dn] = [n for n in await run_domain_expiry_check(db_session, today=today) if n["domain_id"] == d.id]
    [sn] = [n for n in await run_server_expiry_check(db_session, today=today) if n["server_id"] == s.id]
    assert d.status == "BURNED" and s.status == "BURNED"
    assert not dn["marked_expired"] and "stays marked Burned" in dn["details"]
    assert not sn["marked_expired"]


async def test_renewing_an_expired_item_rearms_it(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    future = (datetime.utcnow().date() + timedelta(days=365)).isoformat()
    d = InfraDomain(id=str(uuid.uuid4()), name=_domain(), status="EXPIRED",
                    expires_on=date(2026, 1, 1), last_expiry_notice_days=0)
    s = InfraItem(id=str(uuid.uuid4()), name="lapsed-srv", infra_type="OTHER", status="EXPIRED",
                  expires_on=date(2026, 1, 1), last_expiry_notice_days=0)
    keep = InfraDomain(id=str(uuid.uuid4()), name=_domain(), status="EXPIRED", expires_on=date(2026, 1, 1))
    db_session.add_all([d, s, keep])
    await db_session.flush()

    r = await client.put(f"/infra/domains/{d.id}", json={"expires_on": future})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "AVAILABLE"
    r = await client.put(f"/infra/items/{s.id}", json={"expires_on": future})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ACTIVE"
    # A status sent with the new date wins.
    r = await client.put(f"/infra/domains/{keep.id}", json={"expires_on": future, "status": "RETIRED"})
    assert r.json()["status"] == "RETIRED"
    got = (await db_session.execute(select(InfraDomain.last_expiry_notice_days).where(InfraDomain.id == d.id))).scalar_one()
    assert got is None  # the notices run again for the new date


# ── Test case: a template applied on the edit page re-links it ───────────

async def test_testcase_edit_relinks_to_applied_template(client, db_session, make_user, authenticate_as):
    from models.template_status import TemplateStatus
    from models.testcase import TestCase
    from models.testcase_template import TestCaseTemplate
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    tc = await _make_testcase(db_session, eng.id)
    tmpl = TestCaseTemplate(id=str(uuid.uuid4()), title="Kerberoast", category="AD", description="d",
                            status=TemplateStatus.PUBLISHED)
    db_session.add(tmpl)
    await db_session.flush()
    tc_id = tc.id
    r = await client.put(f"/testcases/{tc_id}", json={"title": "Kerberoast", "template_id": tmpl.id})
    assert r.status_code == 200, r.text
    got = (await db_session.execute(select(TestCase.source_template_id).where(TestCase.id == tc_id))).scalar_one()
    assert got == tmpl.id
    r = await client.put(f"/testcases/{tc_id}", json={"template_id": str(uuid.uuid4())})
    assert r.status_code == 400
