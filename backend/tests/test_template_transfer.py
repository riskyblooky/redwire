"""Template-library import / export (docs/template-import-export.md):
round trip, preview classification, keep / replace, draft vs publish on
import, permission gates, caps and validation, runbook step resolution and
the single-transaction apply."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from models.discussion import ActivityLog
from models.finding_template import FindingTemplate
from models.runbook import Runbook, RunbookItem
from models.template_status import TemplateStatus
from models.testcase_template import TestCaseTemplate
from tests.factories import _grant


def _ft(title, **kw):
    return {"title": title, "category": "Web", "description": f"{title} description",
            "impact": None, "mitigations": None, "references": None, "attack_technique_ids": [], **kw}


def _tc(title, **kw):
    return {"title": title, "category": "Recon", "description": f"{title} d", "steps": None,
            "expected_result": None, "attack_technique_ids": [], **kw}


def _doc(type_, **arrays):
    return {"kind": "redwire-template-export", "version": 1, "type": type_, **arrays}


async def _user(make_user, db, *perms, role="operator"):
    u = await make_user(role=role)
    await _grant(db, u, "template_view", *perms)
    return u


def _row(model, owner, status=TemplateStatus.PUBLISHED, **kw):
    if model is FindingTemplate:
        base = dict(title=f"ft-{uuid.uuid4().hex[:6]}", category="Web", description="d")
    else:
        base = dict(title=f"tc-{uuid.uuid4().hex[:6]}", category="Recon", description="d")
    base.update(kw)
    return model(id=str(uuid.uuid4()), status=status, created_by=owner.id if owner else None, **base)


async def _review(db, lib, on):
    from models.auth_settings import set_auth_setting
    await set_auth_setting(db, f"TEMPLATE_REVIEW_REQUIRED_{lib.upper()}", "true" if on else "false", None)
    await db.flush()


async def _items(db, runbook_id):
    rb = (await db.execute(select(Runbook).where(Runbook.id == runbook_id).options(
        selectinload(Runbook.items).selectinload(RunbookItem.template)))).scalar_one()
    return rb, rb.items


# ── Export ────────────────────────────────────────────────────────────────

async def test_export_round_trip_finding(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    t = _row(FindingTemplate, alice, title="SQL Injection", impact="bad", attack_technique_ids=["T1190"])
    db_session.add(t)
    await db_session.flush()
    authenticate_as(alice)
    r = await client.post("/template-transfer/export", json={"type": "finding", "ids": [t.id]})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["kind"] == "redwire-template-export" and doc["version"] == 1 and doc["type"] == "finding"
    [ft] = doc["finding_templates"]
    assert ft["title"] == "SQL Injection" and ft["attack_technique_ids"] == ["T1190"]
    assert not {"id", "status", "created_by", "usage_count"} & set(ft)

    # The same document imports back as identical.
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    assert [i["action"] for i in p["items"]] == ["identical"]

    # On a library without it, it's new and lands as the importer's draft.
    await db_session.delete(t)
    await db_session.flush()
    r = await client.post("/template-transfer/import", json={"document": doc})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1 and r.json()["status"] == "DRAFT"
    row = (await db_session.execute(select(FindingTemplate).where(FindingTemplate.title == "SQL Injection"))).scalar_one()
    assert row.status == TemplateStatus.DRAFT and row.created_by == alice.id and row.impact == "bad"
    assert row.id != t.id


async def test_export_follows_filters_and_hides_others_drafts(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    bob = await make_user()
    db_session.add_all([
        _row(FindingTemplate, bob, title="Pub web", category="Web"),
        _row(FindingTemplate, bob, title="Pub net", category="Network"),
        _row(FindingTemplate, alice, TemplateStatus.DRAFT, title="Alice draft", category="Web"),
        _row(FindingTemplate, bob, TemplateStatus.DRAFT, title="Bob draft", category="Web"),
        _row(FindingTemplate, bob, TemplateStatus.SUBMITTED, title="Bob submitted", category="Web"),
    ])
    hidden = _row(FindingTemplate, bob, TemplateStatus.DRAFT, title="Bob secret")
    db_session.add(hidden)
    await db_session.flush()
    authenticate_as(alice)

    titles = lambda r: sorted(t["title"] for t in r.json()["finding_templates"])  # noqa: E731
    r = await client.post("/template-transfer/export", json={"type": "finding", "category": ["Web"]})
    assert titles(r) == ["Alice draft", "Pub web"]
    r = await client.post("/template-transfer/export", json={"type": "finding", "q": "net"})
    assert titles(r) == ["Pub net"]
    r = await client.post("/template-transfer/export", json={"type": "finding", "mine": True})
    assert titles(r) == ["Alice draft"]
    # A selected id the caller can't read is silently left out.
    r = await client.post("/template-transfer/export", json={"type": "finding", "ids": [hidden.id]})
    assert titles(r) == []

    # A reviewer of the library also gets submissions.
    curator = await _user(make_user, db_session, "manage_finding_templates")
    authenticate_as(curator)
    r = await client.post("/template-transfer/export", json={"type": "finding", "category": ["Web"]})
    assert titles(r) == ["Bob submitted", "Pub web"]


async def test_export_follows_never_used_and_stale(client, db_session, make_user, authenticate_as):
    """The filtered-list export honours "Never used" and "Not updated in 12
    months", as the library list does."""
    from datetime import datetime, timedelta
    alice = await _user(make_user, db_session)
    old = datetime.utcnow() - timedelta(days=400)
    db_session.add_all([
        _row(FindingTemplate, alice, title="Fresh unused"),
        _row(FindingTemplate, alice, title="Fresh used", usage_count=3),
        _row(FindingTemplate, alice, title="Old unused", updated_at=old),
        _row(FindingTemplate, alice, title="Old used", usage_count=1, updated_at=old),
        _row(TestCaseTemplate, alice, title="TC old", updated_at=old),
        _row(TestCaseTemplate, alice, title="TC fresh"),
    ])
    await db_session.flush()
    authenticate_as(alice)

    def titles(body, key="finding_templates"):
        return sorted(t["title"] for t in body[key])

    r = await client.post("/template-transfer/export", json={"type": "finding", "unused": True})
    assert titles(r.json()) == ["Fresh unused", "Old unused"]
    r = await client.post("/template-transfer/export", json={"type": "finding", "stale": True})
    assert titles(r.json()) == ["Old unused", "Old used"]
    r = await client.post("/template-transfer/export", json={"type": "finding", "unused": True, "stale": True})
    assert titles(r.json()) == ["Old unused"]
    r = await client.post("/template-transfer/export", json={"type": "testcase", "stale": True})
    assert titles(r.json(), "testcase_templates") == ["TC old"]


