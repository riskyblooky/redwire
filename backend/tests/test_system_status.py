"""GET /admin/system-status (Admin → About): permission gate, response
contract, per-probe thresholds with the external probes mocked, the backup
marker written by scripts/backup.sh, and probe timeouts."""

from __future__ import annotations

import asyncio
import json
from collections import namedtuple
from datetime import datetime, timedelta

import pytest

from tests.factories import _grant
from utils import backup_marker as bm
from utils import system_status as ss

URL = "/admin/system-status"
KEYS = ["version", "migrations", "database", "object_store", "disk", "redis", "tls", "backup"]
Usage = namedtuple("Usage", "total used free")


@pytest.fixture
def probes(monkeypatch):
    """The probes that leave the process, healthy by default. A test changes
    ``state[...]`` to steer them."""
    state = {
        "buckets": [{"bucket": "redwire-evidence", "objects": 3, "bytes": 3072, "truncated": False}],
        "disks": [("Docker data disk", Usage(100 * 2**30, 50 * 2**30, 50 * 2**30))],
        "tls": (90, "R11", False),
        "redis": {"used_memory": 10 * 2**20, "used_memory_peak": 12 * 2**20, "maxmemory": 0},
        "calls": 0,
    }

    def _list(*_a, **_k):
        state["calls"] += 1
        if isinstance(state["buckets"], Exception):
            raise state["buckets"]
        return state["buckets"]

    class _Redis:
        async def ping(self):
            return True

        async def info(self, _section):
            return state["redis"]

    async def _async_redis():
        return state.get("redis_client", _Redis())

    import routers.security_center as sc
    import utils.cluster as cluster
    monkeypatch.setattr(ss, "list_buckets_usage", _list)
    monkeypatch.setattr(ss, "_disk_usage", lambda: state["disks"])
    monkeypatch.setattr(sc, "_tls_cert_days", lambda host: state["tls"])
    monkeypatch.setattr(cluster, "async_redis", _async_redis)
    monkeypatch.setattr(ss, "expected_heads", lambda: ("a3c71e9b5d24",))
    ss._store_cache.update(at=0.0, data=None)
    yield state
    ss._store_cache.update(at=0.0, data=None)


async def _status(client, make_user, authenticate_as, **params):
    authenticate_as(await make_user(role="admin"))
    r = await client.get(URL, params=params)
    assert r.status_code == 200, r.text
    body = r.json()
    return body, {i["key"]: i for i in body["items"]}


async def _marker(db, key, *, days_ago: float, **extra):
    from models.auth_settings import set_auth_setting
    at = (datetime.utcnow() - timedelta(days=days_ago)).isoformat()
    await set_auth_setting(db, key, json.dumps({"at": at, "name": "20261201T033000Z", **extra}))
    await db.flush()


# ── Route shape & permission gate ───────────────────────────────────────────

def test_route_and_openapi():
    import main
    op = main.app.openapi()["paths"][URL]["get"]
    assert op["tags"] == ["system-status"]
    assert op["description"].strip()
    assert op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/SystemStatus")
    assert [p["name"] for p in op.get("parameters", [])] == ["refresh"]
    assert "system-status" in {t["name"] for t in main.openapi_tags}


async def test_unauthenticated_refused(client):
    assert (await client.get(URL)).status_code == 401


@pytest.mark.parametrize("role", ["operator", "team_lead", "read_only"])
async def test_non_admin_roles_refused(client, make_user, authenticate_as, probes, role):
    authenticate_as(await make_user(role=role))
    assert (await client.get(URL)).status_code == 403


@pytest.mark.parametrize("role", ["admin", "read_only_admin"])
async def test_admin_roles_allowed(client, make_user, authenticate_as, probes, role):
    authenticate_as(await make_user(role=role))
    assert (await client.get(URL)).status_code == 200


async def test_gated_on_site_settings_permission_not_role(client, db_session, make_user, authenticate_as, probes):
    holder = await make_user(role="operator")
    await _grant(db_session, holder, "manage_site_settings")
    authenticate_as(holder)
    assert (await client.get(URL)).status_code == 200

    other = await make_user(role="operator")
    await _grant(db_session, other, "view_security_center", "manage_users")
    authenticate_as(other)
    assert (await client.get(URL)).status_code == 403


# ── Response contract ───────────────────────────────────────────────────────

