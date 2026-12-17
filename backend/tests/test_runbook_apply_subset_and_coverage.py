"""Runbook apply upgrades (subset of items, under an existing test case,
runbook provenance on the test case) and the template library's ATT&CK
coverage endpoint."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from models.finding_template import FindingTemplate
from models.permission import Permission
from models.runbook import Runbook, RunbookItem
from models.template_status import TemplateStatus
from models.testcase import TestCase
from models.testcase_template import TestCaseTemplate
from tests.factories import _assign, _make_engagement, _make_engagement_role


async def _runbook(db, owner):
    """A published runbook: A -> B -> C, plus a second root D."""
    rb = Runbook(id=str(uuid.uuid4()), name=f"rb-{uuid.uuid4().hex[:6]}", status=TemplateStatus.PUBLISHED,
                 created_by=owner.id)
    db.add(rb)
    tpls = {}
    for key in "ABCD":
        tpls[key] = TestCaseTemplate(id=str(uuid.uuid4()), title=f"T{key}", category="Recon", description="d",
                                     status=TemplateStatus.PUBLISHED, created_by=owner.id)
        db.add(tpls[key])
    await db.flush()
    items = {}
    parents = {"A": None, "B": "A", "C": "B", "D": None}
    for i, key in enumerate("ABCD"):
        items[key] = RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=tpls[key].id,
                                 parent_id=items[parents[key]].id if parents[key] else None, sort_order=i)
        db.add(items[key])
        await db.flush()
    return rb, items


async def _created(db, eng):
    rows = (await db.execute(
        select(TestCase).where(TestCase.engagement_id == eng.id).execution_options(populate_existing=True)
    )).scalars().all()
    return {tc.title: tc for tc in rows}


async def test_subset_apply_creates_only_chosen_items_and_moves_children_up(
        client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    rb, items = await _runbook(db_session, admin)
    eng = await _make_engagement(db_session)
    await db_session.commit()
    authenticate_as(admin)

    # C's ancestors (A, B) left out: C lands at the top level, like D.
    r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}",
                          json={"item_ids": [items["C"].id, items["D"].id]})
    assert r.status_code == 204, r.text
    made = await _created(db_session, eng)
    assert set(made) == {"TC", "TD"}
    assert made["TC"].parent_id is None and made["TD"].parent_id is None
    assert made["TC"].source_runbook_id == rb.id
    assert made["TC"].source_runbook_item_id == items["C"].id

    # A and C chosen, B skipped: C nests under A (its nearest chosen ancestor).
    eng2 = await _make_engagement(db_session)
    await db_session.commit()
    r = await client.post(f"/runbooks/{rb.id}/apply/{eng2.id}",
                          json={"item_ids": [items["A"].id, items["C"].id]})
    assert r.status_code == 204, r.text
    made = await _created(db_session, eng2)
    assert set(made) == {"TA", "TC"}
    assert made["TC"].parent_id == made["TA"].id

    # An empty choice or an item from elsewhere is refused.
    assert (await client.post(f"/runbooks/{rb.id}/apply/{eng2.id}", json={"item_ids": []})).status_code == 400
    r = await client.post(f"/runbooks/{rb.id}/apply/{eng2.id}", json={"item_ids": [str(uuid.uuid4())]})
    assert r.status_code == 400
    assert len(await _created(db_session, eng2)) == 2


async def test_subset_apply_ignores_unpublished_templates_it_leaves_out(
        client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    rb, items = await _runbook(db_session, admin)
    rb.status = TemplateStatus.DRAFT  # live templates, not frozen copies
    d_tpl = await db_session.get(TestCaseTemplate, items["D"].template_id)
    d_tpl.status = TemplateStatus.DRAFT
    eng = await _make_engagement(db_session)
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.post(f"/runbooks/{rb.id}/apply/{eng.id}")).status_code == 409
    r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}", json={"item_ids": [items["A"].id]})
    assert r.status_code == 204, r.text
    assert set(await _created(db_session, eng)) == {"TA"}


async def test_apply_under_existing_testcase_same_engagement_only(
        client, db_session, make_user, authenticate_as):
    owner = await make_user(role="admin")
    rb, items = await _runbook(db_session, owner)
    eng = await _make_engagement(db_session)
    other = await _make_engagement(db_session)
    role = await _make_engagement_role(db_session, [Permission.TESTCASE_CREATE.value, Permission.TESTCASE_VIEW.value])
    op = await make_user(role="operator")
    await _assign(db_session, op, eng, role)
    await _assign(db_session, op, other, role)
    parent = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="Phase 1", category="Recon",
                      description="d", created_by=op.id)
    foreign = TestCase(id=str(uuid.uuid4()), engagement_id=other.id, title="Other", category="Recon",
                       description="d", created_by=op.id)
    db_session.add_all([parent, foreign])
    await db_session.commit()
    authenticate_as(op)

    # A parent in another engagement (even one the caller can write) is refused.
    r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}", json={"parent_testcase_id": foreign.id})
    assert r.status_code == 400
    assert set(await _created(db_session, eng)) == {"Phase 1"}

    r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}",
                          json={"parent_testcase_id": parent.id, "item_ids": [items["A"].id, items["D"].id]})
    assert r.status_code == 204, r.text
    made = await _created(db_session, eng)
    assert made["TA"].parent_id == parent.id and made["TD"].parent_id == parent.id

    # No test-case create permission on the engagement: refused.
    outsider = await make_user(role="operator")
    authenticate_as(outsider)
    r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}", json={"parent_testcase_id": parent.id})
    assert r.status_code in (403, 404)


async def test_runbook_provenance_shown_filtered_and_nulled_on_delete(
        client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    rb, items = await _runbook(db_session, admin)
    eng = await _make_engagement(db_session)
    manual = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="Manual", category="Recon",
                      description="d", created_by=admin.id)
    db_session.add(manual)
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.post(f"/runbooks/{rb.id}/apply/{eng.id}",
                              json={"item_ids": [items["D"].id]})).status_code == 204
    tc = (await _created(db_session, eng))["TD"]

    body = (await client.get(f"/testcases/{tc.id}")).json()
    assert body["source_runbook_id"] == rb.id
    assert body["source_runbook_item_id"] == items["D"].id
    assert body["source_runbook_name"] == rb.name

    listed = (await client.get("/testcases", params={"engagement_id": eng.id, "source_runbook": rb.id})).json()
    assert [x["id"] for x in listed["items"]] == [tc.id]
    assert listed["items"][0]["source_runbook_name"] == rb.name
    everything = (await client.get("/testcases", params={"engagement_id": eng.id})).json()
    assert {x["id"] for x in everything["items"]} == {tc.id, manual.id}

    assert (await client.delete(f"/runbooks/{rb.id}")).status_code == 204
    tc_id = tc.id
    db_session.expire(tc)  # the database nulled it; a request's own session reads it fresh
    body = (await client.get(f"/testcases/{tc_id}")).json()
    assert body["source_runbook_id"] is None
    assert body["source_runbook_item_id"] is None
    assert body["source_runbook_name"] is None


async def test_template_attack_coverage_counts_only_visible_templates(
        client, db_session, make_user, authenticate_as):
    me = await make_user(role="operator")
    other = await make_user(role="operator")

    def tct(owner, status, techniques, title):
        return TestCaseTemplate(id=str(uuid.uuid4()), title=title, category="Recon", description="d",
                                status=status, created_by=owner.id, attack_technique_ids=techniques)

    db_session.add_all([
        tct(other, TemplateStatus.PUBLISHED, ["T1059", "T1059.001", "T1059"], "pub"),
        tct(me, TemplateStatus.DRAFT, ["T1003"], "my draft"),
        tct(other, TemplateStatus.DRAFT, ["T1110"], "their draft"),
        tct(other, TemplateStatus.SUBMITTED, ["T1110"], "their submission"),
        tct(other, TemplateStatus.ARCHIVED, ["T1566"], "archived"),
        tct(other, TemplateStatus.PUBLISHED, [], "unmapped"),
        FindingTemplate(id=str(uuid.uuid4()), title="ft", description="d", status=TemplateStatus.PUBLISHED,
                        created_by=other.id, attack_technique_ids=["T1059"]),
    ])
    await db_session.commit()

    authenticate_as(me)
    r = await client.get("/template-library/attack-coverage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["techniques"]) == {"T1059", "T1059.001", "T1003"}
    t1059 = body["techniques"]["T1059"]
    assert [t["title"] for t in t1059["testcase_templates"]] == ["pub"]
    assert [t["title"] for t in t1059["finding_templates"]] == ["ft"]
    assert body["techniques"]["T1003"]["testcase_templates"][0]["status"] == "DRAFT"
    assert (body["testcase_templates_total"], body["testcase_templates_mapped"]) == (3, 2)
    assert (body["finding_templates_total"], body["finding_templates_mapped"]) == (1, 1)

    # A reviewer of test case templates also sees submissions (not others' drafts).
    authenticate_as(await make_user(role="admin"))
    body = (await client.get("/template-library/attack-coverage")).json()
    assert [t["title"] for t in body["techniques"]["T1110"]["testcase_templates"]] == ["their submission"]
    assert "T1003" not in body["techniques"] and "T1566" not in body["techniques"]


async def test_apply_runs_a_bounded_number_of_statements(client, db_session, make_user, authenticate_as):
    """Applying a runbook used to look up each step's template revision and
    bump each template's usage count one statement at a time (N+1)."""
    from sqlalchemy import event
    from models.template_revision import TemplateRevision
    admin = await make_user(role="admin")
    engine = db_session.bind.sync_engine

    async def statements_for(n):
        rb = Runbook(id=str(uuid.uuid4()), name=f"rb-{uuid.uuid4().hex[:6]}", status=TemplateStatus.PUBLISHED,
                     created_by=admin.id)
        db_session.add(rb)
        for i in range(n):
            t = TestCaseTemplate(id=str(uuid.uuid4()), title=f"T{i}", category="Recon", description="d",
                                 status=TemplateStatus.PUBLISHED, created_by=admin.id)
            db_session.add(t)
            await db_session.flush()
            db_session.add(TemplateRevision(template_type="testcase", template_id=t.id, revision=1, event="published",
                                            snapshot={}, changed_fields=[]))
            db_session.add(RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=t.id, sort_order=i))
        eng = await _make_engagement(db_session)
        await db_session.commit()
        authenticate_as(admin)
        seen = []

        def on(conn, cursor, statement, *a):
            if not statement.lstrip().upper().startswith(("SAVEPOINT", "RELEASE", "ROLLBACK")):
                seen.append(statement)
        event.listen(engine, "before_cursor_execute", on)
        try:
            r = await client.post(f"/runbooks/{rb.id}/apply/{eng.id}")
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert r.status_code == 204, r.text
        made = (await db_session.execute(select(TestCase).where(TestCase.engagement_id == eng.id))).scalars().all()
        assert len(made) == n and all(tc.source_template_revision == 1 for tc in made)
        usage = (await db_session.execute(select(TestCaseTemplate.usage_count).where(
            TestCaseTemplate.title == "T0", TestCaseTemplate.id.in_([tc.source_template_id for tc in made]))
        )).scalars().all()
        assert usage == [1]
        return len([s for s in seen if "template_revisions" in s or "usage_count" in s])

    assert await statements_for(3) == await statements_for(12)