async def test_runbook_export_embeds_testcases_and_drops_unreadable_steps(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    bob = await make_user()
    scan = _row(TestCaseTemplate, bob, title="Port scan", attack_technique_ids=["T1046"])
    enum = _row(TestCaseTemplate, bob, title="Service enum")
    secret = _row(TestCaseTemplate, bob, TemplateStatus.DRAFT, title="Bob secret step")
    rb = Runbook(id=str(uuid.uuid4()), name="Recon", runbook_type="external", status=TemplateStatus.DRAFT, created_by=alice.id)
    db_session.add_all([scan, enum, secret, rb])
    await db_session.flush()
    root = RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=scan.id, sort_order=0)
    hid = RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=secret.id, parent_id=root.id, sort_order=0)
    child = RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=enum.id, parent_id=hid.id, sort_order=0)
    db_session.add_all([root, hid, child])
    await db_session.flush()

    authenticate_as(alice)
    doc = (await client.post("/template-transfer/export", json={"type": "runbook", "ids": [rb.id]})).json()
    [r] = doc["runbooks"]
    assert r["name"] == "Recon" and r["runbook_type"] == "external"
    # The unreadable step is gone; its child moved up under its parent.
    assert r["items"] == [{"template_title": "Port scan", "sort_order": 0, "children": [
        {"template_title": "Service enum", "sort_order": 0, "children": []}]}]
    assert sorted(t["title"] for t in doc["testcase_templates"]) == ["Port scan", "Service enum"]
    assert "Bob secret step" not in json.dumps(doc)


