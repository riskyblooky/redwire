"""Finding history across a client's engagements (docs/finding-history.md):
the link rules (same client in both site-setting modes, the date rule),
permissions (an older engagement the caller can't open is never named),
suggestions ranking, the review walk-through and its outcomes (with the
"also mark it fixed" option), the client analytics, and the engagement
export / import of links and verifications."""
from __future__ import annotations

import json
import uuid
from datetime import datetime

import pytest
from sqlalchemy import select

from models.asset import Asset
from models.associations import ClientUserAccess, FindingAsset
from models.client import Client
from models.finding import Finding, Severity
from models.finding_history import FindingLink, FindingVerification
from models.finding_template import FindingTemplate
from models.template_status import TemplateStatus
from tests.factories import _assign, _make_engagement, _make_engagement_role
from utils import finding_history as H

VIEW = ["finding_view", "engagement_view"]
EDIT = VIEW + ["finding_edit", "finding_create"]


async def _client(db, name="Acme", parent=None):
    c = Client(id=str(uuid.uuid4()), name=f"{name} {uuid.uuid4().hex[:6]}", parent_id=parent.id if parent else None)
    db.add(c)
    await db.flush()
    return c


async def _finding(db, eng, title, sev=Severity.HIGH, status="OPEN", **kw):
    f = Finding(id=str(uuid.uuid4()), engagement_id=eng.id, title=title, description="d", severity=sev,
                status=status, **kw)
    db.add(f)
    await db.flush()
    return f


async def _world(db):
    """A parent client with a child; Q1 (parent, Jan), Q2 (child, Apr),
    Q3 (parent, Jul) and an unrelated client's engagement."""
    parent = await _client(db, "Parent")
    child = await _client(db, "Child", parent)
    other = await _client(db, "Other")
    q1 = await _make_engagement(db, name="Q1 External", client_id=parent.id, start_date=datetime(2026, 1, 10))
    q2 = await _make_engagement(db, name="Q2 Internal", client_id=child.id, start_date=datetime(2026, 4, 2))
    q3 = await _make_engagement(db, name="Q3 External", client_id=parent.id, start_date=datetime(2026, 7, 1))
    x = await _make_engagement(db, name="Other co", client_id=other.id, start_date=datetime(2026, 2, 1))
    return parent, child, (q1, q2, q3, x)


async def _set_scope(db, scope):
    from models.auth_settings import AuthSetting
    db.add(AuthSetting(key=H.SCOPE_KEY, value=scope))
    await db.flush()


# ── rules ───────────────────────────────────────────────────────────────────

