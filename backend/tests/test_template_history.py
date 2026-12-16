"""Finding template defaults (severity / scoring / tags pre-filled by the
picker), "where used" with its engagement scoping and the never-used /
stale filters, revision history + diff for published templates and
runbooks, and "template changed since this was created" on findings and
test cases."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from models.finding import Tag
from models.finding_template import FindingTemplate
from models.permission import Permission
from models.template_revision import TemplateRevision
from models.template_status import TemplateStatus
from models.testcase_template import TestCaseTemplate as CaseTemplate
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding

CVSS_CRIT = {"AV": "N", "AC": "L", "PR": "N", "UI": "N", "S": "U", "C": "H", "I": "H", "A": "H"}


async def _tag(db, name, entity_type="finding"):
    t = Tag(id=str(uuid.uuid4()), name=f"{name}-{uuid.uuid4().hex[:6]}", entity_type=entity_type)
    db.add(t)
    await db.flush()
    return t


async def _published_finding_template(client, **body):
    r = await client.post("/finding-templates", json={"title": "SMB signing", "description": "v1", **body})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    r = await client.post(f"/finding-templates/{tid}/approve")
    assert r.status_code == 200, r.text
    return tid


# ── defaults ─────────────────────────────────────────────────────────────

async def test_defaults_round_trip_and_reach_the_picker(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    web, auth = await _tag(db_session, "web"), await _tag(db_session, "auth")
    tc_tag = await _tag(db_session, "tc", entity_type="testcase")

    # Unset: the picker keeps today's behaviour (nothing to pre-fill).
    plain = await _published_finding_template(client)
    r = await client.get(f"/finding-templates/{plain}")
    body = r.json()
    assert (body["default_severity"], body["default_cvss_score"], body["default_cvss_vector"],
            body["default_tag_ids"]) == (None, None, None, [])

    # Raw values round-trip; unknown ids and tags of another kind are dropped.
    r = await client.post("/finding-templates", json={
        "title": "Weak TLS", "description": "d", "default_severity": "LOW", "default_cvss_score": 3.7,
        "default_cvss_vector": "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:L/I:N/A:N",
        "default_tag_ids": [web.id, str(uuid.uuid4()), tc_tag.id, auth.id, web.id]})
    assert r.status_code == 201, r.text
    tls = r.json()
    assert tls["default_severity"] == "LOW" and tls["default_cvss_score"] == 3.7
    assert tls["default_tag_ids"] == [web.id, auth.id]

    # A scoring model + inputs are scored server-side (client values ignored).
    r = await client.put(f"/finding-templates/{tls['id']}", json={
        "default_score_model": "cvss31", "default_score_inputs": CVSS_CRIT, "default_cvss_score": 1.0})
    assert r.status_code == 200, r.text
    scored = r.json()
    assert (scored["default_severity"], scored["default_cvss_score"], scored["default_cvss_vector"]) == (
        "CRITICAL", 9.8, "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H")
    r = await client.put(f"/finding-templates/{tls['id']}", json={"default_score_inputs": {"AV": "bogus"}})
    assert r.status_code == 400, r.text

    # The picker's list carries the defaults.
    await client.post(f"/finding-templates/{tls['id']}/approve")
    r = await client.get("/finding-templates", params={"status": "PUBLISHED", "q": "Weak TLS"})
    row = next(t for t in r.json()["items"] if t["id"] == tls["id"])
    assert row["default_severity"] == "CRITICAL" and row["default_tag_ids"] == [web.id, auth.id]
    assert row["default_score_model"] == "cvss31" and row["default_score_inputs"]

    # Clearing works (null), and a tag merge / delete follows the tags.
    r = await client.put(f"/finding-templates/{tls['id']}", json={"default_tag_ids": None})
    assert r.json()["default_tag_ids"] == []
    await client.put(f"/finding-templates/{tls['id']}", json={"default_tag_ids": [web.id, auth.id]})
    r = await client.post(f"/tags/{web.id}/merge", json={"into_tag_id": auth.id})
    assert r.status_code == 200, r.text
    tmpl = (await db_session.execute(
        select(FindingTemplate).where(FindingTemplate.id == tls["id"]).execution_options(populate_existing=True)
    )).scalar_one()
    assert tmpl.default_tag_ids == [auth.id]
    r = await client.delete(f"/tags/{auth.id}")
    assert r.status_code == 204, r.text
    await db_session.refresh(tmpl)
    assert tmpl.default_tag_ids == []


# ── where used ───────────────────────────────────────────────────────────

async def test_where_used_lists_only_visible_records(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    tid = await _published_finding_template(client)
    mine, theirs = await _make_engagement(db_session), await _make_engagement(db_session)
    for eng, n in ((mine, 2), (theirs, 3)):
        for i in range(n):
            await _make_finding(db_session, eng, title=f"{eng.name} #{i}", source_template_id=tid)
    await _make_finding(db_session, mine, title="unrelated")

    r = await client.get(f"/finding-templates/{tid}/usage")
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 5 and len(r.json()["items"]) == 5
    item = r.json()["items"][0]
    assert item["kind"] == "finding" and item["engagement_name"] and item["severity"] == "HIGH"

    op = await make_user()
    role = await _make_engagement_role(db_session, [Permission.FINDING_VIEW.value])
    await _assign(db_session, op, mine, role)
    authenticate_as(op)
    r = await client.get(f"/finding-templates/{tid}/usage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2 == len(body["items"])
    assert r.headers["X-Total-Count"] == "2"
    assert {i["engagement_id"] for i in body["items"]} == {mine.id}
    r = await client.get(f"/finding-templates/{tid}/usage", params={"limit": 1})
    assert r.json()["total"] == 2 and len(r.json()["items"]) == 1

    # A template the caller can't see is a 404, not an empty list.
    authenticate_as(admin)
    r = await client.post("/finding-templates", json={"title": "Admin draft", "description": "d"})
    draft = r.json()["id"]
    authenticate_as(op)
    assert (await client.get(f"/finding-templates/{draft}/usage")).status_code == 404


async def test_never_used_and_stale_filters(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    tag = uuid.uuid4().hex[:8]
    used_by_finding = await _published_finding_template(client, title=f"{tag} linked")
    applied = await _published_finding_template(client, title=f"{tag} applied")
    unused = await _published_finding_template(client, title=f"{tag} unused")
    await _make_finding(db_session, eng, source_template_id=used_by_finding)
    assert (await client.post(f"/finding-templates/{applied}/use")).status_code == 200

    r = await client.get("/finding-templates", params={"q": tag, "unused": "true"})
    assert [t["id"] for t in r.json()["items"]] == [unused]

    old = (await db_session.execute(select(FindingTemplate).where(FindingTemplate.id == applied))).scalar_one()
    old.updated_at = datetime.utcnow() - timedelta(days=400)
    await db_session.flush()
    r = await client.get("/finding-templates", params={"q": tag, "stale": "true"})
    assert [t["id"] for t in r.json()["items"]] == [applied]

    # Same filters on the other two libraries.
    assert (await client.get("/testcase-templates", params={"unused": "true", "stale": "true"})).status_code == 200
    assert (await client.get("/runbooks", params={"unused": "true", "stale": "true"})).status_code == 200


# ── revisions and diff ───────────────────────────────────────────────────

async def test_revisions_on_publish_and_published_edits(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/finding-templates", json={"title": "Kerberoasting", "description": "v1"})
    tid = r.json()["id"]
    # Draft edits are not revisions.
    await client.put(f"/finding-templates/{tid}", json={"description": "v1 draft edit"})
    r = await client.get(f"/finding-templates/{tid}/revisions")
    assert r.json() == {"items": [], "total": 0}
    assert (await client.get(f"/finding-templates/{tid}/revisions/diff")).status_code == 404

    await client.post(f"/finding-templates/{tid}/approve")
    r = await client.put(f"/finding-templates/{tid}", json={"description": "v2", "default_severity": "HIGH"})
    assert r.status_code == 200, r.text
    # An edit that changes nothing, and unpublish + re-publish unchanged, add none.
    await client.put(f"/finding-templates/{tid}", json={"description": "v2"})
    await client.post(f"/finding-templates/{tid}/unpublish")
    await client.post(f"/finding-templates/{tid}/approve")

    r = await client.get(f"/finding-templates/{tid}/revisions")
    revs = r.json()["items"]
    assert [(x["revision"], x["event"]) for x in revs] == [(2, "edited"), (1, "published")]
    assert revs[0]["changed_fields"] == ["description", "default_severity"]
    assert revs[0]["created_by_username"]

    r = await client.get(f"/finding-templates/{tid}/revisions/diff")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["from_revision"]["revision"] == 1 and d["to_revision"]["revision"] == 2
    assert d["changes"] == [
        {"field": "description", "before": "v1 draft edit", "after": "v2"},
        {"field": "default_severity", "before": None, "after": "HIGH"},
    ]
    r = await client.get(f"/finding-templates/{tid}/revisions/diff", params={"to_revision": 1})
    assert r.json()["from_revision"] is None and {c["field"] for c in r.json()["changes"]} >= {"title", "description"}
    assert (await client.get(f"/finding-templates/{tid}/revisions/diff",
                             params={"from_revision": 9})).status_code == 404

    # Deleting the template deletes its revisions.
    await client.post(f"/finding-templates/{tid}/archive")
    assert (await client.delete(f"/finding-templates/{tid}")).status_code == 204
    left = (await db_session.execute(select(TemplateRevision).where(TemplateRevision.template_id == tid))).all()
    assert left == []


async def test_review_off_submit_publishes_a_revision(client, db_session, make_user, authenticate_as):
    from models.auth_settings import set_auth_setting
    author = await make_user()
    authenticate_as(author)
    await set_auth_setting(db_session, "TEMPLATE_REVIEW_REQUIRED_TESTCASE", "false", author.id)
    await db_session.flush()
    r = await client.post("/testcase-templates", json={"title": "LSASS dump", "category": "Credential Access",
                                                       "description": "d", "steps": "1"})
    tid = r.json()["id"]
    r = await client.post(f"/testcase-templates/{tid}/submit")
    assert r.status_code == 200 and r.json()["status"] == "PUBLISHED", r.text
    r = await client.get(f"/testcase-templates/{tid}/revisions")
    assert [x["event"] for x in r.json()["items"]] == ["published"]


async def test_runbook_revisions(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    tmpl = CaseTemplate(id=str(uuid.uuid4()), title="Phish", category="Initial Access", description="d",
                            status=TemplateStatus.PUBLISHED)
    child = CaseTemplate(id=str(uuid.uuid4()), title="Payload", category="Execution", description="d",
                             status=TemplateStatus.PUBLISHED)
    db_session.add_all([tmpl, child])
    await db_session.flush()
    r = await client.post("/runbooks", json={"name": "Initial access", "items": [
        {"template_id": tmpl.id, "temp_key": "a", "sort_order": 0}]})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert (await client.post(f"/runbooks/{rid}/approve")).status_code == 200
    r = await client.put(f"/runbooks/{rid}", json={"name": "Initial access", "items": [
        {"template_id": tmpl.id, "temp_key": "a", "sort_order": 0},
        {"template_id": child.id, "temp_key": "b", "parent_temp_key": "a", "sort_order": 0}]})
    assert r.status_code == 200, r.text
    r = await client.get(f"/runbooks/{rid}/revisions/diff")
    assert r.status_code == 200, r.text
    assert r.json()["changes"] == [{"field": "items", "before": "- Phish", "after": "- Phish\n  - Payload"}]


# ── changed since ────────────────────────────────────────────────────────

async def test_finding_shows_template_changed_since(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    tid = await _published_finding_template(client)
    r = await client.post("/findings", json={"engagement_id": eng.id, "title": "SMB signing", "description": "v1",
                                             "severity": "MEDIUM", "template_id": tid})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.json()["source_template_revision"] == 1

    r = await client.get(f"/findings/{fid}/template-drift")
    assert r.status_code == 200, r.text
    assert r.json() | {} == {**r.json(), "visible": True, "changed": False, "created_from_revision": 1,
                             "current_revision": 1, "template_title": "SMB signing"}

    await client.put(f"/finding-templates/{tid}", json={"mitigations": "Require signing"})
    r = await client.get(f"/findings/{fid}/template-drift")
    assert r.json()["changed"] is True and r.json()["current_revision"] == 2
    assert r.json()["changed_fields"] == ["mitigations"]

    # A finding with no template, and one from before revisions existed.
    plain = await _make_finding(db_session, eng)
    assert (await client.get(f"/findings/{plain.id}/template-drift")).json()["template_id"] is None
    legacy = await _make_finding(db_session, eng, source_template_id=tid)
    legacy.created_at = datetime.utcnow() - timedelta(days=30)
    await db_session.flush()
    r = await client.get(f"/findings/{legacy.id}/template-drift")
    assert r.json()["changed"] is True and r.json()["created_from_revision"] is None

    # Someone without finding_view on the engagement gets a 403.
    authenticate_as(await make_user())
    assert (await client.get(f"/findings/{fid}/template-drift")).status_code == 403


async def test_testcase_from_template_records_it(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    r = await client.post("/testcase-templates", json={"title": "DCSync", "category": "Credential Access",
                                                       "description": "d"})
    tid = r.json()["id"]
    await client.post(f"/testcase-templates/{tid}/approve")
    r = await client.post("/testcases", json={"engagement_id": eng.id, "title": "DCSync",
                                              "category": "Credential Access", "description": "d",
                                              "template_id": tid})
    assert r.status_code == 201, r.text
    tc = r.json()
    assert (tc["source_template_id"], tc["source_template_revision"]) == (tid, 1)
    r = await client.post("/testcases", json={"engagement_id": eng.id, "title": "x", "category": "c",
                                              "description": "d", "template_id": str(uuid.uuid4())})
    assert r.status_code == 400

    r = await client.get(f"/testcase-templates/{tid}/usage")
    assert r.json()["total"] == 1 and r.json()["items"][0]["kind"] == "testcase"

    await client.put(f"/testcase-templates/{tid}", json={"steps": "1. secretsdump"})
    r = await client.get(f"/testcases/{tc['id']}/template-drift")
    assert r.json()["changed"] is True and r.json()["changed_fields"] == ["steps"]


# ── applied on the edit page ─────────────────────────────────────────────

async def test_template_applied_on_edit_links_the_finding(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    eng = await _make_engagement(db_session)
    tid = await _published_finding_template(client)
    await client.put(f"/finding-templates/{tid}", json={"mitigations": "Require signing"})  # revision 2
    plain = await _make_finding(db_session, eng, title="Hand-written")
    await db_session.commit()

    r = await client.put(f"/findings/{plain.id}", json={"title": "SMB signing", "template_id": tid})
    assert r.status_code == 200, r.text
    assert (r.json()["source_template_id"], r.json()["source_template_revision"]) == (tid, 2)
    r = await client.get(f"/finding-templates/{tid}/usage")
    assert plain.id in {i["id"] for i in r.json()["items"]}
    r = await client.get(f"/findings/{plain.id}/template-drift")
    assert r.json()["changed"] is False and r.json()["created_from_revision"] == 2

    # Saving without template_id keeps the link; an unknown / unseen template is a 400.
    r = await client.put(f"/findings/{plain.id}", json={"title": "SMB signing (edited)"})
    assert r.json()["source_template_id"] == tid
    r = await client.put(f"/findings/{plain.id}", json={"template_id": str(uuid.uuid4())})
    assert r.status_code == 400
    r = await client.post("/finding-templates", json={"title": "Admin draft", "description": "d"})
    draft = r.json()["id"]
    op = await make_user()
    await _assign(db_session, op, eng, await _make_engagement_role(
        db_session, [Permission.FINDING_VIEW.value, "finding_edit_any"]))
    await db_session.commit()
    authenticate_as(op)
    r = await client.put(f"/findings/{plain.id}", json={"template_id": draft})
    assert r.status_code == 400, r.text


# ── runbook "where used" ─────────────────────────────────────────────────

async def test_runbook_usage_scoped_grouped_and_revision_marked(client, db_session, make_user, authenticate_as):
    from models.testcase import TestCase
    admin = await make_user(role="admin")
    authenticate_as(admin)
    tmpl = CaseTemplate(id=str(uuid.uuid4()), title="Kerberoast", category="Credential Access", description="d",
                        status=TemplateStatus.PUBLISHED)
    db_session.add(tmpl)
    await db_session.flush()
    r = await client.post("/runbooks", json={"name": "AD sweep", "items": [
        {"template_id": tmpl.id, "temp_key": "a", "sort_order": 0}]})
    rid = r.json()["id"]
    assert (await client.post(f"/runbooks/{rid}/approve")).status_code == 200
    b_eng, a_eng = await _make_engagement(db_session, name="Bravo"), await _make_engagement(db_session, name="Alpha")
    await db_session.commit()
    for eng in (b_eng, a_eng):
        r = await client.post(f"/runbooks/{rid}/apply/{eng.id}")
        assert r.status_code == 204, r.text
    # An older application: made before revision 1 existed.
    old = TestCase(id=str(uuid.uuid4()), engagement_id=b_eng.id, title="Old kerberoast", category="c",
                   description="d", source_runbook_id=rid)
    db_session.add(old)
    await db_session.flush()
    old.created_at = datetime.utcnow() - timedelta(days=30)
    await db_session.commit()

    r = await client.get(f"/runbooks/{rid}/usage")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert r.json()["total"] == 3
    assert [i["engagement_name"] for i in items] == ["Alpha", "Bravo", "Bravo"]
    assert all(i["kind"] == "testcase" for i in items)
    by_id = {i["id"]: i for i in items}
    assert by_id[old.id]["source_template_revision"] is None
    assert {i["source_template_revision"] for i in items if i["id"] != old.id} == {1}
    assert (await client.get(f"/runbooks/{rid}/usage", params={"sort_by": "title"})).status_code == 200
    assert (await client.get(f"/runbooks/{rid}/usage", params={"sort_by": "nope"})).status_code == 422
    assert (await client.get(f"/runbooks/{rid}/usage", params={"q": "Old"})).json()["total"] == 1

    # Scoped: only engagements where the caller holds testcase_view.
    op = await make_user()
    await _assign(db_session, op, a_eng, await _make_engagement_role(db_session, [Permission.TESTCASE_VIEW.value]))
    await _assign(db_session, op, b_eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await db_session.commit()
    authenticate_as(op)
    r = await client.get(f"/runbooks/{rid}/usage")
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1 and r.headers["X-Total-Count"] == "1"
    assert {i["engagement_id"] for i in r.json()["items"]} == {a_eng.id}

    # A runbook the caller can't see is a 404.
    authenticate_as(admin)
    r = await client.post("/runbooks", json={"name": "Admin draft", "items": []})
    draft = r.json()["id"]
    authenticate_as(op)
    assert (await client.get(f"/runbooks/{draft}/usage")).status_code == 404
