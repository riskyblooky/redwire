"""Cross-engagement work views: GET /remediation/queue,
GET /assets/{asset_id}/seen-before and GET /users/me/queue.

Each is checked for its numbers on a small seeded fixture and for scoping:
an engagement the caller can't view never appears, and nothing hints that
it exists."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from models.asset import Asset
from models.associations import FindingAsset
from models.cleanup_artifact import CleanupArtifact, CleanupArtifactStatus
from models.finding import Severity
from models.finding_review import FindingReview
from models.finding_template import FindingTemplate
from models.notification import Notification
from models.template_status import TemplateStatus
from utils.asset_identity import host_key
from utils.timeutil import utcnow
from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role, _make_finding

VIEW = ["engagement_view", "finding_view", "asset_view", "cleanup_view"]


def _rows(body, key="engagement_id"):
    return {r[key]: r for r in body["items"]}


# ── Remediation queue ───────────────────────────────────────────────────

async def _seed_queue(db_session):
    """E1 (visible): 6 findings
         CRITICAL OPEN 40 d old, CRITICAL CLOSED, HIGH IN_REVIEW 10 d,
         HIGH RISK_ACCEPTED, LOW REMEDIATED 5 d, MEDIUM WITHDRAWN (excluded)
       counted 5, fixed 1 → 20 %; open (counted, not resolved) 3;
       open criticals 1, highs 1; oldest open 40 d.
       Cleanup: PENDING, PARTIALLY_CLEANED, CLEANED, NOT_APPLICABLE → 2 pending.
    E2 (visible, no cleanup_view): one LOW OPEN finding.
    E3 (hidden): a CRITICAL OPEN finding.
    E4 (visible, no findings): not listed."""
    now = utcnow()
    e1 = await _make_engagement(db_session, name="Q-alpha", client_name="Acme")
    e2 = await _make_engagement(db_session, name="Q-bravo", client_name="Beta")
    e3 = await _make_engagement(db_session, name="Q-hidden", client_name="Secret Co")
    e4 = await _make_engagement(db_session, name="Q-empty")
    for sev, st, age in [
        (Severity.CRITICAL, "OPEN", 40), (Severity.CRITICAL, "CLOSED", 50), (Severity.HIGH, "IN_REVIEW", 10),
        (Severity.HIGH, "RISK_ACCEPTED", 60), (Severity.LOW, "REMEDIATED", 5), (Severity.MEDIUM, "WITHDRAWN", 300),
    ]:
        await _make_finding(db_session, e1, severity=sev, status=st, created_at=now - timedelta(days=age))
    await _make_finding(db_session, e2, severity=Severity.LOW, status="OPEN", created_at=now - timedelta(days=3))
    await _make_finding(db_session, e3, severity=Severity.CRITICAL, status="OPEN")
    for st in CleanupArtifactStatus:
        db_session.add(CleanupArtifact(id=str(uuid.uuid4()), engagement_id=e1.id, title=f"c-{st.value}",
                                       artifact_type="file", status=st))
    db_session.add(CleanupArtifact(id=str(uuid.uuid4()), engagement_id=e2.id, title="c2",
                                   artifact_type="file", status=CleanupArtifactStatus.PENDING))
    await db_session.flush()
    return e1, e2, e3, e4


async def test_remediation_queue_numbers_and_scope(client, db_session, make_user, authenticate_as):
    e1, e2, e3, e4 = await _seed_queue(db_session)
    user = await make_user()
    await _grant(db_session, user, "remediation_view")
    await _assign(db_session, user, e1, await _make_engagement_role(db_session, VIEW))
    await _assign(db_session, user, e2, await _make_engagement_role(db_session, ["engagement_view", "finding_view"]))
    await _assign(db_session, user, e4, await _make_engagement_role(db_session, VIEW))
    authenticate_as(user)

    r = await client.get("/remediation/queue")
    assert r.status_code == 200, r.text
    rows = _rows(r.json())
    assert set(rows) == {e1.id, e2.id}  # e3 hidden, e4 has no findings

    a = rows[e1.id]
    assert a["engagement_name"] == "Q-alpha" and a["client_name"] == "Acme"
    assert a["total_findings"] == 6 and a["counted_findings"] == 5
    assert a["fixed_findings"] == 1 and a["remediation_pct"] == 20.0
    assert a["open_findings"] == 3
    assert a["open_critical"] == 1 and a["open_high"] == 1
    assert a["pending_cleanup"] == 2
    assert a["oldest_open_days"] == 40

    b = rows[e2.id]
    assert b["pending_cleanup"] is None  # no cleanup_view there
    assert b["remediation_pct"] == 0.0 and b["oldest_open_days"] == 3


async def test_remediation_queue_matches_client_analytics_definition(db_session):
    """The same rows through utils.client_analytics.remediation give the
    same rate as the queue."""
    from sqlalchemy import select
    from models.finding import Finding
    from utils import client_analytics, status_roles
    e1, *_ = await _seed_queue(db_session)
    statuses = await status_roles.finding_statuses(db_session)
    rows = (await db_session.execute(
        select(Finding.engagement_id, Finding.severity, Finding.status, Finding.created_at, Finding.closed_at)
        .where(Finding.engagement_id == e1.id))).all()
    out = client_analytics.remediation([tuple(r) for r in rows], statuses, [e1])
    assert out["remediation_rate"] == 20.0 and out["open"] == 3


async def test_remediation_queue_needs_remediation_view_and_finding_view(client, db_session, make_user, authenticate_as):
    e1, *_ = await _seed_queue(db_session)
    user = await make_user()
    await _assign(db_session, user, e1, await _make_engagement_role(db_session, ["engagement_view"]))
    authenticate_as(user)
    assert (await client.get("/remediation/queue")).status_code == 403

    await _grant(db_session, user, "remediation_view")
    r = await client.get("/remediation/queue")
    assert r.status_code == 200
    assert e1.id not in _rows(r.json())  # engagement_view without finding_view


async def test_remediation_queue_admin_sees_all(client, db_session, make_user, authenticate_as):
    e1, e2, e3, _ = await _seed_queue(db_session)
    authenticate_as(await make_user(role="admin"))
    rows = _rows((await client.get("/remediation/queue")).json())
    assert {e1.id, e2.id, e3.id} <= set(rows)
    assert rows[e2.id]["pending_cleanup"] == 1


# ── Seen before ─────────────────────────────────────────────────────────

def _asset(eng, identifier, **kw):
    return Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name=kw.pop("name", identifier),
                 asset_type="Server", identifier=identifier, **kw)


async def test_seen_before_matches_normalised_identifier_and_hides_engagements(
        client, db_session, make_user, authenticate_as):
    here = await _make_engagement(db_session, name="SB-now")
    old = await _make_engagement(db_session, name="SB-old", client_name="Acme")
    older = await _make_engagement(db_session, name="SB-older")
    hidden = await _make_engagement(db_session, name="SB-hidden", client_name="Secret Co")
    other = await _make_engagement(db_session, name="SB-other")

    a = _asset(here, "web01.corp.local")
    a_old = _asset(old, "  WEB01.Corp.Local ", is_pwned=True)   # case + whitespace differ
    a_older = _asset(older, "web01.corp.local")
    a_hidden = _asset(hidden, "web01.corp.local", is_pwned=True)
    a_other = _asset(other, "web02.corp.local")                  # different host
    db_session.add_all([a, a_old, a_older, a_hidden, a_other])
    await db_session.flush()
    f1 = await _make_finding(db_session, old, status="OPEN")
    f2 = await _make_finding(db_session, old, status="CLOSED")
    f3 = await _make_finding(db_session, old, status="WITHDRAWN")  # excluded: not counted
    for f in (f1, f2, f3):
        db_session.add(FindingAsset(finding_id=f.id, asset_id=a_old.id))
    fh = await _make_finding(db_session, hidden)
    db_session.add(FindingAsset(finding_id=fh.id, asset_id=a_hidden.id))
    await db_session.flush()

    user = await make_user()
    full = await _make_engagement_role(db_session, ["engagement_view", "asset_view", "finding_view"])
    await _assign(db_session, user, here, full)
    await _assign(db_session, user, old, full)
    await _assign(db_session, user, older, await _make_engagement_role(db_session, ["engagement_view", "asset_view"]))
    await _assign(db_session, user, other, full)
    authenticate_as(user)

    r = await client.get(f"/assets/{a.id}/seen-before")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["match_key"] == "web01.corp.local"
    rows = _rows(body)
    assert set(rows) == {old.id, older.id}
    assert rows[old.id]["is_pwned"] is True and rows[old.id]["client_name"] == "Acme"
    assert rows[old.id]["asset_id"] == a_old.id
    assert rows[old.id]["finding_count"] == 2
    assert rows[older.id]["finding_count"] is None  # no finding_view there
    # Nothing about the hidden engagement anywhere in the body.
    assert hidden.id not in r.text and "Secret Co" not in r.text and "SB-hidden" not in r.text
    assert set(body) == {"match_key", "items", "total"}
    assert body["total"] == 2  # counted among visible engagements only

    # A list cut at SEEN_BEFORE_MAX says how many match in all.
    from utils import work_queue
    work_queue_max = work_queue.SEEN_BEFORE_MAX
    work_queue.SEEN_BEFORE_MAX = 1
    try:
        body = (await client.get(f"/assets/{a.id}/seen-before")).json()
    finally:
        work_queue.SEEN_BEFORE_MAX = work_queue_max
    assert len(body["items"]) == 1 and body["total"] == 2

    # From the old engagement's copy, the current one shows up the same way.
    r = await client.get(f"/assets/{a_old.id}/seen-before")
    assert set(_rows(r.json())) == {here.id, older.id}


@pytest.mark.parametrize("raw,key", [
    ("10.0.0.5", "10.0.0.5"),
    (" 10.0.0.5:443 ", "10.0.0.5"),
    ("https://10.0.0.5:8443/login?x=1", "10.0.0.5"),
    ("HTTP://admin@Web01.Corp.Local/", "web01.corp.local"),
    ("web01.corp.local.", "web01.corp.local"),
    ("web01.corp.local:22", "web01.corp.local"),
    ("[fe80::1]:443", "fe80::1"),
    ("fe80::1", "fe80::1"),            # IPv6: colons are not a port
    ("host:abc", "host:abc"),          # not a numeric port: kept
])
def test_host_key(raw, key):
    assert host_key(raw) == key


async def test_seen_before_matches_the_host_across_ports_urls_and_short_names(
        client, db_session, make_user, authenticate_as):
    """An IP matches with or without a port or URL; a short hostname matches
    its FQDN both ways; FQDNs of different domains, and IPs that only share
    a prefix, don't. The SQL and Python rules agree (each asset seen from
    the others)."""
    here = await _make_engagement(db_session, name="H-now")
    engs = {n: await _make_engagement(db_session, name=f"H-{n}") for n in
            ("ipport", "url", "ip", "fqdn", "short", "otherdomain", "otherip", "prefix")}
    a_ip = _asset(here, "10.0.0.5")
    a_web = _asset(here, "web01.corp.local")
    rows = {
        "ipport": _asset(engs["ipport"], "10.0.0.5:443"),
        "url": _asset(engs["url"], "https://10.0.0.5/login"),
        "ip": _asset(engs["ip"], "10.0.0.5"),
        "fqdn": _asset(engs["fqdn"], "WEB01.corp.local"),
        "short": _asset(engs["short"], "web01"),
        "otherdomain": _asset(engs["otherdomain"], "web01.other.com"),
        "otherip": _asset(engs["otherip"], "10.0.0.50"),
        "prefix": _asset(engs["prefix"], "10.0.0.5.example.com"),
    }
    db_session.add_all([a_ip, a_web, *rows.values()])
    await db_session.flush()
    user = await make_user()
    role = await _make_engagement_role(db_session, ["engagement_view", "asset_view"])
    for e in (here, *engs.values()):
        await _assign(db_session, user, e, role)
    authenticate_as(user)

    async def seen(asset):
        r = await client.get(f"/assets/{asset.id}/seen-before")
        assert r.status_code == 200, r.text
        return set(_rows(r.json()))

    assert await seen(a_ip) == {engs["ipport"].id, engs["url"].id, engs["ip"].id}
    assert (await client.get(f"/assets/{a_ip.id}/seen-before")).json()["match_key"] == "10.0.0.5"
    # A short name matches the FQDN; another domain's web01 doesn't.
    assert await seen(a_web) == {engs["fqdn"].id, engs["short"].id}
    # From the short name: every web01.* FQDN (the domain is unknown).
    assert await seen(rows["short"]) == {here.id, engs["fqdn"].id, engs["otherdomain"].id}
    # From a port / URL form, the plain IP and the other forms.
    assert await seen(rows["ipport"]) == {here.id, engs["url"].id, engs["ip"].id}


async def test_seen_before_needs_view_on_the_asset(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    a = _asset(eng, "10.0.0.5")
    db_session.add(a)
    await db_session.flush()
    authenticate_as(await make_user())
    assert (await client.get(f"/assets/{a.id}/seen-before")).status_code == 403
    assert (await client.get(f"/assets/{uuid.uuid4()}/seen-before")).status_code == 404


# ── My queue ────────────────────────────────────────────────────────────

async def test_my_queue_groups_and_access(client, db_session, make_user, authenticate_as):
    now = utcnow()
    me = await make_user()
    author = await make_user()
    mine = await _make_engagement(db_session, name="MQ-mine", end_date=now + timedelta(days=3))
    later = await _make_engagement(db_session, name="MQ-later", end_date=now + timedelta(days=30))
    no_view = await _make_engagement(db_session, name="MQ-noview", end_date=now + timedelta(days=2))
    member = await _make_engagement_role(db_session, ["engagement_view", "finding_view"])
    await _assign(db_session, me, mine, member)
    await _assign(db_session, me, later, member)
    # A member of no_view, but the role carries no finding_view / engagement_view.
    await _assign(db_session, me, no_view, await _make_engagement_role(db_session, ["note_view"]))

    waiting = await _make_finding(db_session, mine, title="Needs my review", status="IN_REVIEW",
                                  created_by=author.id, status_changed_at=now - timedelta(days=1))
    await _make_finding(db_session, mine, title="My own", status="IN_REVIEW", created_by=me.id)
    approved = await _make_finding(db_session, mine, title="Already approved", status="IN_REVIEW",
                                   created_by=author.id)
    db_session.add(FindingReview(id=str(uuid.uuid4()), finding_id=approved.id, reviewer_id=me.id, status="APPROVED"))
    await _make_finding(db_session, mine, title="Draft", status="OPEN", created_by=author.id)
    await _make_finding(db_session, no_view, title="Hidden review", status="IN_REVIEW", created_by=author.id)

    db_session.add_all([
        Notification(id=str(uuid.uuid4()), user_id=me.id, event_type="mention", title="@me in a note",
                     link=f"/engagements/{mine.id}?tab=notes", engagement_id=mine.id),
        Notification(id=str(uuid.uuid4()), user_id=me.id, event_type="mention", title="read one", is_read=True),
        Notification(id=str(uuid.uuid4()), user_id=me.id, event_type="finding_created", title="not a mention"),
        Notification(id=str(uuid.uuid4()), user_id=me.id, event_type="mention", title="lost access",
                     engagement_id=no_view.id),
        Notification(id=str(uuid.uuid4()), user_id=author.id, event_type="mention", title="someone else's"),
    ])
    await db_session.flush()
    authenticate_as(me)

    r = await client.get("/users/me/queue")
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["reviews"]["total"] == 1
    assert [i["title"] for i in q["reviews"]["items"]] == ["Needs my review"]
    assert q["reviews"]["items"][0]["link"] == f"/findings/{waiting.id}?engagementId={mine.id}"
    assert q["mentions"]["total"] == 1 and q["mentions"]["items"][0]["title"] == "@me in a note"
    assert [i["id"] for i in q["ending_soon"]["items"]] == [mine.id]
    assert q["template_reviews"] is None  # not a curator
    assert "Hidden review" not in r.text and "MQ-noview" not in r.text


async def test_my_queue_template_reviews_for_curators(client, db_session, make_user, authenticate_as):
    curator = await make_user()
    author = await make_user()
    await _grant(db_session, curator, "manage_finding_templates")
    db_session.add_all([
        FindingTemplate(id=str(uuid.uuid4()), title="Submitted tpl", description="d",
                        status=TemplateStatus.SUBMITTED, created_by=author.id),
        FindingTemplate(id=str(uuid.uuid4()), title="My submission", description="d",
                        status=TemplateStatus.SUBMITTED, created_by=curator.id),
        FindingTemplate(id=str(uuid.uuid4()), title="Draft tpl", description="d",
                        status=TemplateStatus.DRAFT, created_by=author.id),
    ])
    await db_session.flush()
    authenticate_as(curator)
    tr = (await client.get("/users/me/queue")).json()["template_reviews"]
    titles = [i["title"] for i in tr["items"]]
    assert "Submitted tpl" in titles and "My submission" not in titles and "Draft tpl" not in titles
    item = next(i for i in tr["items"] if i["title"] == "Submitted tpl")
    assert item["library"] == "finding" and item["link"].startswith("/templates/findings/")

    authenticate_as(author)  # no manage permission: no template group at all
    assert (await client.get("/users/me/queue")).json()["template_reviews"] is None


async def test_my_queue_read_only_admin_gets_no_reviews(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    auditor = await make_user(role="read_only_admin")
    await _assign(db_session, auditor, eng, await _make_engagement_role(db_session, ["finding_view"]))
    await _make_finding(db_session, eng, status="IN_REVIEW")
    authenticate_as(auditor)
    assert (await client.get("/users/me/queue")).json()["reviews"]["total"] == 0