async def test_export_always_imports(client, db_session, make_user, authenticate_as):
    """Rows sharing a title are numbered (the published one keeps the plain
    name), an empty test case category exports as General, each change is
    listed in export_warnings, and the file previews and imports whole."""
    alice = await _user(make_user, db_session)
    draft = _row(FindingTemplate, alice, TemplateStatus.DRAFT, title="Same")
    pub = _row(FindingTemplate, alice, title="same ")
    db_session.add_all([draft, pub])
    await db_session.flush()
    authenticate_as(alice)
    doc = (await client.post("/template-transfer/export", json={"type": "finding", "ids": [draft.id, pub.id]})).json()
    titles = [t["title"] for t in doc["finding_templates"]]
    assert titles == ["same ", "Same (2)"]
    assert len(doc["export_warnings"]) == 1 and "Same (2)" in doc["export_warnings"][0]
    p = await client.post("/template-transfer/import/preview", json=doc)
    assert p.status_code == 200 and p.json()["warnings"] == [], p.text
    assert [i["action"] for i in p.json()["items"]] == ["identical", "new"]

    tc = _row(TestCaseTemplate, alice, title="No cat", category="")
    db_session.add(tc)
    await db_session.flush()
    doc = (await client.post("/template-transfer/export", json={"type": "testcase", "ids": [tc.id]})).json()
    assert doc["testcase_templates"][0]["category"] == "General" and "General" in doc["export_warnings"][0]
    assert (await client.post("/template-transfer/import/preview", json=doc)).status_code == 200

    # Without anything to report the key is left out (older readers refuse unknown keys).
    doc = (await client.post("/template-transfer/export", json={"type": "finding", "ids": [pub.id]})).json()
    assert "export_warnings" not in doc


async def test_runbook_export_keys_testcases_by_template_not_title(client, db_session, make_user, authenticate_as):
    """Two different test case templates titled alike both travel (D8),
    and steps nested deeper than the format allows are moved up (D7)."""
    from schemas.template_transfer import MAX_RUNBOOK_DEPTH
    alice = await _user(make_user, db_session)
    a = _row(TestCaseTemplate, alice, title="Scan", steps="nmap -sS")
    b = _row(TestCaseTemplate, alice, title="scan", steps="masscan")
    rb = Runbook(id=str(uuid.uuid4()), name="Twins", status=TemplateStatus.DRAFT, created_by=alice.id)
    deep_rb = Runbook(id=str(uuid.uuid4()), name="Deep", status=TemplateStatus.DRAFT, created_by=alice.id)
    db_session.add_all([a, b, rb, deep_rb])
    await db_session.flush()
    db_session.add_all([
        RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=a.id, sort_order=0),
        RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=b.id, sort_order=1),
    ])
    parent = None
    for _ in range(MAX_RUNBOOK_DEPTH + 3):
        it = RunbookItem(id=str(uuid.uuid4()), runbook_id=deep_rb.id, template_id=a.id, parent_id=parent, sort_order=0)
        db_session.add(it)
        await db_session.flush()
        parent = it.id
    authenticate_as(alice)

    doc = (await client.post("/template-transfer/export", json={"type": "runbook", "ids": [rb.id, deep_rb.id]})).json()
    by_title = {t["title"]: t for t in doc["testcase_templates"]}
    assert sorted(by_title) == ["Scan", "scan (2)"] or sorted(by_title) == ["Scan (2)", "scan"]
    assert {t["steps"] for t in by_title.values()} == {"nmap -sS", "masscan"}
    twins = next(r for r in doc["runbooks"] if r["name"] == "Twins")
    assert [n["template_title"] for n in twins["items"]] == [
        next(t for t, d in by_title.items() if d["steps"] == "nmap -sS"),
        next(t for t, d in by_title.items() if d["steps"] == "masscan")]
    deep = next(r for r in doc["runbooks"] if r["name"] == "Deep")

    def depth_and_count(nodes, d=1):
        if not nodes:
            return d - 1, 0
        deepest, count = d, 0
        for n in nodes:
            dd, c = depth_and_count(n["children"], d + 1)
            deepest, count = max(deepest, dd), count + 1 + c
        return deepest, count
    assert depth_and_count(deep["items"]) == (MAX_RUNBOOK_DEPTH, MAX_RUNBOOK_DEPTH + 3)
    assert any("Deep" in w and "levels deep" in w for w in doc["export_warnings"])

    p = await client.post("/template-transfer/import/preview", json=doc)
    assert p.status_code == 200, p.text
    assert p.json()["warnings"] == [] and len(p.json()["runbooks"]) == 2


# ── Preview ───────────────────────────────────────────────────────────────

