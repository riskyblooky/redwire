"""GET /plugins/health and the "restart required" state.

Each test boots a throwaway plugins directory through the real loader
(discover -> apply_persisted_states -> load_all -> mount_routes) and points
the live registry at it, so a "restart" is just booting again."""

from __future__ import annotations

import asyncio
import sys
import textwrap

import pytest
from fastapi import FastAPI

PID = "hp_probe"


def _write_plugin(root, pid=PID, version="1.0.0", init="", settings=""):
    d = root / pid
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.yaml").write_text(textwrap.dedent(f"""\
        name: "{pid} plugin"
        version: "{version}"
        provides:
          routes: true
          event_listeners: true
        """) + settings, encoding="utf-8")
    (d / "__init__.py").write_text(init or textwrap.dedent("""\
        async def _on_asset(event):
            pass

        def setup(app, event_bus, db_factory, manifest):
            event_bus.register("asset.created", _on_asset, plugin_id=manifest.id)
        """), encoding="utf-8")
    (d / "router.py").write_text(textwrap.dedent("""\
        from fastapi import APIRouter
        router = APIRouter()

        @router.get("/ping")
        async def ping():
            return {"pong": True}
        """), encoding="utf-8")
    return d


@pytest.fixture
def shared_session(db_session):
    class _Ctx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False
    return lambda: _Ctx()


@pytest.fixture
async def boot(tmp_path, monkeypatch, shared_session):
    """Boot the loader over tmp_path/plugins and make it the live registry."""
    from plugin_loader import PluginRegistry, plugin_registry
    from utils import plugin_health
    from utils.event_bus import event_bus
    from utils import cluster

    cluster.reset_clients()  # the cached client belongs to another test's loop
    root = tmp_path / "plugins"
    root.mkdir()
    booted: list[PluginRegistry] = []

    async def _boot(disable: tuple[str, ...] = ()):
        for reg in booted:  # the "old process" goes away
            for pid in reg.plugins:
                event_bus.unregister_plugin(pid)
                sys.modules.pop(f"plugins.{pid}", None)
                sys.modules.pop(f"plugins.{pid}.router", None)
        await asyncio.sleep(0.01)  # booted_at strictly after any earlier marker
        reg = PluginRegistry()
        reg.discover(str(root))
        await reg.apply_persisted_states(shared_session, quiet=True)
        for pid in disable:
            reg.plugins[pid].manifest.enabled = False
        reg.load_all(app=FastAPI(), event_bus=event_bus, db_factory=shared_session)
        reg.mount_routes(FastAPI())
        booted.append(reg)
        monkeypatch.setattr(plugin_registry, "plugins", reg.plugins)
        monkeypatch.setattr(plugin_registry, "_plugins_dir", reg._plugins_dir)
        monkeypatch.setattr(plugin_registry, "booted_at", reg.booted_at)
        return reg

    _boot.root = root
    plugin_health._reset_local_markers()
    yield _boot
    for reg in booted:
        for pid in reg.plugins:
            event_bus.unregister_plugin(pid)
            sys.modules.pop(f"plugins.{pid}", None)
            sys.modules.pop(f"plugins.{pid}.router", None)
    plugin_health._reset_local_markers()
    r = await cluster.async_redis()
    if r is not None:
        await r.hdel(plugin_health._MARKERS_KEY, PID)
    cluster.reset_clients()


@pytest.fixture
def quiet_bus(monkeypatch):
    from utils import ws_bus

    async def publish(kind, payload):
        return None
    monkeypatch.setattr(ws_bus.bus, "publish", publish)


def _entry(health, pid=PID):
    return next(p for p in health["plugins"] if p["id"] == pid)


async def test_health_gate(client, make_user, authenticate_as, boot):
    _write_plugin(boot.root)
    await boot()
    authenticate_as(await make_user(role="operator"))
    assert (await client.get("/plugins/health")).status_code == 403
    authenticate_as(await make_user(role="admin"))
    r = await client.get("/plugins/health")
    assert r.status_code == 200, r.text


async def test_health_shape_for_loaded_plugin(client, make_user, authenticate_as, boot):
    _write_plugin(boot.root)
    await boot()
    authenticate_as(await make_user(role="admin"))
    h = (await client.get("/plugins/health")).json()
    assert h["restart_required"] is False and h["pending"] == []
    assert h["booted_at"].endswith("Z")
    e = _entry(h)
    assert e["status"] == "loaded" and e["loaded"] and e["error"] is None
    assert e["routes"] == {"provided": True, "registered": True, "count": 1}
    assert e["event_handlers"] == {"provided": True, "count": 1, "events": ["asset.created"]}
    assert e["migrations"]["status"] == "none"


async def test_enable_after_boot_is_pending_until_restart(client, make_user, authenticate_as, boot, quiet_bus):
    _write_plugin(boot.root)
    await boot(disable=(PID,))
    authenticate_as(await make_user(role="admin"))
    assert _entry((await client.get("/plugins/health")).json())["status"] == "disabled"

    assert (await client.post(f"/plugins/{PID}/enable")).status_code == 200
    h = (await client.get("/plugins/health")).json()
    assert h["restart_required"] is True
    assert [r["code"] for r in _entry(h)["pending_reasons"]] == ["enabled"]
    assert _entry(h)["status"] == "pending_restart"

    await boot()  # restart: the saved enabled state is loaded
    h = (await client.get("/plugins/health")).json()
    assert h["restart_required"] is False and _entry(h)["status"] == "loaded"


async def test_disable_is_hot(client, make_user, authenticate_as, boot, quiet_bus):
    _write_plugin(boot.root)
    await boot()
    authenticate_as(await make_user(role="admin"))
    await client.post(f"/plugins/{PID}/disable")
    h = (await client.get("/plugins/health")).json()
    assert h["restart_required"] is False and _entry(h)["status"] == "disabled"


async def test_install_and_upgrade_are_pending_until_restart(client, make_user, authenticate_as, boot):
    _write_plugin(boot.root)
    await boot()
    authenticate_as(await make_user(role="admin"))
    _write_plugin(boot.root, version="2.0.0")
    _write_plugin(boot.root, pid="hp_probe_new")
    h = (await client.get("/plugins/health")).json()
    codes = {p["id"]: [r["code"] for r in p["reasons"]] for p in h["pending"]}
    assert codes == {PID: ["upgraded"], "hp_probe_new": ["installed"]}

    await boot()
    h = (await client.get("/plugins/health")).json()
    assert h["restart_required"] is False
    assert _entry(h)["version"] == "2.0.0"
    assert _entry(h, "hp_probe_new")["status"] == "loaded"


async def test_restart_only_setting_is_pending_until_restart(client, make_user, authenticate_as, boot):
    _write_plugin(boot.root, settings=textwrap.dedent("""\
        settings:
          - key: WORKERS
            type: number
            default: "2"
            restart_required: true
          - key: LABEL
            type: string
        """))
    await boot()
    authenticate_as(await make_user(role="admin"))

    # A hot setting, and a restart-only one saved unchanged: nothing pending.
    r = await client.put(f"/plugins/{PID}/settings", json={"settings": [
        {"key": "LABEL", "value": "x"}, {"key": "WORKERS", "value": "2"}]})
    assert r.status_code == 200, r.text
    assert (await client.get("/plugins/health")).json()["restart_required"] is False

    await client.put(f"/plugins/{PID}/settings", json={"settings": [{"key": "WORKERS", "value": "4"}]})
    h = (await client.get("/plugins/health")).json()
    assert h["restart_required"] is True
    reason = _entry(h)["pending_reasons"][0]
    assert reason["code"] == "settings" and "WORKERS" in reason["message"]

    await boot()
    assert (await client.get("/plugins/health")).json()["restart_required"] is False


async def test_failed_plugin_reported_without_trace_or_secrets(client, make_user, authenticate_as, boot):
    _write_plugin(boot.root, init=textwrap.dedent("""\
        def setup(app, event_bus, db_factory, manifest):
            raise RuntimeError(
                "cannot reach postgres://svc:hunter2@db:5432/x with password=hunter2\\n"
                "  File \\"/app/plugins/hp_probe/__init__.py\\", line 2")
        """))
    await boot()
    authenticate_as(await make_user(role="admin"))
    e = _entry((await client.get("/plugins/health")).json())
    assert e["status"] == "failed" and not e["loaded"]
    assert e["error"].startswith("RuntimeError: cannot reach")
    for leak in ("hunter2", "Traceback", "File ", "\n"):
        assert leak not in e["error"]
    assert e["routes"]["registered"] is False and e["event_handlers"]["count"] == 0
    listed = next(p for p in (await client.get("/plugins")).json() if p["id"] == PID)
    assert "hunter2" not in listed["error"]


def test_summarize_error_takes_last_traceback_line():
    from utils.plugin_health import summarize_error
    tb = "Traceback (most recent call last):\n  File \"x.py\", line 1\nValueError: bad token: abcdef123456"
    assert summarize_error(tb) == "ValueError: bad token: ***"
    assert summarize_error(RuntimeError("Authorization: Bearer abcdefghijkl")) == "RuntimeError: Authorization: ***"
    assert len(summarize_error("x" * 1000)) <= 240


async def test_page_info(client, make_user, authenticate_as, boot, quiet_bus):
    _write_plugin(boot.root)
    await boot()
    authenticate_as(await make_user(role="operator"))
    info = (await client.get("/plugins/pages/hp-probe")).json()
    assert info["status"] == "active" and info["name"] == "hp_probe plugin"
    assert (await client.get("/plugins/pages/nope")).json()["status"] == "not_found"
    authenticate_as(await make_user(role="admin"))
    await client.post(f"/plugins/{PID}/disable")
    assert (await client.get("/plugins/pages/hp-probe")).json()["status"] == "disabled"


def test_migration_status(tmp_path):
    from utils.plugin_health import _migration_status
    versions = tmp_path / "p" / "alembic" / "versions"
    versions.mkdir(parents=True)
    (versions / "a.py").write_text('revision = "aaa"\ndown_revision = None\nbranch_labels = ("plugin:p",)\n')
    (versions / "b.py").write_text('revision: str = "bbb"\ndown_revision = "aaa"\n')
    assert _migration_status(str(tmp_path), "q", set()) == {"status": "none"}
    assert _migration_status(str(tmp_path), "p", {"core1", "aaa"})["status"] == "pending"
    ok = _migration_status(str(tmp_path), "p", {"core1", "bbb"})
    assert ok == {"status": "applied", "heads": ["bbb"], "current": ["bbb"]}
    assert _migration_status(str(tmp_path), "p", None)["status"] == "unknown"
