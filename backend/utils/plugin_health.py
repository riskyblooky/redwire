"""
plugin_health.py — per-plugin runtime health and "restart required" state.

What takes effect at once and what waits for a backend restart:

* hot:  disabling a plugin, re-enabling one that was loaded at startup,
        settings (plugins read them from ``plugin_settings`` per call).
* restart: enabling a plugin that was disabled at startup (its code never
        ran), installing one (a new directory under ``plugins/``), upgrading
        one (``plugin.yaml`` version on disk differs from the loaded one),
        removing one, and changing a setting its manifest marks
        ``restart_required: true``.

Pending state is derived, not stored, wherever the inputs are shared by every
worker: the enabled flag (``plugin_states`` + the ws_bus toggle), the plugin
directory on disk, and this worker's loaded registry. Each worker compares the
desired state with what it loaded, so the banner clears by itself once the
backend restarts. The one input that isn't shared is "a restart-only setting
changed": that is a timestamp in Redis (``rw:plugins:restart_settings``),
pending while it is newer than this worker's ``booted_at``. With Redis down
it is kept in this process only.
"""

from __future__ import annotations

import ast
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_MAX_ERROR = 240
_MARKERS_KEY = "rw:plugins:restart_settings"
_local_markers: dict[str, dict] = {}

_URL_CREDS = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^\s/@:]+:[^\s/@]+@")
_SECRET_KV = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization)\b(\s*[=:]\s*)(?:(?:bearer|basic)\s+)?(\S+)"
)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")


def summarize_error(error: Any) -> str:
    """One line, no traceback, credentials redacted: what the admin UI may show."""
    if isinstance(error, BaseException):
        msg = str(error).strip()
        text = f"{type(error).__name__}: {msg}" if msg else type(error).__name__
    else:
        text = str(error or "").strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "error"
    # A formatted traceback ends with the "ExcType: message" line.
    line = lines[-1] if lines[0].startswith("Traceback") else lines[0]
    line = _URL_CREDS.sub(r"\1***@", line)
    line = _SECRET_KV.sub(lambda m: f"{m.group(1)}{m.group(2)}***", line)
    line = _BEARER.sub(lambda m: f"{m.group(1)} ***", line)
    if len(line) > _MAX_ERROR:
        line = line[: _MAX_ERROR - 1] + "…"
    return line


# ── restart-only settings markers ──────────────────────────────────────

def _still_pending_keys(marker: Any, booted_at: float) -> list[str]:
    if isinstance(marker, dict) and isinstance(marker.get("at"), (int, float)) and marker["at"] > booted_at:
        return [k for k in marker.get("keys") or [] if isinstance(k, str)]
    return []


async def mark_settings_restart(plugin_id: str, keys: list[str], booted_at: float) -> None:
    """Record that ``keys`` (restart-only settings) changed now. Keys from an
    earlier change still waiting for a restart are kept in the list."""
    now = time.time()
    merged = sorted(set(_still_pending_keys(_local_markers.get(plugin_id), booted_at)) | set(keys))
    _local_markers[plugin_id] = {"at": now, "keys": merged}
    from utils.cluster import async_redis
    r = await async_redis()
    if r is None:
        return
    try:
        raw = await r.hget(_MARKERS_KEY, plugin_id)
        old = json.loads(raw) if raw else {}
        await r.hset(_MARKERS_KEY, plugin_id, json.dumps(
            {"at": now, "keys": sorted(set(_still_pending_keys(old, booted_at)) | set(keys))}))
    except Exception:
        logger.warning("plugin restart marker for %s not stored in Redis", plugin_id, exc_info=True)


async def _settings_markers() -> dict[str, dict]:
    markers = dict(_local_markers)
    from utils.cluster import async_redis
    r = await async_redis()
    if r is None:
        return markers
    try:
        for k, v in (await r.hgetall(_MARKERS_KEY)).items():
            pid = k.decode() if isinstance(k, bytes) else str(k)
            try:
                val = json.loads(v)
            except (TypeError, ValueError):
                continue
            if isinstance(val, dict) and isinstance(val.get("at"), (int, float)):
                if val["at"] >= (markers.get(pid) or {}).get("at", 0):
                    markers[pid] = val
    except Exception:
        logger.warning("plugin restart markers unreadable from Redis", exc_info=True)
    return markers