async def test_preview_classifies_new_identical_conflict(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    bob = await make_user()
    db_session.add_all([
        _row(FindingTemplate, bob, title="XSS", category="Web", description="XSS description"),
        _row(FindingTemplate, bob, title="IDOR", category="Web", description="old text"),
        # Someone else's draft never matches (and isn't revealed).
        _row(FindingTemplate, bob, TemplateStatus.DRAFT, title="Hidden", category="Web", description="x"),
    ])
    await db_session.flush()
    authenticate_as(alice)
    doc = _doc("finding", finding_templates=[_ft("SQLi"), _ft("  xss "), _ft("IDOR"), _ft("Hidden")])
    doc["finding_templates"][1]["description"] = "XSS description"
    r = await client.post("/template-transfer/import/preview", json=doc)
    assert r.status_code == 200, r.text
    items = {i["name"].strip(): i for i in r.json()["items"]}
    assert items["SQLi"]["action"] == "new"
    assert items["Hidden"]["action"] == "new"
    assert items["IDOR"]["action"] == "conflict"
    assert items["IDOR"]["diff"]["description"] == {"old": "old text", "new": "IDOR description"}
    assert items["IDOR"]["can_replace"] is False  # published, and alice isn't a curator
    # Only the title's spelling differs: a conflict on the title alone.
    assert items["xss"]["action"] == "conflict" and set(items["xss"]["diff"]) == {"title"}
    assert r.json()["can_publish"] is False


# ── Apply: keep / replace ─────────────────────────────────────────────────

async def test_apply_keep_and_replace(client, db_session, make_user, authenticate_as):
    curator = await _user(make_user, db_session, "manage_testcase_templates")
    keep = _row(TestCaseTemplate, curator, title="Keep me", description="original")
    repl = _row(TestCaseTemplate, curator, title="Replace me", description="original")
    db_session.add_all([keep, repl])
    await db_session.flush()
    authenticate_as(curator)
    doc = _doc("testcase", testcase_templates=[_tc("Keep me", description="new"), _tc("Replace me", description="new"),
                                                _tc("Brand new")])
    r = await client.post("/template-transfer/import", json={"document": doc, "decisions": {"replace me": "replace"}})
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in ("created", "updated", "skipped")} == {"created": 1, "updated": 1, "skipped": 1}
    await db_session.refresh(keep)
    await db_session.refresh(repl)
    assert keep.description == "original"
    assert repl.description == "new" and repl.status == TemplateStatus.PUBLISHED and repl.id
    log = (await db_session.execute(select(ActivityLog).where(ActivityLog.action == "imported_templates"))).scalars().all()
    assert log and "1 created, 1 replaced, 1 skipped" in log[-1].details


