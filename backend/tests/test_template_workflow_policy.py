"""Template workflow, step 4 of docs/configurable-statuses.md: ARCHIVED,
the per-library require-review policy, status display settings, and the
reviewer / author notifications (plus the finding notify_reviewers role)."""

from __future__ import annotations
import uuid
from sqlalchemy import select
from models.notification import Notification
from models.permission import Permission
from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role, _make_finding
from models.engagement import Engagement, EngagementStatus
from models.template_status import TemplateStatus
from models.testcase_template import TestCaseTemplate


async def _notes(db, user, event_type):
    return (await db.execute(select(Notification).where(
        Notification.user_id == user.id, Notification.event_type == event_type))).scalars().all()


async def _published(db, owner):
    from models.finding_template import FindingTemplate
    from models.template_status import TemplateStatus
    t = FindingTemplate(id=str(uuid.uuid4()), title=f"tpl-{uuid.uuid4().hex[:6]}", description="d",
                        status=TemplateStatus.PUBLISHED, created_by=owner.id)
    db.add(t)
    await db.flush()
    return t


# ── Settings ──

async def test_settings_read_by_anyone_written_by_site_admins(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    body = (await client.get("/template-workflow")).json()
    assert body["statuses"]["ARCHIVED"]["label"] == "Archived"
    assert body["require_review"] == {"finding": True, "testcase": True, "runbook": True}
    assert (await client.put("/template-workflow", json={"require_review": {"runbook": False}})).status_code == 403

    authenticate_as(await make_user(role="admin"))
    r = await client.put("/template-workflow", json={
        "statuses": {"SUBMITTED": {"label": "Awaiting review", "color": "#123456"}},
        "require_review": {"runbook": False}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["statuses"]["SUBMITTED"] == {"label": "Awaiting review", "color": "#123456"}
    assert body["statuses"]["DRAFT"]["label"] == "Draft"
    assert body["require_review"]["runbook"] is False and body["require_review"]["finding"] is True
    assert (await client.put("/template-workflow", json={"statuses": {"BOGUS": {"label": "x"}}})).status_code == 400
    assert (await client.put("/template-workflow", json={"require_review": {"notes": False}})).status_code == 400


# ── Review policy + notifications ──

async def test_submit_notifies_curators_and_review_notifies_author(client, db_session, make_user, authenticate_as):
    author = await make_user(role="operator")
    curator = await make_user(role="operator")
    bystander = await make_user(role="operator")
    await _grant(db_session, curator, "manage_finding_templates")
    authenticate_as(author)
    t = (await client.post("/finding-templates", json={"title": "SQLi", "description": "d"})).json()
    r = await client.post(f"/finding-templates/{t['id']}/submit")
    assert r.json()["status"] == "SUBMITTED"
    assert len(await _notes(db_session, curator, "template_submitted")) == 1
    assert await _notes(db_session, bystander, "template_submitted") == []
    assert await _notes(db_session, author, "template_submitted") == []

    authenticate_as(curator)
    r = await client.post(f"/finding-templates/{t['id']}/reject", json={"review_note": "Add impact"})
    assert r.status_code == 200
    [n] = await _notes(db_session, author, "template_reviewed")
    assert "sent back" in n.title and "Add impact" in n.message

    authenticate_as(author)
    sub = (await client.post(f"/finding-templates/{t['id']}/submit")).json()
    authenticate_as(curator)
    r = await client.post(f"/finding-templates/{t['id']}/approve", json={"expected_updated_at": sub["updated_at"]})
    assert r.json()["status"] == "PUBLISHED"
    assert any("published" in n.title for n in await _notes(db_session, author, "template_reviewed"))


async def test_review_off_submit_publishes(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    await client.put("/template-workflow", json={"require_review": {"testcase": False}})
    author = await make_user(role="operator")
    authenticate_as(author)
    t = (await client.post("/testcase-templates", json={"title": "Kerberoast", "category": "AD",
                                                       "description": "d"})).json()
    r = await client.post(f"/testcase-templates/{t['id']}/submit")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PUBLISHED" and r.json()["published_by"] == author.id
    # Other libraries still need review.
    f = (await client.post("/finding-templates", json={"title": "XSS", "description": "d"})).json()
    assert (await client.post(f"/finding-templates/{f['id']}/submit")).json()["status"] == "SUBMITTED"


async def test_review_off_runbook_submit_keeps_the_published_template_gate(client, db_session, make_user, authenticate_as):
    from models.runbook import Runbook, RunbookItem
    from models.template_status import TemplateStatus
    from models.testcase_template import TestCaseTemplate
    authenticate_as(await make_user(role="admin"))
    await client.put("/template-workflow", json={"require_review": {"runbook": False}})
    author = await make_user(role="operator")
    draft_tpl = TestCaseTemplate(id=str(uuid.uuid4()), title="t", category="Recon", description="d",
                                 status=TemplateStatus.DRAFT, created_by=author.id)
    rb = Runbook(id=str(uuid.uuid4()), name="rb", runbook_type="Recon", status=TemplateStatus.DRAFT,
                 created_by=author.id)
    db_session.add_all([draft_tpl, rb])
    await db_session.flush()
    db_session.add(RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=draft_tpl.id, sort_order=0))
    await db_session.commit()
    authenticate_as(author)
    assert (await client.post(f"/runbooks/{rb.id}/submit")).status_code == 409


# ── Archive ──

async def test_archive_hides_from_lists_but_stays_readable(client, db_session, make_user, authenticate_as):
    owner = await make_user(role="operator")
    curator = await make_user(role="operator")
    await _grant(db_session, curator, "manage_finding_templates")
    t = await _published(db_session, owner)
    await db_session.commit()

    authenticate_as(owner)
    assert (await client.post(f"/finding-templates/{t.id}/archive")).status_code == 403
    authenticate_as(curator)
    r = await client.post(f"/finding-templates/{t.id}/archive")
    assert r.status_code == 200 and r.json()["status"] == "ARCHIVED"
    assert (await client.post(f"/finding-templates/{t.id}/archive")).status_code == 409

    authenticate_as(owner)
    ids = [x["id"] for x in (await client.get("/finding-templates")).json()["items"]]
    assert t.id not in ids
    ids = [x["id"] for x in (await client.get("/finding-templates", params={"status": "ARCHIVED"})).json()["items"]]
    assert t.id in ids
    assert (await client.get(f"/finding-templates/{t.id}")).status_code == 200

    authenticate_as(curator)
    assert (await client.put(f"/finding-templates/{t.id}", json={"title": "x"})).status_code == 409
    r = await client.post(f"/finding-templates/{t.id}/unarchive")
    assert r.json()["status"] == "PUBLISHED"


async def test_archived_runbook_is_not_applied_and_items_show_template_status(client, db_session, make_user, authenticate_as):
    from models.runbook import Runbook, RunbookItem
    from models.template_status import TemplateStatus
    from models.testcase_template import TestCaseTemplate
    admin = await make_user(role="admin")
    tpl = TestCaseTemplate(id=str(uuid.uuid4()), title="t", category="Recon", description="d",
                           status=TemplateStatus.ARCHIVED, created_by=admin.id)
    rb = Runbook(id=str(uuid.uuid4()), name="rb", runbook_type="Recon", status=TemplateStatus.ARCHIVED,
                 created_by=admin.id)
    db_session.add_all([tpl, rb])
    await db_session.flush()
    db_session.add(RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=tpl.id, sort_order=0))
    eng = await _make_engagement(db_session)
    await db_session.commit()
    authenticate_as(admin)
    body = (await client.get(f"/runbooks/{rb.id}")).json()
    assert body["items"][0]["template"]["status"] == "ARCHIVED"
    assert (await client.post(f"/runbooks/{rb.id}/apply/{eng.id}")).status_code == 409


# ── Finding notify_reviewers ──

async def test_in_review_notifies_engagement_reviewers(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    viewer_role = await _make_engagement_role(db_session, [
        Permission.ENGAGEMENT_VIEW.value, Permission.FINDING_VIEW.value, Permission.FINDING_EDIT.value,
        Permission.FINDING_CREATE.value])
    no_findings_role = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value])
    author, reviewer, blind, outsider = [await make_user(role="operator") for _ in range(4)]
    await _assign(db_session, author, eng, viewer_role)
    await _assign(db_session, reviewer, eng, viewer_role)
    await _assign(db_session, blind, eng, no_findings_role)
    f = await _make_finding(db_session, eng, created_by=author.id)
    await db_session.commit()

    authenticate_as(author)
    r = await client.put(f"/findings/{f.id}", json={"status": "IN_REVIEW"})
    assert r.status_code == 200, r.text
    assert len(await _notes(db_session, reviewer, "finding_review_requested")) == 1
    for u in (author, blind, outsider):
        assert await _notes(db_session, u, "finding_review_requested") == []


S = EngagementStatus


async def _engagement(db, owner, status=S.IN_PROGRESS):
    eng = Engagement(id=str(uuid.uuid4()), name="Status Test", client_name="ACME",
                     engagement_type="external_pentest", status=status, created_by=owner.id)
    db.add(eng)
    await db.flush()
    return eng


async def test_approved_runbook_applies_frozen_content(client, db_session, make_user, authenticate_as):
    from models.testcase import TestCase

    admin = await make_user(role="admin", username=f"rb_ad_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    tmpl = TestCaseTemplate(id=str(uuid.uuid4()), title="Kerberoast", category="Exploitation",
                            description="original body", steps="1. GetUserSPNs",
                            status=TemplateStatus.PUBLISHED, created_by=admin.id)
    db_session.add(tmpl)
    await db_session.flush()

    rb = await client.post("/runbooks", json={"name": "AD sweep", "items": [
        {"temp_key": "a", "template_id": tmpl.id, "sort_order": 0}]})
    assert rb.status_code == 201, rb.text
    rid = rb.json()["id"]
    appr = await client.post(f"/runbooks/{rid}/approve", json={})
    assert appr.status_code == 200, appr.text
    assert appr.json()["items"][0]["frozen_at"] is not None

    # Template is later unpublished and edited — the approved runbook is unaffected.
    tmpl.status = TemplateStatus.DRAFT
    tmpl.description = "tampered body"
    await db_session.flush()

    eng = await _engagement(db_session, admin)
    applied = await client.post(f"/runbooks/{rid}/apply/{eng.id}")
    assert applied.status_code == 204, applied.text
    tc = (await db_session.execute(select(TestCase).where(TestCase.engagement_id == eng.id))).scalar_one()
    assert tc.description == "original body"


async def test_applied_runbook_keeps_template_attack_techniques(client, db_session, make_user, authenticate_as):
    """Applying a runbook copies each template's ATT&CK techniques onto the
    test case it creates (they used to be dropped)."""
    from models.associations import TestCaseAttackTechnique
    from models.runbook import Runbook, RunbookItem
    from models.testcase import TestCase
    admin = await make_user(role="admin")
    tpl = TestCaseTemplate(id=str(uuid.uuid4()), title="Kerberoast", category="Recon", description="d",
                           status=TemplateStatus.PUBLISHED, created_by=admin.id,
                           attack_technique_ids=["T1558.003", "T1087", "T1558.003"])
    rb = Runbook(id=str(uuid.uuid4()), name="rb", runbook_type="Recon", status=TemplateStatus.PUBLISHED,
                 created_by=admin.id)
    db_session.add_all([tpl, rb])
    await db_session.flush()
    db_session.add(RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=tpl.id, sort_order=0))
    eng = await _make_engagement(db_session)
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.post(f"/runbooks/{rb.id}/apply/{eng.id}")).status_code == 204
    tc = (await db_session.execute(select(TestCase).where(TestCase.engagement_id == eng.id))).scalar_one()
    techniques = (await db_session.execute(select(TestCaseAttackTechnique.technique_id)
                                           .where(TestCaseAttackTechnique.testcase_id == tc.id))).scalars().all()
    assert sorted(techniques) == ["T1087", "T1558.003"]