async def test_shape_all_healthy(client, make_user, authenticate_as, db_session, probes):
    await _marker(db_session, bm.KEY_BACKUP, days_ago=1, bytes=5 * 2**20)
    body, items = await _status(client, make_user, authenticate_as)
    assert set(body) == {"overall", "generated_at", "items"}
    assert body["generated_at"].endswith("Z")
    assert [i["key"] for i in body["items"]] == KEYS
    for i in body["items"]:
        assert set(i) == {"key", "label", "state", "summary", "details", "usage_pct"}
        assert i["state"] in ("ok", "warn", "fail", "unknown")
        assert all(set(d) == {"label", "value"} and isinstance(d["value"], str) for d in i["details"])
    # The test schema is built from metadata, without alembic_version.
    assert items["migrations"]["state"] == "unknown"
    assert all(items[k]["state"] == "ok" for k in KEYS if k != "migrations")
    assert body["overall"] == "ok"  # unknown doesn't raise it
    assert items["object_store"]["summary"] == "3 objects, 3.0 KB."
    assert items["disk"]["usage_pct"] == 50.0


async def test_no_paths_or_secrets_leak(client, make_user, authenticate_as, probes):
    import os
    body, _ = await _status(client, make_user, authenticate_as)
    raw = json.dumps(body)
    for secret in ("S3_SECRET_KEY", "REDIS_URL", "DATABASE_URL", "JWT_SECRET"):
        val = os.getenv(secret)
        if val:
            assert val not in raw
    assert "/app/uploads" not in raw and "backups/20" not in raw


# ── Thresholds ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("free_pct,state", [(50, "ok"), (10, "ok"), (9.9, "warn"), (5, "warn"), (4.9, "fail")])
def test_disk_thresholds(free_pct, state):
    assert ss.disk_state(free_pct) == state


@pytest.mark.parametrize("days,self_signed,state", [
    (90, False, "ok"), (30, False, "ok"), (29, False, "warn"), (90, True, "warn"),
    (14, False, "warn"), (13, False, "fail"), (-2, False, "fail")])
def test_tls_thresholds(days, self_signed, state):
    assert ss.tls_state(days, self_signed) == state


@pytest.mark.parametrize("age,state", [(None, "warn"), (0.5, "ok"), (7, "ok"), (7.5, "warn"), (30, "warn"), (31, "fail")])
def test_backup_thresholds(age, state):
    assert ss.backup_state(age) == state


async def test_low_disk_fails_overall(client, make_user, authenticate_as, db_session, probes):
    await _marker(db_session, bm.KEY_BACKUP, days_ago=1, bytes=1)
    probes["disks"] = [("a", Usage(100, 92, 8)), ("b", Usage(100, 97, 3))]
    body, items = await _status(client, make_user, authenticate_as)
    assert items["disk"]["state"] == "fail" and items["disk"]["usage_pct"] == 97.0
    assert len(items["disk"]["details"]) == 2
    assert body["overall"] == "fail"


async def test_expiring_tls_warns(client, make_user, authenticate_as, probes):
    probes["tls"] = (20, "R11", False)
    _, items = await _status(client, make_user, authenticate_as)
    assert items["tls"]["state"] == "warn" and "20 days" in items["tls"]["summary"]


async def test_tls_unreachable_is_unknown(client, make_user, authenticate_as, probes, monkeypatch):
    import routers.security_center as sc

    def _boom(host):
        raise OSError("no route")
    monkeypatch.setattr(sc, "_tls_cert_days", _boom)
    _, items = await _status(client, make_user, authenticate_as)
    assert items["tls"]["state"] == "unknown"


async def test_redis_down_fails(client, make_user, authenticate_as, probes, monkeypatch):
    import utils.cluster as cluster

    async def _none():
        return None
    monkeypatch.setattr(cluster, "async_redis", _none)
    body, items = await _status(client, make_user, authenticate_as)
    assert items["redis"]["state"] == "fail" and body["overall"] == "fail"


async def test_redis_near_maxmemory_warns(client, make_user, authenticate_as, probes):
    probes["redis"] = {"used_memory": 95, "used_memory_peak": 99, "maxmemory": 100}
    _, items = await _status(client, make_user, authenticate_as)
    assert items["redis"]["state"] == "warn" and items["redis"]["usage_pct"] == 95.0


async def test_object_store_unreachable_fails(client, make_user, authenticate_as, probes):
    probes["buckets"] = ConnectionError("refused")
    _, items = await _status(client, make_user, authenticate_as)
    assert items["object_store"]["state"] == "fail"


async def test_object_store_listing_cached_until_refresh(client, make_user, authenticate_as, probes):
    await _status(client, make_user, authenticate_as)
    await _status(client, make_user, authenticate_as)
    assert probes["calls"] == 1
    probes["buckets"] = [{"bucket": "b", "objects": 200_000, "bytes": 2**30, "truncated": True}]
    _, items = await _status(client, make_user, authenticate_as, refresh="true")
    assert probes["calls"] == 2
    assert items["object_store"]["summary"] == "200,000+ objects, 1.0 GB (partial count)."


