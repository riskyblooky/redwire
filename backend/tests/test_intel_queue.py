"""Intel as a working queue: feed health recorded by the refresh job,
disabled feeds skipped, team-wide review state with bulk marking, the
feed_id filter, "create finding from this" (normal finding_create gate plus
intel_edit for the link), and the optional retention purge.

No real feed is fetched: ``_fetch`` and the outbound-URL check are patched."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from models.associations import IntelItemFinding
from models.discussion import ActivityLog
from models.finding import Finding
from models.intel_feed import IntelFeed
from models.intel_item import IntelItem, IntelReviewStatus
from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role, _make_finding

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>First {tag}</title><link>https://x.invalid/{tag}/1</link></item>
<item><title>Second {tag}</title><link>https://x.invalid/{tag}/2</link></item>
</channel></rss>"""


def u() -> str:
    return str(uuid.uuid4())


def _resp(status: int, body: str = "") -> httpx.Response:
    return httpx.Response(status, content=body.encode(), headers={"content-type": "application/rss+xml"},
                          request=httpx.Request("GET", "https://x.invalid"))


@pytest.fixture
def fake_feeds(monkeypatch):
    """Patch the fetch: ``responses[url]`` is an httpx.Response or an
    exception to raise. Records the URLs fetched."""
    import utils.intel_refresh as R
    responses: dict = {}
    fetched: list[str] = []

    async def fake_fetch(client, feed):
        fetched.append(feed.url)
        r = responses[feed.url]
        if isinstance(r, Exception):
            raise r
        return r

    async def ok(url):
        return None

    monkeypatch.setattr(R, "_fetch", fake_fetch)
    monkeypatch.setattr(R, "validate_outbound_url", ok)
    return responses, fetched


async def _feed(db, **kw) -> IntelFeed:
    tag = uuid.uuid4().hex[:8]
    feed = IntelFeed(id=u(), name=f"feed {tag}", url=f"https://x.invalid/{tag}.xml", feed_type="RSS", **kw)
    db.add(feed)
    await db.flush()
    return feed


async def _item(db, **kw) -> IntelItem:
    fields = dict(id=u(), title=f"item {uuid.uuid4().hex[:8]}", item_type="OTHER")
    fields.update(kw)
    item = IntelItem(**fields)
    db.add(item)
    await db.flush()
    return item


# ── Feed health ─────────────────────────────────────────────────

async def test_refresh_records_success_and_failure(client, db_session, make_user, authenticate_as, fake_feeds):
    from utils.intel_refresh import refresh_enabled_feeds
    responses, _ = fake_feeds
    good, forbidden, broken = await _feed(db_session), await _feed(db_session), await _feed(db_session)
    tag = uuid.uuid4().hex[:8]
    responses[good.url] = _resp(200, RSS.format(tag=tag))
    responses[forbidden.url] = _resp(403)
    responses[broken.url] = httpx.ConnectError("connection refused")

    new, _ = await refresh_enabled_feeds(db_session)
    assert new >= 2
    for f in (good, forbidden, broken):
        await db_session.refresh(f)
    assert good.last_fetched_at is not None and good.last_error is None
    assert forbidden.last_fetched_at is None
    assert forbidden.last_error == "HTTP 403 Forbidden" and forbidden.last_error_at is not None
    assert "ConnectError" in broken.last_error and "connection refused" in broken.last_error

    items = (await db_session.execute(select(IntelItem).where(IntelItem.feed_id == good.id))).scalars().all()
    assert len(items) == 2 and {i.review_status for i in items} == {IntelReviewStatus.NEW}

    authenticate_as(await make_user(role="admin"))
    feeds = {f["id"]: f for f in (await client.get("/intel/feeds")).json()}
    assert feeds[good.id]["item_count"] == 2 and feeds[good.id]["last_fetched_at"]
    assert feeds[forbidden.id]["item_count"] == 0
    assert feeds[forbidden.id]["last_error"] == "HTTP 403 Forbidden" and feeds[forbidden.id]["last_error_at"]

    # A later success keeps the old error (the UI compares the two times).
    responses[forbidden.url] = _resp(200, RSS.format(tag=uuid.uuid4().hex[:8]))
    await refresh_enabled_feeds(db_session)
    await db_session.refresh(forbidden)
    assert forbidden.last_fetched_at > forbidden.last_error_at
    assert forbidden.last_error == "HTTP 403 Forbidden"


