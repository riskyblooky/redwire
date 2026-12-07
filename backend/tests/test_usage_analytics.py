"""Anonymous usage analytics: what is accepted, that nothing identifies a
person, the additive write path, people counts, and the admin gates."""

from __future__ import annotations

import random
import string
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from models.usage import UsageDaily
from tests.factories import _grant
from utils import usage_analytics as ua


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    """Own Redis keys per test, so tests never touch a running instance's
    people counts (or each other's), and are cleaned up after. The async
    Redis client is per event loop, so each test starts a new one."""
    from utils import cluster
    prefix = f"rw:usage-test:{uuid.uuid4().hex[:8]}:"
    monkeypatch.setattr(ua, "_HLL_PREFIX", prefix + "hll:")
    monkeypatch.setattr(ua, "_SALT_KEY", prefix + "salt")
    monkeypatch.setattr(ua, "_salt_cache", (0.0, None))
    cluster.reset_clients()
    ua._buffer.clear()
    ua._keys_today = (None, set())
    ua.forget_enabled()
    yield
    ua._buffer.clear()
    ua.forget_enabled()
    cluster.reset_clients()
    r = cluster.sync_redis()
    if r is not None:
        keys = list(r.scan_iter(match=prefix + "*", count=500))
        if keys:
            r.delete(*keys)
    cluster.reset_clients()


async def _enable(db, on=True):
    from models.auth_settings import set_auth_setting
    await set_auth_setting(db, ua.SETTING_ENABLED, "true" if on else "false")
    await db.flush()
    ua.forget_enabled()


async def _rows(db):
    return (await db.execute(select(UsageDaily).order_by(UsageDaily.feature_key))).scalars().all()


def _word(n=10):
    return "".join(random.choice(string.ascii_lowercase) for _ in range(n))


# ── Names ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", [
    "page.engagement.vault", "report.generate.pdf", "ui.command_palette.open", "page.admin.api_tokens",
    "page.plugin.shodan_enricher", "finding.cvss4.score",
])
def test_feature_names_accepted(key):
    assert ua.valid_key(key)


@pytest.mark.parametrize("key", [
    "page",                                         # one segment
    "Page.Engagement",                              # upper case
    "finding.detail.3f2a9c1e",                      # hex id piece
    "finding." + str(uuid.uuid4()),                 # uuid
    "engagement.2026.q4",                           # a number run
    "https://redwire.lol/findings",                 # url
    "finding.SQL injection in login",               # a title
    "a." + "b" * 70,                                # too long
    "a.b.c.d.e.f",                                  # too deep
    "_active.x",                                    # internal names can't be sent
    None, 5,
])
def test_data_shaped_names_rejected(key):
    assert not ua.valid_key(key)


def test_batch_drops_bad_entries_and_caps_counts():
    taken = ua.accept([
        {"k": "page.dashboard", "t": "VIEW"},
        {"k": "report.generate.pdf", "t": "CLICK", "n": 5000},
        {"k": "finding." + str(uuid.uuid4()), "t": "VIEW"},
        {"k": "page.dashboard", "t": "HOVER"},
        {"k": "page.dashboard", "t": "VIEW", "n": 0},
        {"k": "page.dashboard", "t": "VIEW", "n": True},
    ])
    assert taken == ["page.dashboard", "report.generate.pdf"]
    assert sorted((k, kind, n) for (_d, k, kind), n in ua._buffer.items()) == [
        ("page.dashboard", "VIEW", 1), ("report.generate.pdf", "CLICK", ua.MAX_COUNT_PER_EVENT)]


def test_daily_key_cap(monkeypatch):
    monkeypatch.setattr(ua, "MAX_KEYS_PER_DAY", 2)
    assert ua.accept([{"k": f"a.{_word()}", "t": "VIEW"} for _ in range(3)]).__len__() == 2


def test_table_has_no_way_to_name_a_person():
    cols = set(UsageDaily.__table__.columns.keys())
    assert cols == {"id", "day", "feature_key", "kind", "events", "users_1d", "users_7d", "users_30d"}


# ── Ingest endpoint ─────────────────────────────────────────────────────────

async def test_nothing_kept_while_off(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user())
    assert (await client.get("/usage/config")).json() == {"enabled": False}
    r = await client.post("/usage/events", json={"events": [{"k": "page.dashboard", "t": "VIEW"}]})
    assert r.status_code == 204
    assert ua._buffer == {}


async def test_counts_add_up_across_flushes(client, db_session, make_user, authenticate_as):
    await _enable(db_session)
    authenticate_as(await make_user())
    assert (await client.get("/usage/config")).json() == {"enabled": True}
    for _ in range(2):
        r = await client.post("/usage/events", json={"events": [
            {"k": "page.dashboard", "t": "VIEW", "n": 3}, {"k": "report.generate.pdf", "t": "CLICK"}]})
        assert r.status_code == 204
        await ua.flush_into(db_session)        # as two workers' flushes: additive
    got = {(r.feature_key, r.kind): r.events for r in await _rows(db_session)}
    assert got == {("page.dashboard", "VIEW"): 6, ("report.generate.pdf", "CLICK"): 2}