async def test_replace_needs_edit_rights(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    bob = await make_user()
    pub = _row(FindingTemplate, bob, title="Published one", description="old")
    own = _row(FindingTemplate, alice, TemplateStatus.DRAFT, title="My draft", description="old")
    sub = _row(FindingTemplate, alice, TemplateStatus.SUBMITTED, title="My submission", description="old")
    db_session.add_all([pub, own, sub])
    await db_session.commit()  # the setup survives the refused imports' rollback
    authenticate_as(alice)

    # Own draft: replaceable.
    r = await client.post("/template-transfer/import", json={
        "document": _doc("finding", finding_templates=[_ft("My draft", description="new")]),
        "decisions": {"My draft": "replace"}})
    assert r.status_code == 200 and r.json()["updated"] == 1
    # A published row without the manage permission, or a locked submission: refused, nothing written.
    for name in ("Published one", "My submission"):
        r = await client.post("/template-transfer/import", json={
            "document": _doc("finding", finding_templates=[_ft(name, description="new"), _ft(f"extra {name}")]),
            "decisions": {name: "replace"}})
        assert r.status_code == 403, r.text
        await db_session.refresh(alice)  # the rollback expired the session's objects
        assert (await db_session.execute(select(func.count()).where(FindingTemplate.title == f"extra {name}"))).scalar() == 0
    await db_session.refresh(pub)
    assert pub.description == "old"


# ── Draft vs publish on import ────────────────────────────────────────────

async def test_publish_on_import_gating(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    authenticate_as(alice)
    doc = _doc("finding", finding_templates=[_ft("Published import")])
    r = await client.post("/template-transfer/import", json={"document": doc, "publish": True})
    assert r.status_code == 403 and "manage_finding_templates" in r.json()["detail"]

    # Review switched off for the library: anyone may publish directly.
    await _review(db_session, "finding", False)
    assert (await client.post("/template-transfer/import/preview", json=doc)).json()["can_publish"] is True
    r = await client.post("/template-transfer/import", json={"document": doc, "publish": True})
    assert r.status_code == 200, r.text
    row = (await db_session.execute(select(FindingTemplate).where(FindingTemplate.title == "Published import"))).scalar_one()
    assert row.status == TemplateStatus.PUBLISHED and row.published_by == alice.id

    curator = await _user(make_user, db_session, "manage_finding_templates")
    authenticate_as(curator)
    await _review(db_session, "finding", True)
    doc2 = _doc("finding", finding_templates=[_ft("Curator import")])
    assert (await client.post("/template-transfer/import/preview", json=doc2)).json()["can_publish"] is True
    r = await client.post("/template-transfer/import", json={"document": doc2, "publish": True})
    assert r.status_code == 200 and r.json()["status"] == "PUBLISHED"


# ── Permission gates ──────────────────────────────────────────────────────

async def test_every_route_needs_template_view(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user())  # no template_view
    doc = _doc("finding", finding_templates=[_ft("x")])
    assert (await client.post("/template-transfer/export", json={"type": "finding"})).status_code == 403
    assert (await client.post("/template-transfer/import/preview", json=doc)).status_code == 403
    assert (await client.post("/template-transfer/import", json={"document": doc})).status_code == 403


async def test_runbook_publish_needs_both_libraries(client, db_session, make_user, authenticate_as):
    u = await _user(make_user, db_session, "runbook_edit")
    authenticate_as(u)
    doc = _doc("runbook", testcase_templates=[_tc("Step")],
               runbooks=[{"name": "RB", "items": [{"template_title": "Step"}]}])
    assert (await client.post("/template-transfer/import/preview", json=doc)).json()["can_publish"] is False
    r = await client.post("/template-transfer/import", json={"document": doc, "publish": True})
    assert r.status_code == 403 and "manage_testcase_templates" in r.json()["detail"]


# ── Caps and validation ───────────────────────────────────────────────────

@pytest.mark.parametrize("mutate", [
    lambda d: d.update(kind="something-else"),
    lambda d: d.update(version=2),
    lambda d: d.update(testcase_templates=[_tc("wrong type")]),
    lambda d: d.update(finding_templates=[_ft(f"t{i}") for i in range(1001)]),
    lambda d: d.update(surprise=True),
])
async def test_invalid_documents_are_refused(mutate, client, db_session, make_user, authenticate_as):
    """The envelope is all-or-nothing."""
    authenticate_as(await _user(make_user, db_session))
    doc = _doc("finding", finding_templates=[_ft("ok")])
    mutate(doc)
    r = await client.post("/template-transfer/import/preview", json=doc)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("mutate, why", [
    (lambda e: e.update(id="00000000-0000-0000-0000-000000000000"), "id"),
    (lambda e: e.update(status="PUBLISHED"), "status"),
    (lambda e: e.update(title="x" * 501), "title"),
    (lambda e: e.update(description="x" * 70000), "description"),
])
async def test_a_bad_entry_is_skipped_and_reported(mutate, why, client, db_session, make_user, authenticate_as):
    """One bad entry no longer refuses the whole file: it is left out, the
    preview and the import say which and why, and the rest imports."""
    authenticate_as(await _user(make_user, db_session))
    bad = _ft("Bad one")
    mutate(bad)
    doc = _doc("finding", finding_templates=[_ft("Good one"), bad])
    r = await client.post("/template-transfer/import/preview", json=doc)
    assert r.status_code == 200, r.text
    p = r.json()
    assert [i["name"] for i in p["items"]] == ["Good one"]
    assert len(p["warnings"]) == 1 and why in p["warnings"][0]
    r = await client.post("/template-transfer/import", json={"document": doc})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1 and len(r.json()["warnings"]) == 1


async def test_a_repeated_name_is_skipped_and_reported(client, db_session, make_user, authenticate_as):
    authenticate_as(await _user(make_user, db_session))
    doc = _doc("finding", finding_templates=[_ft("dup"), _ft("DUP ", impact="other")])
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    assert [i["name"] for i in p["items"]] == ["dup"]
    assert "already has one with that name" in p["warnings"][0]


async def test_testcase_without_category_is_skipped(client, db_session, make_user, authenticate_as):
    authenticate_as(await _user(make_user, db_session))
    tc = _tc("No category")
    del tc["category"]
    r = await client.post("/template-transfer/import/preview",
                          json=_doc("testcase", testcase_templates=[tc, _tc("Has one")]))
    assert r.status_code == 200
    assert [i["name"] for i in r.json()["items"]] == ["Has one"]
    assert "No category" in r.json()["warnings"][0] and "category" in r.json()["warnings"][0]


async def test_runbook_tree_caps(client, db_session, make_user, authenticate_as):
    from schemas._field_limits import MAX_RUNBOOK_ITEMS
    from schemas.template_transfer import MAX_RUNBOOK_DEPTH
    authenticate_as(await _user(make_user, db_session))
    wide = _doc("runbook", runbooks=[{"name": "Wide", "items": [
        {"template_title": "s", "children": [{"template_title": "s"} for _ in range(MAX_RUNBOOK_ITEMS)]}]}])
    r = await client.post("/template-transfer/import/preview", json=wide)
    assert r.status_code == 200 and r.json()["runbooks"] == [] and "Wide" in r.json()["warnings"][0]

    def nest(n):
        node = {"template_title": "s"}
        for _ in range(n - 1):
            node = {"template_title": "s", "children": [node]}
        return node
    # Too deep: that runbook is skipped (and said so), the file still reads.
    deep = _doc("runbook", runbooks=[{"name": "Deep", "items": [nest(MAX_RUNBOOK_DEPTH + 1)]}])
    r = await client.post("/template-transfer/import/preview", json=deep)
    assert r.status_code == 200 and r.json()["runbooks"] == []
    assert "Deep" in r.json()["warnings"][0] and "levels deep" in r.json()["warnings"][0]
    ok = _doc("runbook", runbooks=[{"name": "Deep", "items": [nest(MAX_RUNBOOK_DEPTH)]}])
    assert (await client.post("/template-transfer/import/preview", json=ok)).status_code == 200
    # Pathological nesting is refused before the validator sees it.
    bomb = "[" * 5000 + "]" * 5000
    r = await client.post("/template-transfer/import/preview", content=bomb, headers={"Content-Type": "application/json"})
    assert r.status_code == 400


async def test_body_size_cap(client, db_session, make_user, authenticate_as, monkeypatch):
    from routers import template_transfer
    monkeypatch.setattr(template_transfer, "TEMPLATE_IMPORT_MAX_BYTES", 1024)
    authenticate_as(await _user(make_user, db_session))
    doc = _doc("finding", finding_templates=[_ft("big", description="x" * 4096)])
    r = await client.post("/template-transfer/import/preview", json=doc)
    assert r.status_code == 413
    r = await client.post("/template-transfer/import/preview", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_export_request_caps():
    from pydantic import ValidationError
    from schemas.template_transfer import TemplateExportRequest
    TemplateExportRequest(type="finding", ids=[str(uuid.uuid4()) for _ in range(1000)])
    with pytest.raises(ValidationError):
        TemplateExportRequest(type="finding", ids=[str(uuid.uuid4()) for _ in range(1001)])
    with pytest.raises(ValidationError):
        TemplateExportRequest(type="finding", q="x" * 201)
    with pytest.raises(ValidationError):
        TemplateExportRequest(type="finding", surprise=1)


# ── Runbooks: step resolution ─────────────────────────────────────────────

async def test_runbook_steps_resolve_document_existing_and_dangling(client, db_session, make_user, authenticate_as):
    alice = await _user(make_user, db_session)
    bob = await make_user()
    existing = _row(TestCaseTemplate, bob, title="Port scan", description="library copy")
    bobs_draft = _row(TestCaseTemplate, bob, TemplateStatus.DRAFT, title="Bob only")
    db_session.add_all([existing, bobs_draft])
    await db_session.flush()
    authenticate_as(alice)
    doc = _doc("runbook",
               testcase_templates=[_tc("port SCAN", description="file copy"), _tc("Service enum"), _tc("Unused")],
               runbooks=[{"name": "External", "description": "d", "runbook_type": "ext", "items": [
                   {"template_title": "Port scan", "sort_order": 0, "children": [
                       {"template_title": "Ghost step", "sort_order": 0, "children": [
                           {"template_title": "Service enum", "sort_order": 0}]},
                   ]},
                   {"template_title": "Bob only", "sort_order": 1},
               ]}])
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    tcs = {t["name"]: t for t in p["testcases"]}
    assert tcs["port SCAN"]["action"] == "exists" and tcs["port SCAN"]["existing_id"] == existing.id
    assert tcs["Service enum"]["action"] == "new" and tcs["Service enum"]["used_by"] == ["External"]
    assert tcs["Unused"]["used_by"] == []
    [rb] = p["runbooks"]
    assert rb["action"] == "new" and rb["missing_templates"] == ["Bob only", "Ghost step"]
    assert any("Unused" in w for w in p["warnings"])

    r = await client.post("/template-transfer/import", json={"document": doc})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 1 and body["testcases_created"] == 1 and body["testcases_reused"] == 1
    assert body["items_skipped"] == 2
    created = (await db_session.execute(select(Runbook).where(Runbook.name == "External"))).scalar_one()
    assert created.status == TemplateStatus.DRAFT and created.created_by == alice.id
    _, items = await _items(db_session, created.id)
    by_title = {i.template.title: i for i in items}
    assert set(by_title) == {"Port scan", "Service enum"}
    assert by_title["Port scan"].template_id == existing.id and by_title["Port scan"].parent_id is None
    # Ghost step skipped: its child sits under Port scan.
    assert by_title["Service enum"].parent_id == by_title["Port scan"].id
    assert by_title["Service enum"].template.status == TemplateStatus.DRAFT
    # Reused, not overwritten; the unused one wasn't created.
    await db_session.refresh(existing)
    assert existing.description == "library copy"
    assert (await db_session.execute(select(func.count()).where(TestCaseTemplate.title == "Unused"))).scalar() == 0


async def test_runbook_replace_and_publish_freezes(client, db_session, make_user, authenticate_as):
    curator = await _user(make_user, db_session, "runbook_edit", "manage_testcase_templates")
    step = _row(TestCaseTemplate, curator, title="Old step")
    rb = Runbook(id=str(uuid.uuid4()), name="Web App", status=TemplateStatus.PUBLISHED, created_by=curator.id)
    db_session.add_all([step, rb])
    await db_session.flush()
    db_session.add(RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=step.id, sort_order=0))
    await db_session.flush()
    authenticate_as(curator)
    doc = _doc("runbook", testcase_templates=[_tc("New step")],
               runbooks=[{"name": "web app", "items": [{"template_title": "New step"}]},
                         {"name": "Fresh", "items": [{"template_title": "Old step"}]}])
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    rbs = {r["name"]: r for r in p["runbooks"]}
    assert rbs["web app"]["action"] == "conflict" and rbs["web app"]["can_replace"] is True
    assert rbs["web app"]["diff"]["items"] == {"old": "Old step", "new": "New step"}

    r = await client.post("/template-transfer/import", json={"document": doc, "decisions": {"Web App": "replace"}, "publish": True})
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == 1 and r.json()["created"] == 1
    replaced, items = await _items(db_session, rb.id)
    assert replaced.status == TemplateStatus.PUBLISHED
    [item] = items
    assert item.template.title == "New step" and item.template.status == TemplateStatus.PUBLISHED
    assert item.frozen_at is not None and item.frozen_title == "New step"
    fresh = (await db_session.execute(select(Runbook).where(Runbook.name == "Fresh"))).scalar_one()
    assert fresh.status == TemplateStatus.PUBLISHED


async def test_failed_apply_rolls_everything_back(client, db_session, make_user, authenticate_as):
    """Publishing a runbook whose step is a draft fails approve's gate after
    the test cases and runbook rows were added: nothing is kept."""
    curator = await _user(make_user, db_session, "runbook_edit", "manage_testcase_templates")
    draft_step = _row(TestCaseTemplate, curator, TemplateStatus.DRAFT, title="Draft step")
    db_session.add(draft_step)
    await db_session.commit()  # the setup survives the import's rollback
    draft_id = draft_step.id
    authenticate_as(curator)
    doc = _doc("runbook", testcase_templates=[_tc("Fine step")],
               runbooks=[{"name": "Doomed", "items": [{"template_title": "Fine step"}, {"template_title": "Draft step"}]}])
    r = await client.post("/template-transfer/import", json={"document": doc, "publish": True})
    assert r.status_code == 409, r.text
    assert (await db_session.execute(select(func.count()).where(Runbook.name == "Doomed"))).scalar() == 0
    assert (await db_session.execute(select(func.count()).where(TestCaseTemplate.title == "Fine step"))).scalar() == 0
    assert (await db_session.execute(select(func.count()).where(ActivityLog.action == "imported_templates"))).scalar() == 0
    assert (await db_session.execute(select(func.count()).where(TestCaseTemplate.id == draft_id))).scalar() == 1


# ── Finding template picker defaults ──────────────────────────────────────

async def test_finding_defaults_travel_with_tags_by_name(client, db_session, make_user, authenticate_as):
    from models.finding import Tag
    from models.template_revision import TemplateRevision
    curator = await _user(make_user, db_session, "manage_finding_templates")
    web = Tag(id=str(uuid.uuid4()), name="web", entity_type="finding")
    db_session.add(web)
    await db_session.flush()
    t = _row(FindingTemplate, curator, title="Defaults", default_severity="HIGH", default_cvss_score=7.5,
             default_cvss_vector="CVSS:3.1/AV:N", default_tag_ids=[web.id])
    db_session.add(t)
    await db_session.flush()
    authenticate_as(curator)
    doc = (await client.post("/template-transfer/export", json={"type": "finding", "ids": [t.id]})).json()
    [ft] = doc["finding_templates"]
    assert ft["default_severity"] == "HIGH" and ft["default_cvss_score"] == 7.5 and ft["default_tags"] == ["web"]
    assert web.id not in json.dumps(doc)
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    assert p["items"][0]["action"] == "identical"

    # Into a library without it: tags map by name, unknown ones are dropped with a warning.
    ft.update(title="Defaults copy", default_tags=["WEB", "nope"])
    r = await client.post("/template-transfer/import", json={"document": doc, "publish": True})
    assert r.status_code == 200, r.text
    assert any("nope" in w for w in r.json()["warnings"])
    row = (await db_session.execute(select(FindingTemplate).where(FindingTemplate.title == "Defaults copy"))).scalar_one()
    assert row.default_tag_ids == [web.id] and row.default_severity.value == "HIGH" and row.default_cvss_score == 7.5
    # Published on import: a revision, as the publish route writes.
    revs = (await db_session.execute(select(TemplateRevision).where(TemplateRevision.template_id == row.id))).scalars().all()
    assert len(revs) == 1


async def test_score_inputs_are_validated_by_the_scoring_model(client, db_session, make_user, authenticate_as):
    u = await _user(make_user, db_session)
    await db_session.commit()  # survives the failed import's rollback
    authenticate_as(u)
    doc = _doc("finding", finding_templates=[_ft("Bad score", default_score_model="no-such-model",
                                                  default_score_inputs={"AV": "N"})])
    r = await client.post("/template-transfer/import", json={"document": doc})
    assert r.status_code == 400 and "scoring model" in r.json()["detail"]
    await db_session.refresh(u)
    nested = _doc("finding", finding_templates=[_ft("Nested", default_score_inputs={"AV": {"x": 1}})])
    r = await client.post("/template-transfer/import/preview", json=nested)
    assert r.status_code == 200 and r.json()["items"] == [] and "default_score_inputs" in r.json()["warnings"][0]


async def test_import_reads_the_tag_vocabulary_once(client, db_session, make_user, authenticate_as):
    """Mapping default tag names used to read the finding tags once per
    template (N+1)."""
    from sqlalchemy import event
    from models.finding import Tag
    db_session.add(Tag(id=str(uuid.uuid4()), name=f"web-{uuid.uuid4().hex[:6]}", entity_type="finding"))
    await db_session.flush()
    tag = (await db_session.execute(select(Tag.name).where(Tag.entity_type == "finding"))).scalars().first()
    u = await _user(make_user, db_session)
    await db_session.commit()
    authenticate_as(u)
    engine = db_session.bind.sync_engine

    async def tag_reads(n):
        doc = _doc("finding", finding_templates=[_ft(f"tags-{uuid.uuid4().hex[:6]}", default_tags=[tag])
                                                 for _ in range(n)])
        seen = []

        def on(conn, cursor, statement, *a):
            if "FROM tags" in statement:
                seen.append(statement)
        event.listen(engine, "before_cursor_execute", on)
        try:
            r = await client.post("/template-transfer/import", json={"document": doc})
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert r.status_code == 200 and r.json()["created"] == n, r.text
        return len(seen)

    assert await tag_reads(2) == await tag_reads(8)