async def test_same_client_rule_tree_and_exact(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    _p, _c, (q1, q2, q3, x) = await _world(db_session)
    new = await _finding(db_session, q3, "SMB signing not required")
    in_parent = await _finding(db_session, q1, "SMB signing not required")
    in_child = await _finding(db_session, q2, "SMB signing disabled")
    elsewhere = await _finding(db_session, x, "SMB signing not required")

    # tree (default): the sub-client's engagement counts.
    r = await client.post("/finding-history/links", json={"finding_id": new.id, "previous_finding_id": in_child.id})
    assert r.status_code == 201, r.text
    assert r.json()["previous"]["engagement_name"] == "Q2 Internal"
    r = await client.post("/finding-history/links", json={"finding_id": new.id, "previous_finding_id": elsewhere.id})
    assert r.status_code == 400 and "another client" in r.json()["detail"]

    # exact: only the identical client.
    await _set_scope(db_session, "exact")
    other_new = await _finding(db_session, q3, "Another")
    r = await client.post("/finding-history/links", json={"finding_id": other_new.id,
                                                           "previous_finding_id": in_child.id})
    assert r.status_code == 400
    r = await client.post("/finding-history/links", json={"finding_id": other_new.id,
                                                           "previous_finding_id": in_parent.id, "relation": "REFOUND"})
    assert r.status_code == 201, r.text
    assert r.json()["report_line"] == "Previously reported in Q1 External (January 2026): fixed since, found again."


async def test_date_rule_and_no_same_engagement(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    _p, _c, (q1, q2, q3, _x) = await _world(db_session)
    older = await _finding(db_session, q1, "Old")
    newer = await _finding(db_session, q3, "New")
    same = await _finding(db_session, q3, "Same engagement")
    # Linking backwards in time is refused.
    r = await client.post("/finding-history/links", json={"finding_id": older.id, "previous_finding_id": newer.id})
    assert r.status_code == 400 and "started before" in r.json()["detail"]
    r = await client.post("/finding-history/links", json={"finding_id": newer.id, "previous_finding_id": same.id})
    assert r.status_code == 400 and "same engagement" in r.json()["detail"]
    # Duplicate.
    assert (await client.post("/finding-history/links", json={"finding_id": newer.id,
                                                               "previous_finding_id": older.id})).status_code == 201
    assert (await client.post("/finding-history/links", json={"finding_id": newer.id,
                                                               "previous_finding_id": older.id})).status_code == 409
    # No start date: created_at decides.
    nodate = await _make_engagement(db_session, name="No date", client_id=q1.client_id, start_date=None,
                                    created_at=datetime(2026, 12, 1))
    late = await _finding(db_session, nodate, "Late")
    r = await client.post("/finding-history/links", json={"finding_id": late.id, "previous_finding_id": newer.id})
    assert r.status_code == 201, r.text


async def test_no_client_no_history(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    _p, _c, (q1, *_rest) = await _world(db_session)
    loose = await _make_engagement(db_session, name="Loose", client_id=None, start_date=datetime(2026, 9, 1))
    f = await _finding(db_session, loose, "x")
    old = await _finding(db_session, q1, "x")
    r = await client.post("/finding-history/links", json={"finding_id": f.id, "previous_finding_id": old.id})
    assert r.status_code == 400 and "need a client" in r.json()["detail"]
    r = await client.get(f"/finding-history/findings/{f.id}/links")
    assert r.status_code == 200 and r.json()["has_client"] is False


# ── permissions ─────────────────────────────────────────────────────────────

async def test_permissions_and_hidden_older_engagement(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    _p, _c, (q1, q2, q3, _x) = await _world(db_session)
    old_secret = await _finding(db_session, q1, "Secret old title")
    old_open = await _finding(db_session, q2, "Visible old title")
    new = await _finding(db_session, q3, "New finding")
    authenticate_as(admin)
    for prev in (old_secret, old_open):
        assert (await client.post("/finding-history/links", json={
            "finding_id": new.id, "previous_finding_id": prev.id})).status_code == 201

    op = await make_user(role="operator")
    view_role = await _make_engagement_role(db_session, VIEW)
    edit_role = await _make_engagement_role(db_session, EDIT)
    await _assign(db_session, op, q3, view_role)
    await _assign(db_session, op, q2, view_role)
    # q2 is a sub-client's engagement: the Clients rule needs a grant.
    db_session.add(ClientUserAccess(client_id=q2.client_id, user_id=op.id, granted_by=admin.id))
    await db_session.flush()
    authenticate_as(op)

    r = await client.get(f"/finding-history/findings/{new.id}/links")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_edit"] is False
    assert "Secret old title" not in r.text and "Q1 External" not in r.text
    prevs = sorted(body["items"], key=lambda i: i["previous"]["visible"])
    assert prevs[0]["previous"] == {**prevs[0]["previous"], "visible": False, "title": None, "engagement_name": None}
    assert prevs[1]["previous"]["title"] == "Visible old title"

    # Without the client grant, the sub-client's engagement is hidden too.
    await db_session.execute(ClientUserAccess.__table__.delete().where(ClientUserAccess.user_id == op.id))
    await db_session.flush()
    r = await client.get(f"/finding-history/findings/{new.id}/links")
    assert "Visible old title" not in r.text

    # Writing needs finding_edit here...
    other_new = await _finding(db_session, q3, "Other new")
    r = await client.post("/finding-history/links", json={"finding_id": other_new.id,
                                                           "previous_finding_id": old_open.id})
    assert r.status_code == 403
    # ...and finding_view on the older engagement (404: no probing).
    await _assign(db_session, op, q1, await _make_engagement_role(db_session, ["engagement_view"]))
    from models.associations import EngagementAssignment
    await db_session.execute(EngagementAssignment.__table__.update().where(
        EngagementAssignment.user_id == op.id, EngagementAssignment.engagement_id == q3.id).values(role_id=edit_role.id))
    await db_session.flush()
    r = await client.post("/finding-history/links", json={"finding_id": other_new.id,
                                                           "previous_finding_id": old_secret.id})
    assert r.status_code == 404
    # Suggestions never offer what the caller can't open.
    r = await client.get(f"/finding-history/findings/{other_new.id}/suggestions")
    assert r.status_code == 200 and "Secret old title" not in r.text

    # Unrelated user: not even the links list.
    stranger = await make_user(role="operator")
    authenticate_as(stranger)
    assert (await client.get(f"/finding-history/findings/{new.id}/links")).status_code == 403


# ── suggestions ─────────────────────────────────────────────────────────────

async def test_suggestions_ranked(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    _p, _c, (q1, q2, q3, x) = await _world(db_session)
    tpl = FindingTemplate(id=str(uuid.uuid4()), title="Default creds", description="d",
                          status=TemplateStatus.PUBLISHED)
    db_session.add(tpl)
    await db_session.flush()
    new = await _finding(db_session, q3, "SMB signing not required on file servers", source_template_id=tpl.id)
    a_new = Asset(id=str(uuid.uuid4()), engagement_id=q3.id, name="fs01", identifier="10.0.0.5", asset_type="HOST")
    db_session.add(a_new)
    await db_session.flush()
    db_session.add(FindingAsset(finding_id=new.id, asset_id=a_new.id))

    by_tpl = await _finding(db_session, q1, "Jenkins default credentials", source_template_id=tpl.id)
    by_title = await _finding(db_session, q2, "SMB Signing Not Required on file servers (#2)")
    similar = await _finding(db_session, q1, "SMB signing not enforced")
    by_asset = await _finding(db_session, q1, "Unrelated thing")
    a_old = Asset(id=str(uuid.uuid4()), engagement_id=q1.id, name="fs01", identifier=" 10.0.0.5 ", asset_type="HOST")
    db_session.add(a_old)
    await db_session.flush()
    db_session.add(FindingAsset(finding_id=by_asset.id, asset_id=a_old.id))
    await _finding(db_session, q1, "Withdrawn SMB signing not required on file servers", status="WITHDRAWN")
    await _finding(db_session, x, "SMB signing not required on file servers")  # another client
    await _finding(db_session, q1, "Nothing alike at all")
    await db_session.flush()

    r = await client.get(f"/finding-history/findings/{new.id}/suggestions")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["previous_finding_id"] for i in items] == [by_tpl.id, by_title.id, similar.id, by_asset.id]
    assert items[0]["reasons"] == ["template"] and items[1]["reasons"] == ["title"]
    assert items[3]["reasons"] == ["assets"]

    # A linked one drops out; a fixed one suggests "re-found".
    await client.post("/finding-history/links", json={"finding_id": new.id, "previous_finding_id": by_tpl.id})
    by_title.status = "CLOSED"
    await db_session.flush()
    items = (await client.get(f"/finding-history/findings/{new.id}/suggestions")).json()["items"]
    assert by_tpl.id not in [i["previous_finding_id"] for i in items]
    assert items[0]["previous_finding_id"] == by_title.id and items[0]["suggested_relation"] == "REFOUND"

    # Manual search: by title or report number; linked ones and other clients' left out.
    r = await client.get(f"/finding-history/findings/{new.id}/search", params={"q": "smb signing"})
    ids = [i["previous_finding_id"] for i in r.json()["items"]]
    assert set(ids) == {by_title.id, similar.id}
    by_asset.report_number = 12
    await db_session.flush()
    r = await client.get(f"/finding-history/findings/{new.id}/search", params={"q": "F12"})
    assert [i["previous_finding_id"] for i in r.json()["items"]] == [by_asset.id]

    # The create-finding hint.
    r = await client.get(f"/finding-history/engagements/{q3.id}/suggestions",
                         params={"title": "smb signing not required on file servers"})
    assert r.status_code == 200 and r.json()["items"][0]["previous_finding_id"] == by_title.id


def test_title_similarity():
    assert H.title_similarity("SMB Signing Disabled (#3)", "smb signing disabled") == 1.0
    assert H.title_similarity("SMB signing not required", "SMB signing not enforced") >= 0.5
    assert H.title_similarity("SQL injection", "Missing HSTS") == 0.0
    assert H.report_line("STILL_OPEN", "F04", "Q2 External Test", datetime(2026, 6, 3)) == \
        "Previously reported as F04 in Q2 External Test (June 2026): still open."
    assert H.report_line("RELATED", "F04", "Q2", None) == "Related to F04 in Q2."


# ── the walk-through ────────────────────────────────────────────────────────

async def test_review_walkthrough_outcomes(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    _p, _c, (q1, q2, q3, _x) = await _world(db_session)
    o1 = await _finding(db_session, q1, "Open one", Severity.CRITICAL, impact="Bad", mitigations="Fix it",
                        classification_level="S")
    o2 = await _finding(db_session, q1, "Open two", Severity.LOW)
    o3 = await _finding(db_session, q2, "Open three", Severity.MEDIUM)
    o4 = await _finding(db_session, q2, "Open four", Severity.MEDIUM)
    await _finding(db_session, q1, "Closed there", status="CLOSED")
    await _finding(db_session, q1, "Withdrawn there", status="WITHDRAWN")
    existing = await _finding(db_session, q3, "Existing here")
    db_session.add(FindingAsset(finding_id=o1.id, asset_id=(await _asset(db_session, q1)).id))
    authenticate_as(admin)

    r = await client.get(f"/finding-history/engagements/{q3.id}/review")
    assert r.status_code == 200, r.text
    d = r.json()
    # Newest engagement first, most severe first; closed ones left out.
    assert [i["previous"]["title"] for i in d["items"]] == ["Open three", "Open four", "Open one", "Open two"]
    assert (d["total"], d["reviewed"], d["unreviewed"]) == (4, 0, 4)

    # Re-found: copy into a new finding here (title, write-up, severity, marking; not evidence or assets).
    r = await client.post(f"/finding-history/engagements/{q3.id}/review",
                          json={"previous_finding_id": o1.id, "outcome": "REFOUND", "create_finding": True})
    assert r.status_code == 200, r.text
    new_id = r.json()["created_finding_id"]
    copy = await db_session.get(Finding, new_id)
    await db_session.refresh(copy)
    assert (copy.engagement_id, copy.title, copy.severity, copy.impact, copy.mitigations,
            copy.classification_level, copy.status) == (q3.id, "Open one", Severity.CRITICAL, "Bad", "Fix it",
                                                        "S", "OPEN")
    assert (await db_session.execute(select(FindingAsset).where(FindingAsset.finding_id == new_id))).first() is None
    assert r.json()["item"]["state"] == "linked"

    # Still open: link an existing finding.
    r = await client.post(f"/finding-history/engagements/{q3.id}/review",
                          json={"previous_finding_id": o2.id, "outcome": "STILL_OPEN", "finding_id": existing.id})
    assert r.status_code == 200 and r.json()["item"]["links"][0]["finding_id"] == existing.id
    # Not tested.
    r = await client.post(f"/finding-history/engagements/{q3.id}/review",
                          json={"previous_finding_id": o4.id, "outcome": "NOT_TESTED"})
    assert r.status_code == 200 and r.json()["item"]["verification"]["outcome"] == "NOT_TESTED"
    # Fixed, without the checkbox: the older finding keeps its status.
    r = await client.post(f"/finding-history/engagements/{q3.id}/review",
                          json={"previous_finding_id": o3.id, "outcome": "FIXED", "note": "Patched"})
    assert r.status_code == 200, r.text
    await db_session.refresh(o3)
    assert o3.status == "OPEN"
    # A verified finding can't also be linked, and vice versa.
    r = await client.post("/finding-history/links", json={"finding_id": existing.id, "previous_finding_id": o3.id})
    assert r.status_code == 409
    r = await client.post(f"/finding-history/engagements/{q3.id}/review",
                          json={"previous_finding_id": o2.id, "outcome": "FIXED"})
    assert r.status_code == 409

    d = (await client.get(f"/finding-history/engagements/{q3.id}/review")).json()
    assert (d["total"], d["reviewed"], d["unreviewed"]) == (4, 4, 0)

    # Undo a verification.
    ver = (await db_session.execute(select(FindingVerification).where(
        FindingVerification.previous_finding_id == o4.id))).scalar_one()
    assert (await client.delete(f"/finding-history/verifications/{ver.id}")).status_code == 204
    d = (await client.get(f"/finding-history/engagements/{q3.id}/review")).json()
    assert d["unreviewed"] == 1


async def _asset(db, eng):
    a = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="h", identifier=f"h{uuid.uuid4().hex[:6]}",
              asset_type="HOST")
    db.add(a)
    await db.flush()
    return a


async def test_mark_previous_fixed_needs_edit_on_the_older_engagement(client, db_session, make_user, authenticate_as):
    author = await make_user(role="operator")
    op = await make_user(role="operator")
    _p, _c, (q1, _q2, q3, _x) = await _world(db_session)
    old = await _finding(db_session, q1, "Old", created_by=author.id)
    await _assign(db_session, op, q3, await _make_engagement_role(db_session, EDIT))
    await _assign(db_session, op, q1, await _make_engagement_role(db_session, VIEW))
    authenticate_as(op)
    body = {"previous_finding_id": old.id, "outcome": "FIXED", "mark_previous_fixed": True}
    r = await client.post(f"/finding-history/engagements/{q3.id}/review", json=body)
    assert r.status_code == 403 and "finding_edit" in r.json()["detail"]
    # Nothing was recorded.
    assert (await db_session.execute(select(FindingVerification).where(
        FindingVerification.previous_finding_id == old.id))).first() is None

    # With the edit permission there (on someone else's finding: finding_edit_any).
    from models.associations import EngagementAssignment
    role = await _make_engagement_role(db_session, VIEW + ["finding_edit", "finding_edit_any"])
    await db_session.execute(EngagementAssignment.__table__.update().where(
        EngagementAssignment.user_id == op.id, EngagementAssignment.engagement_id == q1.id).values(role_id=role.id))
    await db_session.flush()
    r = await client.post(f"/finding-history/engagements/{q3.id}/review", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["item"]["verification"]["marked_fixed"] is True
    await db_session.refresh(old)
    assert old.status == "CLOSED" and old.closed_at is not None
    # It stays in the walk-through (recorded here), though closed now.
    d = (await client.get(f"/finding-history/engagements/{q3.id}/review")).json()
    assert [i["state"] for i in d["items"]] == ["verified"]
    from models.discussion import ActivityLog
    logs = (await db_session.execute(select(ActivityLog.details).where(ActivityLog.engagement_id == q1.id))).scalars().all()
    assert any("Verified fixed in a later engagement" in (x or "") for x in logs)


# ── client analytics ────────────────────────────────────────────────────────

async def test_client_analytics_repeat_findings(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    parent, _c, (q1, q2, q3, _x) = await _world(db_session)
    a1 = await _finding(db_session, q1, "Weak TLS", status="CLOSED")
    a2 = await _finding(db_session, q2, "Weak TLS")
    a3 = await _finding(db_session, q3, "Weak TLS again")
    b1 = await _finding(db_session, q1, "Default creds")
    b3 = await _finding(db_session, q3, "Default creds")
    c1 = await _finding(db_session, q1, "Fixed later")
    for newer, older, rel in ((a2, a1, "REFOUND"), (a3, a2, "STILL_OPEN"), (b3, b1, "PARTIALLY_FIXED"),
                              (b3, c1, "RELATED")):
        db_session.add(FindingLink(finding_id=newer.id, previous_finding_id=older.id, relation=rel))
    db_session.add(FindingVerification(engagement_id=q3.id, previous_finding_id=c1.id, outcome="FIXED"))
    await db_session.flush()
    authenticate_as(admin)
    r = await client.get(f"/clients/{parent.id}/analytics")
    assert r.status_code == 200, r.text
    rep = r.json()["repeat"]
    assert rep["counts"] == {"still_open": 1, "refound": 1, "partially_fixed": 1, "related": 1, "fixed": 1,
                             "not_tested": 0, "repeat": 3}
    chains = {c["title"]: c for c in rep["chains"]}
    assert rep["chains_total"] == 2
    tls = chains["Weak TLS again"]
    assert [e["engagement_id"] for e in tls["entries"]] == [q1.id, q2.id, q3.id]
    assert [e["relation"] for e in tls["entries"]] == [None, "REFOUND", "STILL_OPEN"]
    assert tls["regressed"] is True and tls["still_open"] is True and tls["hidden_engagements"] == 0

    # A user who can open only q3 sees the chains with the rest hidden.
    op = await make_user(role="operator")
    await _assign(db_session, op, q3, await _make_engagement_role(db_session, VIEW))
    db_session.add(ClientUserAccess(client_id=parent.id, user_id=op.id, granted_by=admin.id))
    await db_session.flush()
    authenticate_as(op)
    rep = (await client.get(f"/clients/{parent.id}/analytics")).json()["repeat"]
    tls = next(c for c in rep["chains"] if c["title"] == "Weak TLS again")
    assert [e["engagement_id"] for e in tls["entries"]] == [q3.id] and tls["hidden_engagements"] == 2
    assert rep["counts"]["repeat"] == 3  # counts are not record-level


# ── export / import ─────────────────────────────────────────────────────────

async def test_export_import_keeps_links_and_verifications(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    _p, _c, (q1, q2, q3, _x) = await _world(db_session)
    old = await _finding(db_session, q1, "Old", report_number=4)
    q1.last_report_number = 4
    old_fixed = await _finding(db_session, q2, "Old fixed")
    new = await _finding(db_session, q3, "New")
    authenticate_as(admin)
    assert (await client.post("/finding-history/links", json={
        "finding_id": new.id, "previous_finding_id": old.id, "note": "same root cause"})).status_code == 201
    assert (await client.post(f"/finding-history/engagements/{q3.id}/review", json={
        "previous_finding_id": old_fixed.id, "outcome": "FIXED"})).status_code == 200
    q3_id = q3.id
    exp = await client.get(f"/engagements/{q3_id}/export")
    assert exp.status_code == 200, exp.text

    # Older findings present (same server): the link points at them.
    imp = await client.post("/engagements/import", files={"file": ("e.zip", exp.content, "application/zip")})
    assert imp.status_code == 201, imp.text
    new_eng = imp.json()["id"]
    [nf] = (await db_session.execute(select(Finding).where(Finding.engagement_id == new_eng))).scalars().all()
    [link] = (await db_session.execute(select(FindingLink).where(FindingLink.finding_id == nf.id))).scalars().all()
    # The archive's engagement row carries the client: same client, later start.
    assert link.previous_finding_id == old.id
    assert (link.prev_report_number, link.prev_title, link.prev_engagement_name, link.note) == \
        ("F04", "Old", "Q1 External", "same root cause")
    [ver] = (await db_session.execute(select(FindingVerification).where(
        FindingVerification.engagement_id == new_eng))).scalars().all()
    assert ver.previous_finding_id == old_fixed.id and ver.outcome.value == "FIXED"

    # Older findings absent: snapshot-only rows that still print.
    await db_session.execute(FindingLink.__table__.delete().where(FindingLink.finding_id == new.id))
    await db_session.execute(Finding.__table__.delete().where(Finding.id.in_([old.id, old_fixed.id])))
    await db_session.flush()
    imp = await client.post("/engagements/import", files={"file": ("e.zip", exp.content, "application/zip")})
    assert imp.status_code == 201, imp.text
    new_eng2 = imp.json()["id"]
    [nf2] = (await db_session.execute(select(Finding).where(Finding.engagement_id == new_eng2))).scalars().all()
    [link2] = (await db_session.execute(select(FindingLink).where(FindingLink.finding_id == nf2.id))).scalars().all()
    assert link2.previous_finding_id is None and link2.prev_report_number == "F04"
    r = await client.get(f"/finding-history/findings/{nf2.id}/links")
    prev = r.json()["items"][0]["previous"]
    assert prev["snapshot_only"] is True and prev["title"] == "Old"
    assert r.json()["items"][0]["report_line"] == "Previously reported as F04 in Q1 External (January 2026): still open."
    [ver2] = (await db_session.execute(select(FindingVerification).where(
        FindingVerification.engagement_id == new_eng2))).scalars().all()
    assert ver2.previous_finding_id is None and ver2.prev_title == "Old fixed"


# ── the site setting ────────────────────────────────────────────────────────

async def test_site_setting(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    assert (await client.get("/admin/settings/finding-history")).json() == {"scope": "tree"}
    r = await client.put("/admin/settings/finding-history", json={"scope": "exact"})
    assert r.status_code == 200 and r.json() == {"scope": "exact"}
    assert await H.get_scope(db_session) == "exact"
    assert (await client.put("/admin/settings/finding-history", json={"scope": "nope"})).status_code == 422
    op = await make_user(role="operator")
    authenticate_as(op)
    assert (await client.put("/admin/settings/finding-history", json={"scope": "tree"})).status_code == 403


@pytest.mark.parametrize("scope", ["tree", "exact"])
async def test_client_family(db_session, scope):
    parent = await _client(db_session, "P")
    child = await _client(db_session, "C", parent)
    grandchild = await _client(db_session, "G", child)
    sibling = await _client(db_session, "S", parent)
    fam = await H.client_family(db_session, grandchild.id, scope)
    if scope == "tree":
        assert fam == {parent.id, child.id, grandchild.id, sibling.id}
    else:
        assert fam == {grandchild.id}
    assert await H.top_client_id(db_session, grandchild.id) == parent.id