async def test_disabled_feeds_are_not_fetched(db_session, fake_feeds):
    from utils.intel_refresh import refresh_enabled_feeds
    responses, fetched = fake_feeds
    on, off = await _feed(db_session), await _feed(db_session, enabled=False)
    responses[on.url] = _resp(200, RSS.format(tag=uuid.uuid4().hex[:8]))
    await refresh_enabled_feeds(db_session)
    assert on.url in fetched and off.url not in fetched
    await db_session.refresh(off)
    assert off.last_fetched_at is None and off.last_error is None


async def test_feed_edit_and_disable_are_logged(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    feed = await _feed(db_session)
    await db_session.commit()
    authenticate_as(admin)
    r = await client.put(f"/intel/feeds/{feed.id}", json={"enabled": False, "name": "renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is False and r.json()["name"] == "renamed" and r.json()["item_count"] == 0
    log = (await db_session.execute(select(ActivityLog).where(ActivityLog.resource_id == feed.id))).scalars().all()
    assert [(e.action, e.resource_type) for e in log] == [("updated_intel_feed", "intel_feed")]
    assert "enabled" in log[0].details and "disabled" in log[0].details


# ── Review state ────────────────────────────────────────────────

async def test_bulk_review_and_status_filter(client, db_session, make_user, authenticate_as):
    tag = uuid.uuid4().hex
    a, b, c = [await _item(db_session, title=f"{n} {tag}") for n in "abc"]
    user = await make_user()
    await _grant(db_session, user, "intel_view", "intel_edit")
    await db_session.commit()
    authenticate_as(user)

    r = await client.post("/intel/items/review-status",
                          json={"intel_item_ids": [a.id, b.id], "review_status": "REVIEWED"})
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 2, "review_status": "REVIEWED"}
    detail = (await client.get(f"/intel/items/{a.id}")).json()
    assert detail["review_status"] == "REVIEWED" and detail["reviewed_by"] == user.id
    assert detail["reviewed_by_username"] == user.username and detail["reviewed_at"]

    new = (await client.get("/intel/items", params={"q": tag, "review_status": "NEW"})).json()
    assert [i["id"] for i in new["items"]] == [c.id]
    both = (await client.get("/intel/items", params=[("q", tag), ("review_status", "NEW"),
                                                     ("review_status", "REVIEWED")])).json()
    assert both["total"] == 3
    assert (await client.get("/intel/items", params={"review_status": "BOGUS"})).status_code == 422

    # Back to NEW clears the reviewer; a no-op change counts nothing.
    r = await client.post("/intel/items/review-status", json={"intel_item_ids": [a.id, c.id], "review_status": "NEW"})
    assert r.json()["updated"] == 1
    await db_session.refresh(a)
    assert a.review_status == IntelReviewStatus.NEW and a.reviewed_by is None and a.reviewed_at is None

    logs = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "intel_review_status_changed", ActivityLog.user_id == user.id))).scalars().all()
    assert len(logs) == 2  # one per request, the bulk one naming both items
    bulk = next(e for e in logs if e.resource_name == "2 intel items")
    assert a.id in bulk.details and b.id in bulk.details


async def test_review_validates_every_id_and_caps_the_batch(client, db_session, make_user, authenticate_as):
    a = await _item(db_session)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post("/intel/items/review-status",
                          json={"intel_item_ids": [a.id, u()], "review_status": "DISMISSED"})
    assert r.status_code == 404
    await db_session.refresh(a)
    assert a.review_status == IntelReviewStatus.NEW  # nothing changed
    from schemas.intel import MAX_REVIEW_BATCH
    too_many = [u() for _ in range(MAX_REVIEW_BATCH + 1)]
    assert (await client.post("/intel/items/review-status",
                              json={"intel_item_ids": too_many, "review_status": "DISMISSED"})).status_code == 422
    assert (await client.post("/intel/items/review-status",
                              json={"intel_item_ids": [], "review_status": "DISMISSED"})).status_code == 422