def _reset_local_markers() -> None:
    """Tests."""
    _local_markers.clear()


# ── disk / migrations ─────────────────────────────────────────────────

def _disk_manifests(plugins_dir: str) -> dict[str, dict] | None:
    """{plugin id: {name, version}} for every plugin directory on disk, or
    None when the directory isn't known (registry never discovered)."""
    if not plugins_dir:
        return None
    root = Path(plugins_dir)
    if not root.is_dir():
        return None
    out: dict[str, dict] = {}
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.name.startswith((".", "_")):
            continue
        path = entry / "plugin.yaml"
        if not path.exists():
            path = entry / "plugin.yml"
            if not path.exists():
                continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            out[entry.name] = {"name": str(data.get("name", entry.name)),
                               "version": str(data.get("version", "1.0.0"))}
        except Exception:  # silent: an unreadable manifest just reads as "version unknown" here; the loader logs it
            out[entry.name] = {"name": entry.name, "version": None}
    return out


def _literal(node) -> Any:
    try:
        return ast.literal_eval(node)
    except Exception:  # silent: a non-literal assignment isn't a revision id
        return None


def _plugin_revisions(versions_dir: Path) -> tuple[set[str], set[str]]:
    """(revisions, heads) of a plugin's migration chain, read without importing."""
    revs: set[str] = set()
    downs: set[str] = set()
    for f in versions_dir.glob("*.py"):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except Exception:  # silent: an unparsable file can't contribute a revision; alembic reports it on upgrade
            continue
        rev = down = None
        for node in tree.body:
            targets = []
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                value = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
                value = node.value
            else:
                continue
            if "revision" in targets:
                rev = _literal(value)
            elif "down_revision" in targets:
                down = _literal(value)
        if isinstance(rev, str):
            revs.add(rev)
            if isinstance(down, str):
                downs.add(down)
            elif isinstance(down, (tuple, list)):
                downs.update(d for d in down if isinstance(d, str))
    return revs, revs - downs


async def _applied_versions(db) -> set[str] | None:
    from sqlalchemy import text
    # Probe first: a failing SELECT would abort the caller's transaction.
    try:
        if (await db.execute(text("SELECT to_regclass('alembic_version')"))).scalar() is None:
            return None
        rows = (await db.execute(text("SELECT version_num FROM alembic_version"))).scalars().all()
        return set(rows)
    except Exception:
        logger.warning("alembic_version unreadable", exc_info=True)
        return None


def _migration_status(plugins_dir: str, plugin_id: str, applied: set[str] | None) -> dict:
    if not plugins_dir:
        return {"status": "none"}
    versions_dir = Path(plugins_dir) / plugin_id / "alembic" / "versions"
    if not versions_dir.is_dir():
        return {"status": "none"}
    revs, heads = _plugin_revisions(versions_dir)
    if not revs:
        return {"status": "none"}
    if applied is None:
        return {"status": "unknown", "heads": sorted(heads)}
    current = sorted(revs & applied)
    status = "applied" if heads and heads <= applied else "pending"
    return {"status": status, "heads": sorted(heads), "current": current}


# ── health ────────────────────────────────────────────────────────────

def _pending_for(plugin, disk: dict[str, dict] | None, marker: dict | None, booted_at: float) -> list[dict]:
    reasons: list[dict] = []
    if plugin.requires_restart:
        reasons.append({"code": "enabled", "message": "Enabled since the backend started; its code loads on restart."})
    ran = plugin.loaded or bool(plugin.error)
    if disk is not None and ran:
        on_disk = disk.get(plugin.id)
        if on_disk is None:
            reasons.append({"code": "removed", "message": "Removed from disk but still loaded."})
        elif on_disk.get("version") and on_disk["version"] != plugin.manifest.version:
            reasons.append({"code": "upgraded",
                            "message": f"v{on_disk['version']} on disk, v{plugin.manifest.version} loaded."})
    if marker and plugin.loaded and marker.get("at", 0) > booted_at:
        keys = ", ".join(marker.get("keys") or [])
        reasons.append({"code": "settings",
                        "message": f"Settings that apply on restart changed: {keys}." if keys
                        else "Settings that apply on restart changed."})
    return reasons


