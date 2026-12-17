"""Tag usage counts (GET /tags?with_usage=true, scoped to what the caller
can see), merging one tag into another, the case-insensitive duplicate
refusal and the activity log on tag writes."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from models.associations import EngagementTag, FindingTag, TestCaseTag as TcTag
from models.engagement import EngagementStatus
from models.finding import Tag
from models.permission import Permission
from tests.factories import (_assign, _grant, _make_engagement, _make_engagement_role, _make_finding,
                             _make_testcase)


def _uniq(prefix: str = "t") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


async def _tag(db, name=None, entity_type="finding") -> Tag:
    t = Tag(id=str(uuid.uuid4()), name=name or _uniq(), entity_type=entity_type)
    db.add(t)
    await db.flush()
    return t


async def _usage(client, tag: Tag) -> dict:
    r = await client.get("/tags", params={"with_usage": "true", "q": tag.name})
    assert r.status_code == 200, r.text
    row = next(i for i in r.json()["items"] if i["id"] == tag.id)
    return row["usage"]


async def _actions(db, resource_id) -> set[str]:
    from models.discussion import ActivityLog
    rows = await db.execute(select(ActivityLog.action, ActivityLog.resource_type)
                            .where(ActivityLog.resource_id == resource_id))
    return {(a, t) for a, t in rows.all()}


async def test_usage_is_absent_unless_asked(client, db_session, make_user, authenticate_as):
    tag = await _tag(db_session)
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))
    r = await client.get("/tags", params={"q": tag.name})
    assert r.status_code == 200
    assert next(i for i in r.json()["items"] if i["id"] == tag.id)["usage"] is None


async def test_usage_counts_are_scoped_to_visible_engagements(client, db_session, make_user, authenticate_as):
    tag = await _tag(db_session)
    seen = await _make_engagement(db_session)
    hidden = await _make_engagement(db_session)
    proposed = await _make_engagement(db_session, status=EngagementStatus.PROPOSED)
    for eng in (seen, hidden):
        for _ in range(2):
            f = await _make_finding(db_session, eng)
            db_session.add(FindingTag(finding_id=f.id, tag_id=tag.id))
        tc = await _make_testcase(db_session, eng.id)
        db_session.add(TcTag(testcase_id=tc.id, tag_id=tag.id))
    for eng in (seen, hidden, proposed):
        db_session.add(EngagementTag(engagement_id=eng.id, tag_id=tag.id))

    op = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [Permission.FINDING_VIEW.value, Permission.TESTCASE_VIEW.value])
    await _assign(db_session, op, seen, role)
    admin = await make_user(role="admin")
    await db_session.commit()

    authenticate_as(admin)
    assert await _usage(client, tag) == {"findings": 4, "testcases": 2, "engagements": 3, "total": 9}

    # The operator sees only their engagement's records: nothing of the
    # hidden engagement's (or the unassigned proposed one) leaks in a total.
    authenticate_as(op)
    assert await _usage(client, tag) == {"findings": 2, "testcases": 1, "engagements": 1, "total": 4}


async def test_usage_follows_the_view_permission_not_the_assignment(client, db_session, make_user,
                                                                   authenticate_as):
    tag = await _tag(db_session)
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    db_session.add(FindingTag(finding_id=f.id, tag_id=tag.id))
    op = await make_user(role="operator")
    # Assigned, but the role can't view findings: the finding isn't counted.
    await _assign(db_session, op, eng, await _make_engagement_role(db_session, [Permission.TESTCASE_VIEW.value]))
    await db_session.commit()
    authenticate_as(op)
    assert (await _usage(client, tag))["findings"] == 0


async def test_merge_moves_dedupes_and_deletes_the_source(client, db_session, make_user, authenticate_as):
    src, dst = await _tag(db_session), await _tag(db_session)
    eng = await _make_engagement(db_session)
    both = await _make_finding(db_session, eng)
    only_src = await _make_finding(db_session, eng)
    tc = await _make_testcase(db_session, eng.id)
    db_session.add_all([
        FindingTag(finding_id=both.id, tag_id=src.id), FindingTag(finding_id=both.id, tag_id=dst.id),
        FindingTag(finding_id=only_src.id, tag_id=src.id),
        TcTag(testcase_id=tc.id, tag_id=src.id),
        EngagementTag(engagement_id=eng.id, tag_id=src.id),
    ])
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)

    r = await client.post(f"/tags/{src.id}/merge", json={"into_tag_id": dst.id})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == dst.id

    ids = dict(src=src.id, dst=dst.id, both=both.id, only=only_src.id, tc=tc.id, eng=eng.id)
    db_session.expire_all()
    assert (await db_session.execute(select(Tag).where(Tag.id == ids["src"]))).scalar_one_or_none() is None
    ft = set((await db_session.execute(select(FindingTag.finding_id, FindingTag.tag_id)
                                       .where(FindingTag.finding_id.in_([ids["both"], ids["only"]])))).all())
    assert ft == {(ids["both"], ids["dst"]), (ids["only"], ids["dst"])}
    assert (await db_session.execute(select(TcTag.tag_id).where(TcTag.testcase_id == ids["tc"]))
            ).scalars().all() == [ids["dst"]]
    assert (await db_session.execute(select(EngagementTag.tag_id).where(EngagementTag.engagement_id == ids["eng"]))
            ).scalars().all() == [ids["dst"]]
    assert ("merged_tag", "tag") in await _actions(db_session, ids["dst"])


async def test_merge_repoints_automation_rules(client, db_session, make_user, authenticate_as):
    """D10: rules that add the merged tag, or test for it by name, use the
    target after the merge (in the same transaction); others are untouched."""
    from models.automation import AutomationRule
    src, dst = await _tag(db_session), await _tag(db_session)
    other = await _tag(db_session)
    tc_src = await _tag(db_session, name=src.name, entity_type="testcase")  # same name, other kind
    adder = AutomationRule(
        id=str(uuid.uuid4()), name="adder", trigger_type="created_finding",
        conditions=[{"field": "tags", "operator": "has_any", "value": f"{src.name.upper()}, {other.name}"}],
        actions=[{"type": "add_tags", "tag_ids": [src.id, dst.id, other.id]},
                 {"type": "notify_role", "role": "admin"}],
    )
    as_list = AutomationRule(
        id=str(uuid.uuid4()), name="list value", trigger_type="updated_finding",
        conditions=[{"field": "tags", "operator": "has_all", "value": [src.name, dst.name]},
                    {"field": "severity", "operator": "equals", "value": src.name}],
        actions=[],
    )
    testcase_rule = AutomationRule(
        id=str(uuid.uuid4()), name="testcase rule", trigger_type="created_testcase",
        conditions=[{"field": "tags", "operator": "has_any", "value": src.name}],
        actions=[{"type": "add_tags", "tag_ids": [tc_src.id]}],
    )
    db_session.add_all([adder, as_list, testcase_rule])
    admin = await make_user(role="admin")
    await db_session.commit()
    ids = dict(adder=adder.id, as_list=as_list.id, tc=testcase_rule.id, src=src.id, dst=dst.id,
               other=other.id, tc_src=tc_src.id, src_name=src.name, dst_name=dst.name, other_name=other.name)
    authenticate_as(admin)

    r = await client.post(f"/tags/{ids['src']}/merge", json={"into_tag_id": ids["dst"]})
    assert r.status_code == 200, r.text

    db_session.expire_all()
    rules = {r.id: r for r in (await db_session.execute(select(AutomationRule).where(
        AutomationRule.id.in_([ids["adder"], ids["as_list"], ids["tc"]])))).scalars()}
    a = rules[ids["adder"]]
    assert a.actions[0]["tag_ids"] == [ids["dst"], ids["other"]]  # once each, order kept
    assert a.actions[1] == {"type": "notify_role", "role": "admin"}
    assert a.conditions[0]["value"] == f"{ids['dst_name']}, {ids['other_name']}"
    b = rules[ids["as_list"]]
    assert b.conditions[0]["value"] == [ids["dst_name"]]
    assert b.conditions[1]["value"] == ids["src_name"]  # not a tags condition
    # A test case rule reads test case tags: the finding tag merge leaves it alone.
    c = rules[ids["tc"]]
    assert c.conditions[0]["value"] == ids["src_name"] and c.actions[0]["tag_ids"] == [ids["tc_src"]]
    r = (await db_session.execute(select(Tag).where(Tag.id == ids["dst"]))).scalar_one()
    from models.discussion import ActivityLog
    details = (await db_session.execute(select(ActivityLog.details).where(
        ActivityLog.resource_id == ids["dst"], ActivityLog.action == "merged_tag"))).scalars().all()
    assert any("2 automation rule(s)" in d for d in details)


async def test_merge_reaches_records_the_merger_cannot_see(client, db_session, make_user, authenticate_as):
    src, dst = await _tag(db_session), await _tag(db_session)
    hidden = await _make_engagement(db_session)
    f = await _make_finding(db_session, hidden)
    db_session.add(FindingTag(finding_id=f.id, tag_id=src.id))
    manager = await make_user(role="operator")
    await _grant(db_session, manager, Permission.MANAGE_TAGS.value)
    await db_session.commit()
    authenticate_as(manager)
    fid, dst_id = f.id, dst.id
    assert (await client.post(f"/tags/{src.id}/merge", json={"into_tag_id": dst_id})).status_code == 200
    db_session.expire_all()
    assert (await db_session.execute(select(FindingTag.tag_id).where(FindingTag.finding_id == fid))
            ).scalars().all() == [dst_id]


async def test_merge_needs_manage_tags(client, db_session, make_user, authenticate_as):
    src, dst = await _tag(db_session), await _tag(db_session)
    await db_session.commit()
    src_id, dst_id = src.id, dst.id
    for role in ("operator", "read_only_admin", "team_lead"):
        authenticate_as(await make_user(role=role))
        r = await client.post(f"/tags/{src_id}/merge", json={"into_tag_id": dst_id})
        assert r.status_code == 403, (role, r.text)
    db_session.expire_all()
    assert (await db_session.execute(select(Tag).where(Tag.id == src_id))).scalar_one_or_none() is not None


async def test_merge_refusals(client, db_session, make_user, authenticate_as):
    finding_tag = await _tag(db_session)
    engagement_tag = await _tag(db_session, entity_type="engagement")
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))
    url = f"/tags/{finding_tag.id}/merge"
    assert (await client.post(url, json={"into_tag_id": finding_tag.id})).status_code == 422
    assert (await client.post(url, json={"into_tag_id": engagement_tag.id})).status_code == 422
    assert (await client.post(url, json={"into_tag_id": str(uuid.uuid4())})).status_code == 404
    assert (await client.post(f"/tags/{uuid.uuid4()}/merge",
                              json={"into_tag_id": finding_tag.id})).status_code == 404


async def test_case_insensitive_duplicates_refused(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    base = f"SQL Injection {uuid.uuid4().hex[:6]}"
    r = await client.post("/tags", json={"name": base, "entity_type": "finding"})
    assert r.status_code == 201, r.text
    first = r.json()["id"]

    for variant in (base.lower(), base.upper(), base.replace(" ", "-"), f"  {base}  ".replace(" ", "_")):
        r = await client.post("/tags", json={"name": variant, "entity_type": "finding"})
        assert r.status_code == 409, (variant, r.text)
        assert base in r.json()["detail"]

    # Another scope may reuse the name.
    assert (await client.post("/tags", json={"name": base.lower(), "entity_type": "testcase"})).status_code == 201

    # Renaming onto another tag is refused; recasing a tag itself is fine.
    other = (await client.post("/tags", json={"name": _uniq("other"), "entity_type": "finding"})).json()["id"]
    assert (await client.put(f"/tags/{other}", json={"name": base.lower()})).status_code == 409
    assert (await client.put(f"/tags/{first}", json={"name": base.upper()})).status_code == 200


async def test_tag_writes_are_logged(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/tags", json={"name": _uniq(), "color": "#ff0000", "entity_type": "finding"})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert (await client.put(f"/tags/{tid}", json={"name": _uniq("renamed")})).status_code == 200
    assert (await client.delete(f"/tags/{tid}")).status_code == 204
    assert {("created_tag", "tag"), ("updated_tag", "tag"), ("deleted_tag", "tag")} <= await _actions(db_session, tid)