async def test_review_needs_intel_edit(client, db_session, make_user, authenticate_as):
    a = await _item(db_session)
    viewer = await make_user()
    await _grant(db_session, viewer, "intel_view")
    await db_session.commit()
    authenticate_as(viewer)
    r = await client.post("/intel/items/review-status", json={"intel_item_ids": [a.id], "review_status": "REVIEWED"})
    assert r.status_code == 403


async def test_manual_items_arrive_new(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/intel/items", json={"title": "manual"})
    assert r.status_code == 201 and r.json()["review_status"] == "NEW"


# ── feed_id filter ──────────────────────────────────────────────

async def test_feed_id_filter(client, db_session, make_user, authenticate_as):
    tag = uuid.uuid4().hex
    f1, f2 = await _feed(db_session), await _feed(db_session)
    i1 = await _item(db_session, title=f"one {tag}", feed_id=f1.id, source_url="https://x.invalid/1")
    i2 = await _item(db_session, title=f"two {tag}", feed_id=f2.id, source_url="https://x.invalid/2")
    im = await _item(db_session, title=f"manual {tag}")
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))

    async def ids(*feed_ids):
        params = [("q", tag)] + [("feed_id", f) for f in feed_ids]
        return {i["id"] for i in (await client.get("/intel/items", params=params)).json()["items"]}
    assert await ids(f1.id) == {i1.id}
    assert await ids(f1.id, f2.id) == {i1.id, i2.id}
    assert await ids("manual") == {im.id}
    assert await ids("manual", f2.id) == {im.id, i2.id}
    assert await ids() == {i1.id, i2.id, im.id}


# ── Create finding from intel ───────────────────────────────────

async def _finding_maker(db, make_user, *, intel_edit: bool, finding_create: bool):
    eng = await _make_engagement(db)
    user = await make_user()
    perms = ["engagement_view", "finding_view"] + (["finding_create"] if finding_create else [])
    await _assign(db, user, eng, await _make_engagement_role(db, perms))
    await _grant(db, user, "intel_view", *(["intel_edit"] if intel_edit else []))
    return eng, user


def _body(eng, item, title="From intel"):
    return {"engagement_id": eng.id, "title": title, "description": "d", "severity": "HIGH",
            "intel_item_id": item.id}


async def test_create_finding_from_intel_links_and_reviews(client, db_session, make_user, authenticate_as):
    item = await _item(db_session)
    eng, user = await _finding_maker(db_session, make_user, intel_edit=True, finding_create=True)
    await db_session.commit()
    authenticate_as(user)
    r = await client.post("/findings", json=_body(eng, item))
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    link = (await db_session.execute(select(IntelItemFinding).where(
        IntelItemFinding.intel_item_id == item.id, IntelItemFinding.finding_id == fid))).scalar_one_or_none()
    assert link is not None
    await db_session.refresh(item)
    assert item.review_status == IntelReviewStatus.REVIEWED and item.reviewed_by == user.id
    detail = (await client.get(f"/intel/items/{item.id}")).json()
    assert [f["id"] for f in detail["linked_findings"]] == [fid]


async def test_create_finding_from_intel_needs_intel_edit(client, db_session, make_user, authenticate_as):
    item = await _item(db_session)
    title = f"nope {uuid.uuid4().hex}"
    eng, user = await _finding_maker(db_session, make_user, intel_edit=False, finding_create=True)
    await db_session.commit()
    authenticate_as(user)
    assert (await client.post("/findings", json=_body(eng, item, title))).status_code == 403
    assert (await db_session.execute(select(Finding).where(Finding.title == title))).first() is None
    # Without the intel link the same user creates the finding normally.
    body = _body(eng, item, title)
    del body["intel_item_id"]
    assert (await client.post("/findings", json=body)).status_code == 201