async def test_unknown_shapes_refused_by_the_schema(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    r = await client.post("/usage/events", json={"events": [{"k": "page.dashboard", "t": "VIEW", "url": "/x"}]})
    assert r.status_code == 204  # extra fields are ignored, never stored
    r = await client.post("/usage/events", json={"events": [{"k": "x" * 65, "t": "VIEW"}]})
    assert r.status_code == 422


# ── People counts ───────────────────────────────────────────────────────────

async def _redis_or_skip():
    from utils.cluster import async_redis
    r = await async_redis()
    if r is None:
        pytest.skip("Redis not reachable")
    return r


async def test_people_counted_not_named():
    r = await _redis_or_skip()
    solo, team = f"t.{_word()}", f"t.{_word()}"
    try:
        one = str(uuid.uuid4())
        for _ in range(100):
            await ua.count_person(one, [solo])
        for _ in range(20):
            await ua.count_person(str(uuid.uuid4()), [team])
        live = await ua._live_people([solo, team])
        assert live[solo] == (1, 1) and live[team] == (20, 20)
        # The same person on another day counts once over 7 / 30 days.
        day = ua.today() - timedelta(days=3)
        anon = __import__("hmac").new(await ua._salt(r), one.encode(), "sha256").hexdigest()[:32]
        await r.pfadd(ua._hll(day, solo), anon)
        assert (await ua._live_people([solo]))[solo] == (1, 1)
        # What Redis holds is a sketch, not the id.
        raw = await r.get(ua._hll(ua.today(), solo))
        assert one.encode() not in raw
    finally:
        await r.delete(*[ua._hll(ua.today() - timedelta(days=i), k) for i in range(4) for k in (solo, team)])


async def test_people_rolled_into_the_table(db_session):
    r = await _redis_or_skip()
    key = f"t.{_word()}"

    class _Factory:
        def __call__(self):
            return self

        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False

    try:
        ua.accept([{"k": key, "t": "CLICK", "n": 7}])
        await ua.flush_into(db_session)
        for _ in range(3):
            await ua.count_person(str(uuid.uuid4()), [key])
        await ua.roll_up_people(_Factory(), days=[ua.today()])
        row = (await db_session.execute(select(UsageDaily).where(UsageDaily.feature_key == key))).scalar_one()
        assert (row.events, row.users_1d, row.users_7d, row.users_30d) == (7, 3, 3, 3)
        active = (await db_session.execute(select(UsageDaily).where(
            UsageDaily.feature_key == ua.ACTIVE_KEY, UsageDaily.day == ua.today()))).scalar_one()
        assert active.kind == "ACTIVE" and active.users_1d >= 3
    finally:
        await r.delete(ua._hll(ua.today(), key))


# ── Admin ───────────────────────────────────────────────────────────────────

async def test_admin_gates(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user())
    assert (await client.get("/admin/usage/summary")).status_code == 403
    assert (await client.put("/admin/usage/settings", json={"enabled": True})).status_code == 403
    assert (await client.post("/admin/usage/purge")).status_code == 403

    viewer = await make_user()
    await _grant(db_session, viewer, "view_usage_analytics")
    authenticate_as(viewer)
    assert (await client.get("/admin/usage/summary?days=7")).status_code == 200
    assert (await client.get("/admin/usage/settings")).status_code == 200
    assert (await client.put("/admin/usage/settings", json={"enabled": True})).status_code == 403
    assert (await client.post("/admin/usage/purge")).status_code == 403

    mgr = await make_user()
    await _grant(db_session, mgr, "manage_site_settings")
    authenticate_as(mgr)
    r = await client.put("/admin/usage/settings", json={"enabled": True, "retention_days": 365})
    assert r.status_code == 200 and r.json() == {"enabled": True, "retention_days": 365}
    assert (await client.get("/usage/config")).json() == {"enabled": True}
    assert (await client.get("/admin/usage/summary")).status_code == 200


async def test_summary_shape(client, db_session, make_user, authenticate_as):
    await _enable(db_session)
    authenticate_as(await make_user(role="admin"))
    await client.post("/usage/events", json={"events": [{"k": "page.calendar", "t": "VIEW", "n": 4}]})
    db_session.add(UsageDaily(day=ua.today() - timedelta(days=20), feature_key="page.calendar", kind="VIEW", events=6))
    await db_session.flush()
    body = (await client.get("/admin/usage/summary?days=30")).json()
    (cal,) = [f for f in body["features"] if f["key"] == "page.calendar"]
    assert cal["events"] == 10 and cal["last_day"] == ua.today().isoformat()
    assert len(cal["weekly"]) == 12 and cal["weekly"][-1] == 4 and sum(cal["weekly"]) == 10
    body7 = (await client.get("/admin/usage/summary?days=7")).json()
    assert [f["events"] for f in body7["features"] if f["key"] == "page.calendar"] == [4]


async def test_retention_and_purge(client, db_session, make_user, authenticate_as):
    old = UsageDaily(day=ua.today() - timedelta(days=800), feature_key="page.old", kind="VIEW", events=1)
    new = UsageDaily(day=ua.today(), feature_key="page.new", kind="VIEW", events=1)
    db_session.add_all([old, new])
    await db_session.flush()
    assert await ua.prune(db_session) == 1
    assert [r.feature_key for r in await _rows(db_session)] == ["page.new"]

    authenticate_as(await make_user(role="admin"))
    r = await client.post("/admin/usage/purge")
    assert r.status_code == 200 and r.json()["deleted_rows"] == 1
    assert await _rows(db_session) == []