def _status(plugin, pending: list[dict]) -> str:
    if plugin.error:
        return "failed"
    if pending:
        return "pending_restart"
    if not plugin.manifest.enabled:
        return "disabled"
    return "loaded" if plugin.loaded else "disabled"


async def build_health(registry, db) -> dict:
    """The Plugins tab's health view (GET /plugins/health)."""
    from utils.event_bus import event_bus

    disk = _disk_manifests(registry._plugins_dir)
    markers = await _settings_markers()
    applied = await _applied_versions(db)

    plugins: list[dict] = []
    pending_list: list[dict] = []
    for plugin in registry.plugins.values():
        pending = _pending_for(plugin, disk, markers.get(plugin.id), registry.booted_at)
        events = event_bus.plugin_event_types(plugin.id) if plugin.loaded else []
        router = plugin.router
        entry = {
            "id": plugin.id,
            "slug": plugin.slug,
            "name": plugin.manifest.name,
            "version": plugin.manifest.version,
            "status": _status(plugin, pending),
            "enabled": plugin.manifest.enabled,
            "loaded": plugin.loaded,
            "error": summarize_error(plugin.error) if plugin.error else None,
            "pending_restart": bool(pending),
            "pending_reasons": pending,
            "migrations": _migration_status(registry._plugins_dir, plugin.id, applied),
            "routes": {
                "provided": bool(plugin.manifest.provides.get("routes", False)),
                "registered": plugin.routes_mounted,
                "count": len(getattr(router, "routes", []) or []) if plugin.routes_mounted else 0,
            },
            "event_handlers": {
                "provided": bool(plugin.manifest.provides.get("event_listeners", False)),
                "count": len(events),
                "events": sorted(set(events)),
            },
        }
        plugins.append(entry)
        if pending:
            pending_list.append({"id": plugin.id, "name": plugin.manifest.name, "reasons": pending})

    # Installed since startup: on disk, unknown to this worker.
    if disk is not None:
        for pid, meta in disk.items():
            if pid in registry.plugins:
                continue
            reasons = [{"code": "installed", "message": "Installed since the backend started; it is discovered on restart."}]
            plugins.append({
                "id": pid,
                "slug": pid.replace("_", "-"),
                "name": meta.get("name") or pid,
                "version": meta.get("version"),
                "status": "pending_restart",
                "enabled": False,
                "loaded": False,
                "error": None,
                "pending_restart": True,
                "pending_reasons": reasons,
                "migrations": _migration_status(registry._plugins_dir, pid, applied),
                "routes": {"provided": False, "registered": False, "count": 0},
                "event_handlers": {"provided": False, "count": 0, "events": []},
            })
            pending_list.append({"id": pid, "name": meta.get("name") or pid, "reasons": reasons})

    from datetime import datetime, timezone
    return {
        "restart_required": bool(pending_list),
        "pending": pending_list,
        "booted_at": datetime.fromtimestamp(registry.booted_at, tz=timezone.utc),
        "plugins": plugins,
    }


async def page_info(registry, slug: str, user, db) -> dict:
    """What the shared plugin page layout needs about /plugins/<slug>.

    Any signed-in user may ask (it carries the name the sidebar already
    shows); a plugin whose required_permissions the caller lacks is
    ``forbidden`` with no name. Never includes the load error."""
    plugin = next((p for p in registry.plugins.values() if p.slug == slug), None)
    if plugin is None:
        return {"slug": slug, "status": "not_found"}
    required = list(plugin.manifest.required_permissions or [])
    if required:
        from auth.permissions import has_global_permission
        from plugin_loader import _resolve_permission
        for name in required:
            try:
                perm = _resolve_permission(name)
            except ValueError:
                return {"slug": slug, "status": "forbidden"}
            if not await has_global_permission(user, perm, db):
                return {"slug": slug, "status": "forbidden"}
    if plugin.error:
        status = "failed"
    elif not plugin.manifest.enabled:
        status = "disabled"
    elif not plugin.loaded:
        status = "pending_restart"
    else:
        status = "active"
    return {
        "slug": slug,
        "status": status,
        "plugin_id": plugin.id,
        "name": plugin.manifest.name,
        "version": plugin.manifest.version,
        "description": plugin.manifest.description,
    }