async def test_create_finding_from_intel_needs_finding_create(client, db_session, make_user, authenticate_as):
    item = await _item(db_session)
    eng, user = await _finding_maker(db_session, make_user, intel_edit=True, finding_create=False)
    await db_session.commit()
    authenticate_as(user)
    assert (await client.post("/findings", json=_body(eng, item))).status_code == 403
    assert (await db_session.execute(select(IntelItemFinding).where(
        IntelItemFinding.intel_item_id == item.id))).first() is None


async def test_create_finding_from_missing_intel_item(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    body = {"engagement_id": eng.id, "title": "x", "description": "d", "severity": "LOW", "intel_item_id": u()}
    assert (await client.post("/findings", json=body)).status_code == 400


# ── Retention ───────────────────────────────────────────────────

async def test_retention_purges_only_old_unlinked_triaged_items(client, db_session, make_user, authenticate_as,
                                                               fake_feeds):
    from utils.intel_refresh import refresh_enabled_feeds
    responses, _ = fake_feeds
    feed = await _feed(db_session)
    tag = uuid.uuid4().hex[:8]
    responses[feed.url] = _resp(200, RSS.format(tag=tag))
    old = datetime.utcnow() - timedelta(days=40)
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)

    def mk(status, url, when=old):
        return _item(db_session, feed_id=feed.id, source_url=url, review_status=status, reviewed_at=when,
                     created_at=when)
    gone = await mk(IntelReviewStatus.DISMISSED, "https://x.invalid/old-dismissed")
    gone2 = await mk(IntelReviewStatus.REVIEWED, "https://x.invalid/old-reviewed")
    still_new = await mk(IntelReviewStatus.NEW, "https://x.invalid/old-new")
    recent = await mk(IntelReviewStatus.DISMISSED, "https://x.invalid/recent", when=datetime.utcnow())
    linked = await mk(IntelReviewStatus.DISMISSED, "https://x.invalid/linked")
    in_feed = await mk(IntelReviewStatus.DISMISSED, f"https://x.invalid/{tag}/1")  # still served by the feed
    db_session.add(IntelItemFinding(intel_item_id=linked.id, finding_id=f.id))
    admin = await make_user(role="admin")
    await db_session.commit()
    keep = {still_new.id, recent.id, linked.id, in_feed.id}

    # Off by default: nothing goes.
    await refresh_enabled_feeds(db_session)
    left = set((await db_session.execute(select(IntelItem.id).where(IntelItem.feed_id == feed.id))).scalars())
    assert {gone.id, gone2.id} | keep <= left

    authenticate_as(admin)
    r = await client.put("/intel/settings", json={"retention_days": 30})
    assert r.status_code == 200 and r.json() == {"retention_days": 30}
    assert (await client.get("/intel/settings")).json() == {"retention_days": 30}
    await refresh_enabled_feeds(db_session)
    left = set((await db_session.execute(select(IntelItem.id).where(IntelItem.feed_id == feed.id))).scalars())
    assert keep <= left and not ({gone.id, gone2.id} & left)


async def test_retention_setting_needs_manage_site_settings(client, db_session, make_user, authenticate_as):
    user = await make_user()
    await _grant(db_session, user, "intel_view", "intel_edit", "intel_manage_feeds")
    await db_session.commit()
    authenticate_as(user)
    assert (await client.get("/intel/settings")).status_code == 200
    assert (await client.put("/intel/settings", json={"retention_days": 7})).status_code == 403
    assert (await client.put("/intel/settings", json={"retention_days": -1})).status_code in (403, 422)


# ── Review by filter ────────────────────────────────────────────