async def test_hung_probe_reports_unknown(client, make_user, authenticate_as, probes, monkeypatch):
    async def _hang():
        await asyncio.sleep(10)
    monkeypatch.setattr(ss, "PROBE_TIMEOUT", 0.05)
    monkeypatch.setattr(ss, "redis_item", _hang)
    _, items = await _status(client, make_user, authenticate_as)
    assert items["redis"]["state"] == "unknown" and "No answer" in items["redis"]["summary"]


async def test_migration_mismatch_fails(db_session, probes, monkeypatch):
    from sqlalchemy import text
    await db_session.execute(text("create table alembic_version (version_num varchar(32) primary key)"))
    await db_session.execute(text("insert into alembic_version values ('0ld0ld0ld0ld')"))
    item = await ss.migrations_item(db_session)
    assert item["state"] == "fail"
    monkeypatch.setattr(ss, "expected_heads", lambda: ("0ld0ld0ld0ld",))
    assert (await ss.migrations_item(db_session))["state"] == "ok"


def test_expected_heads_reads_the_code():
    heads = ss.expected_heads()
    assert heads and all(len(h) >= 6 for h in heads)


# ── Backup marker ───────────────────────────────────────────────────────────

async def test_no_backup_recorded_warns(client, make_user, authenticate_as, probes):
    _, items = await _status(client, make_user, authenticate_as)
    assert items["backup"]["state"] == "warn"
    assert "--install-cron" in items["backup"]["summary"]


@pytest.mark.parametrize("days,state", [(2, "ok"), (8, "warn"), (40, "fail")])
async def test_backup_age(client, make_user, authenticate_as, db_session, probes, days, state):
    await _marker(db_session, bm.KEY_BACKUP, days_ago=days, bytes=2**30)
    _, items = await _status(client, make_user, authenticate_as)
    assert items["backup"]["state"] == state
    assert items["backup"]["details"][0]["value"].startswith("20261201T033000Z, 1.0 GB, ")


async def test_failed_restore_drill_warns(client, make_user, authenticate_as, db_session, probes):
    await _marker(db_session, bm.KEY_BACKUP, days_ago=1, bytes=1)
    await _marker(db_session, bm.KEY_VERIFY, days_ago=1, ok=False)
    await _marker(db_session, bm.KEY_BACKUP_DB, days_ago=0.1, bytes=1)
    _, items = await _status(client, make_user, authenticate_as)
    assert items["backup"]["state"] == "warn"
    assert [d["label"] for d in items["backup"]["details"]] == ["Full backup", "Database-only (pre-deploy)", "Restore drill"]


async def test_db_only_backup_doesnt_count_as_full(client, make_user, authenticate_as, db_session, probes):
    await _marker(db_session, bm.KEY_BACKUP_DB, days_ago=0.1, bytes=1)
    _, items = await _status(client, make_user, authenticate_as)
    assert items["backup"]["state"] == "warn"


async def test_unreadable_marker_reads_as_none(db_session):
    from models.auth_settings import set_auth_setting
    await set_auth_setting(db_session, bm.KEY_BACKUP, "not json")
    await db_session.flush()
    assert (await bm.read(db_session))[bm.KEY_BACKUP] is None


async def test_marker_record_roundtrip(db_session):
    key, value = bm._parse(["backup", "full", "20261215T033000Z", "42"])
    await bm.record(db_session, key, value)
    m = (await bm.read(db_session))[bm.KEY_BACKUP]
    assert m["name"] == "20261215T033000Z" and m["bytes"] == 42
    assert datetime.utcnow() - m["at"] < timedelta(minutes=1)


@pytest.mark.parametrize("argv", [
    [], ["backup", "full", "x"], ["backup", "weekly", "x", "1"], ["backup", "full", "../etc", "1"],
    ["backup", "full", "x", "-1"], ["backup", "full", "x", "big"], ["verify", "maybe", "x"],
    ["backup", "full", "a" * 65, "1"],
])
def test_marker_cli_refuses_bad_input(argv):
    with pytest.raises(ValueError):
        bm._parse(argv)


def test_marker_cli_kinds():
    assert bm._parse(["backup", "db", "20261215T033000Z-predeploy", "1"])[0] == bm.KEY_BACKUP_DB
    key, value = bm._parse(["verify", "failed", "20261215T033000Z"])
    assert key == bm.KEY_VERIFY and json.loads(value)["ok"] is False