async def test_review_by_filter_is_scoped_exactly(client, db_session, make_user, authenticate_as):
    tag = uuid.uuid4().hex
    f1, f2 = await _feed(db_session), await _feed(db_session)
    hit1 = await _item(db_session, title=f"hit one {tag}", feed_id=f1.id, source_url="https://x.invalid/h1")
    hit2 = await _item(db_session, title=f"hit two {tag}", feed_id=f1.id, source_url="https://x.invalid/h2",
                       severity="HIGH")
    other_feed = await _item(db_session, title=f"other feed {tag}", feed_id=f2.id, source_url="https://x.invalid/o")
    no_match = await _item(db_session, title=f"unrelated {uuid.uuid4().hex}", feed_id=f1.id,
                           source_url="https://x.invalid/u")
    already = await _item(db_session, title=f"done {tag}", feed_id=f1.id, source_url="https://x.invalid/d",
                          review_status=IntelReviewStatus.REVIEWED)
    user = await make_user()
    await _grant(db_session, user, "intel_view", "intel_edit")
    await db_session.commit()
    authenticate_as(user)

    flt = {"q": f"  {tag} ", "feed_id": [f1.id], "review_status": ["NEW"]}
    listed = (await client.get("/intel/items", params=[("q", tag), ("feed_id", f1.id),
                                                       ("review_status", "NEW")])).json()
    r = await client.post("/intel/items/review-status/by-filter", json={"filter": flt, "review_status": "DISMISSED"})
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 2, "review_status": "DISMISSED"} and listed["total"] == 2
    for i in (hit1, hit2, other_feed, no_match, already):
        await db_session.refresh(i)
    assert hit1.review_status == hit2.review_status == IntelReviewStatus.DISMISSED
    assert hit1.reviewed_by == user.id and hit1.reviewed_at is not None
    assert other_feed.review_status == no_match.review_status == IntelReviewStatus.NEW
    assert already.review_status == IntelReviewStatus.REVIEWED

    # Severity narrows too; a re-run changes nothing.
    r = await client.post("/intel/items/review-status/by-filter",
                          json={"filter": {"q": tag, "severity": ["HIGH"]}, "review_status": "NEW"})
    assert r.json()["updated"] == 1
    await db_session.refresh(hit2)
    await db_session.refresh(hit1)
    assert hit2.review_status == IntelReviewStatus.NEW and hit2.reviewed_by is None
    assert hit1.review_status == IntelReviewStatus.DISMISSED

    logs = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "intel_review_status_changed", ActivityLog.user_id == user.id))).scalars().all()
    assert len(logs) == 2
    first = next(e for e in logs if "dismissed" in e.details)
    assert first.resource_name == "2 intel items" and f1.id in first.details and tag in first.details


async def test_review_by_filter_manual_feed_filter(client, db_session, make_user, authenticate_as):
    tag = uuid.uuid4().hex
    feed = await _feed(db_session)
    manual = await _item(db_session, title=f"m {tag}")
    fed = await _item(db_session, title=f"f {tag}", feed_id=feed.id, source_url="https://x.invalid/f")
    authenticate_as(await make_user(role="admin"))
    await db_session.commit()
    r = await client.post("/intel/items/review-status/by-filter",
                          json={"filter": {"q": tag, "feed_id": ["manual"]}, "review_status": "REVIEWED"})
    assert r.json()["updated"] == 1
    await db_session.refresh(manual)
    await db_session.refresh(fed)
    assert manual.review_status == IntelReviewStatus.REVIEWED and fed.review_status == IntelReviewStatus.NEW


async def test_review_by_filter_needs_intel_edit(client, db_session, make_user, authenticate_as):
    tag = uuid.uuid4().hex
    item = await _item(db_session, title=f"x {tag}")
    viewer = await make_user()
    await _grant(db_session, viewer, "intel_view")
    await db_session.commit()
    authenticate_as(viewer)
    r = await client.post("/intel/items/review-status/by-filter",
                          json={"filter": {"q": tag}, "review_status": "DISMISSED"})
    assert r.status_code == 403
    await db_session.refresh(item)
    assert item.review_status == IntelReviewStatus.NEW
