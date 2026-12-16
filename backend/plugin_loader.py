"""
Plugin Loader — Discovers, validates, and mounts plugins from the plugins/ directory.

Each plugin is a directory containing:
  - plugin.yaml   (manifest with metadata, hooks, settings)
  - __init__.py    (entry point with setup(app, event_bus, db_factory) function)
  - router.py      (optional FastAPI router)

Lifecycle:
  1. discover_plugins() scans plugins/ for valid manifests
  2. load_plugin() imports the module and calls setup()
  3. mount_plugins() attaches routers to the FastAPI app
"""

import importlib
import importlib.util
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from fastapi import Depends, FastAPI, HTTPException, status

import logging

logger = logging.getLogger(__name__)


@dataclass
class PluginManifest:
    """Parsed plugin.yaml."""
    id: str                     # directory name = plugin slug
    name: str
    version: str = "1.0.0"
    author: str = ""
    description: str = ""
    min_redwire_version: str = "1.0.0"
    provides: dict = field(default_factory=dict)
    settings: list[dict] = field(default_factory=list)
    widgets: list[dict] = field(default_factory=list)
    nav_items: list[dict] = field(default_factory=list)
    # ``extensions`` maps a slot name (e.g. ``engagement.tabs``) to a list of
    # entries the plugin wants to render into that slot. Each entry is a
    # dict with:
    #   * ``component``: the file basename under ``frontend/extensions/``
    #                    (without the .tsx). Loaded via the generated
    #                    registry in ``frontend/src/app/plugins/
    #                    _extensions.generated.tsx``.
    #   * ``label``: display name (used for tabs / section headings).
    #   * ``required_permissions`` (optional): per-entry RBAC gate.
    # See PluginRegistry.get_extensions for the read path.
    extensions: dict = field(default_factory=dict)
    required_permissions: list[str] = field(default_factory=list)
    enabled: bool = True


@dataclass
class LoadedPlugin:
    """A plugin that has been discovered and loaded."""
    manifest: PluginManifest
    module: Any = None          # The imported Python module
    router: Any = None          # FastAPI router (if provides.routes)
    error: str | None = None    # Load error message
    # Its code ran (setup(), router) in this process. A plugin disabled at
    # boot is never loaded, so enabling it later needs a restart: until
    # then it has no routes or event handlers, and its nav items / tabs /
    # widgets must not be offered.
    loaded: bool = False
    # Its router was included into the app at startup (mount_routes).
    routes_mounted: bool = False

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def slug(self) -> str:
        return self.manifest.id.replace("_", "-")

    @property
    def is_active(self) -> bool:
        return self.manifest.enabled and not self.error and self.loaded

    @property
    def requires_restart(self) -> bool:
        return self.manifest.enabled and not self.error and not self.loaded

    @property
    def has_routes(self) -> bool:
        return self.manifest.provides.get("routes", False) and self.router is not None

    @property
    def has_event_listeners(self) -> bool:
        return self.manifest.provides.get("event_listeners", False)

    @property
    def has_widgets(self) -> bool:
        return bool(self.manifest.widgets)

    @property
    def has_nav_items(self) -> bool:
        return bool(self.manifest.nav_items)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.manifest.name,
            "version": self.manifest.version,
            "author": self.manifest.author,
            "description": self.manifest.description,
            "enabled": self.manifest.enabled,
            "has_routes": self.has_routes,
            "has_event_listeners": self.has_event_listeners,
            "has_widgets": self.has_widgets,
            "has_nav_items": self.has_nav_items,
            "widgets": self.manifest.widgets,
            "nav_items": self.manifest.nav_items,
            "settings_schema": self.manifest.settings,
            "error": self.error,
            "loaded": self.loaded,
            "requires_restart": self.requires_restart,
        }


def _make_enabled_check(plugin: "LoadedPlugin"):
    """Build a per-plugin dependency that 503s when the plugin is disabled.

    Closes over the live ``LoadedPlugin`` object so a subsequent
    ``manifest.enabled = False`` flip (from the toggle handler) takes
    effect immediately, without needing to unmount any routes
    (GHSA-4jrh-3m3r-p448).
    """
    def _check_enabled():
        if not plugin.manifest.enabled:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Plugin '{plugin.id}' is disabled",
            )
    return _check_enabled


def _resolve_permission(name: str):
    """Look up a Permission by either its value or its member name.

    Plugin authors write permissions in yaml, and different sources use
    different conventions — the auth/permissions module refers to
    ``Permission.ASSET_VIEW`` (member name, uppercase), while the
    stored enum value is ``"asset_view"`` (lowercase snake_case).
    Accept either so a manifest doesn't fail on casing.
    """
    from models.permission import Permission
    if not isinstance(name, str):
        raise ValueError(f"not a string: {name!r}")
    key = name.strip()
    # Value form (lowercase) — the canonical DB representation.
    try:
        return Permission(key.lower())
    except ValueError:
        pass
    # Member-name form (uppercase) — how it reads in Python code.
    try:
        return Permission[key.upper()]
    except KeyError:
        raise ValueError(f"unknown permission: {name!r}")


def _make_permission_check(plugin: "LoadedPlugin"):
    """Build a per-plugin route dependency that enforces the manifest's
    ``required_permissions`` list.

    Each entry is a global :class:`Permission` — either the enum value
    (``"finding_view"``) or the member name (``"FINDING_VIEW"``). A
    caller must hold ALL listed permissions to reach any route mounted
    by the plugin. Empty/missing list = no additional gate beyond the
    mount-level ``get_current_user``.

    An unknown permission name in the manifest aborts every request to
    the plugin with 403 — a plugin author's typo shouldn't silently
    become "no restriction".
    """
    from auth.dependencies import get_current_user
    from database import get_db

    required = list(plugin.manifest.required_permissions or [])

    async def _check(
        current_user=Depends(get_current_user),
        db=Depends(get_db),
    ):
        if not required:
            return
        from auth.permissions import has_global_permission
        try:
            required_enum = [_resolve_permission(p) for p in required]
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Plugin '{plugin.id}' declares an unknown "
                    f"required_permission: {e}"
                ),
            )
        for perm in required_enum:
            if not await has_global_permission(current_user, perm, db):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Missing required permission: {perm.value}",
                )

    return _check


class PluginRegistry:
    """Central registry of all discovered plugins."""

    def __init__(self):
        self.plugins: dict[str, LoadedPlugin] = {}
        self._plugins_dir: str = ""
        # When this process loaded its plugins (epoch seconds). A change that
        # only takes effect on restart and was made after this is pending
        # here (utils/plugin_health).
        self.booted_at: float = time.time()

    def discover(self, plugins_dir: str = "plugins") -> list[LoadedPlugin]:
        """Scan plugins/ directory for valid plugin manifests."""
        self._plugins_dir = plugins_dir
        os.makedirs(plugins_dir, exist_ok=True)

        discovered = []
        plugins_path = Path(plugins_dir)

        for entry in sorted(plugins_path.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue

            manifest_path = entry / "plugin.yaml"
            if not manifest_path.exists():
                # Also check plugin.yml
                manifest_path = entry / "plugin.yml"
                if not manifest_path.exists():
                    continue

            try:
                manifest = self._parse_manifest(entry.name, manifest_path)
                plugin = LoadedPlugin(manifest=manifest)
                discovered.append(plugin)
                self.plugins[plugin.id] = plugin
                logger.info(f"Discovered plugin: {manifest.name} v{manifest.version}")
            except Exception as e:
                logger.warning(f"Error parsing {entry.name}/plugin.yaml: {e}", exc_info=True)

        return discovered

    async def apply_persisted_states(self, db_factory, quiet: bool = False):
        """Overlay persisted enabled/disabled state onto the discovered
        manifests, so an admin's toggle survives a restart/rebuild.

        ``discover()`` seeds ``manifest.enabled`` from the plugin.yaml default
        (usually True). Without this step the ``plugin_states`` table — written
        by the toggle endpoint — is never read back at boot, so a disabled
        plugin comes back enabled on every restart. Must run before
        ``load_all``/``mount_routes`` so a disabled plugin is actually skipped.
        """
        from models.plugin import PluginState
        from sqlalchemy import select
        try:
            async with db_factory() as db:
                rows = (await db.execute(select(PluginState))).scalars().all()
            states = {r.plugin_id: r.enabled for r in rows}
        except Exception as e:
            if not quiet:
                logger.warning(f"Could not load persisted plugin states: {e}")
            return
        for plugin_id, plugin in self.plugins.items():
            if plugin_id in states:
                plugin.manifest.enabled = states[plugin_id]
                if not states[plugin_id] and not quiet:
                    logger.info(f"Plugin '{plugin.manifest.name}' disabled by saved state")

    def load_all(self, app: FastAPI, event_bus, db_factory):
        """Import and initialize all discovered plugins.

        Two gates run before ``_load_plugin`` actually exec's the
        plugin module:
          - ``min_redwire_version`` — refuses to load a plugin
            authored against a future API. GHSA-2rv7 follow-up.
          - Signature verification under PLUGIN_VERIFY=preferred /
            required. Default mode (off) preserves current loading
            behaviour for in-tree plugins. GHSA-2rv7 follow-up.
        """
        from version import VERSION, version_meets
        from utils.plugin_signature import gate_plugin_load
        from utils.plugin_health import summarize_error

        self.booted_at = time.time()
        for plugin_id, plugin in self.plugins.items():
            if not plugin.manifest.enabled:
                logger.info(f"Plugin '{plugin.manifest.name}' is disabled, skipping")
                continue

            # Version gate
            if not version_meets(plugin.manifest.min_redwire_version, VERSION):
                plugin.error = (
                    f"plugin requires RedWire >= {plugin.manifest.min_redwire_version} "
                    f"but this instance is {VERSION}"
                )
                logger.warning(f"{plugin.manifest.name}: {plugin.error}")
                continue

            # Signature gate
            plugin_dir = Path(self._plugins_dir) / plugin.id
            should_load, reason = gate_plugin_load(plugin_dir, plugin.id)
            if not should_load:
                plugin.error = reason or "signature gate refused load"
                logger.warning(f"{plugin.manifest.name}: {plugin.error}")
                continue

            try:
                self._load_plugin(plugin, app, event_bus, db_factory)
                plugin.loaded = True
                logger.info(f"Loaded plugin: {plugin.manifest.name}")
            except Exception as e:
                # The admin UI shows this: one line, no traceback, credentials
                # redacted. The full trace goes to the log only.
                plugin.error = summarize_error(e)
                logger.warning(f"Error loading plugin '{plugin.manifest.name}': {e}", exc_info=True)

    def mount_routes(self, app: FastAPI):
        """Mount all plugin routers onto the FastAPI app.

        GHSA-2rv7-jv5j-m4jg: every plugin endpoint inherits
        ``Depends(get_current_user)`` at the include site so a plugin
        author who forgets per-route auth doesn't accidentally expose a
        pre-auth surface. Imported lazily to avoid a circular import
        with ``auth.dependencies``.

        GHSA-4jrh-3m3r-p448: attach a per-plugin runtime gate so a
        toggle-off via ``PUT /plugins/{id}/toggle`` actually disables
        the HTTP surface. Routes stay mounted (no router surgery, no
        race with in-flight requests) but the dependency refuses to
        dispatch when ``plugin.manifest.enabled`` is False.
        """
        from auth.dependencies import get_current_user
        from models.permission import GLOBAL_PERMISSIONS

        for plugin in self.plugins.values():
            if plugin.has_routes and plugin.manifest.enabled and not plugin.error:
                # The route gate checks GLOBAL permissions; an engagement
                # permission here (e.g. asset_view) locks out everyone but
                # admins. Say so at startup rather than via mystery 403s.
                for name in plugin.manifest.required_permissions or []:
                    try:
                        perm = _resolve_permission(name)
                    except ValueError:
                        continue  # reported per request by _make_permission_check
                    if perm not in GLOBAL_PERMISSIONS:
                        logger.warning(f"Plugin '{plugin.id}' requires '{perm.value}', which is an "
                              f"engagement permission — only admins will reach its routes. "
                              f"Check it per engagement inside the route instead.")
                prefix = f"/plugins/{plugin.slug}"
                app.include_router(
                    plugin.router,
                    prefix=prefix,
                    tags=[f"plugin:{plugin.slug}"],
                    dependencies=[
                        Depends(get_current_user),
                        Depends(_make_enabled_check(plugin)),
                        # RBAC gate — no-op when required_permissions is empty
                        # (the common case). See _make_permission_check.
                        Depends(_make_permission_check(plugin)),
                    ],
                )
                plugin.routes_mounted = True
                logger.info(f"Mounted routes: {prefix}")

    def get_all_widgets(self) -> list[dict]:
        """Collect widget definitions from all active plugins."""
        widgets = []
        for plugin in self.plugins.values():
            if plugin.is_active and plugin.has_widgets:
                for w in plugin.manifest.widgets:
                    widgets.append({
                        **w,
                        "id": f"plugin:{plugin.id}:{w.get('id', 'default')}",
                        "plugin_id": plugin.id,
                        "plugin_name": plugin.manifest.name,
                    })
        return widgets

    async def get_all_nav_items(self, user=None, db=None) -> list[dict]:
        """Collect nav items from all active plugins, filtered by permissions.

        Each nav_item entry MAY declare its own ``required_permissions``
        list. If a user is supplied, entries the user can't satisfy are
        omitted — otherwise the sidebar would show links that always
        403. The plugin-level ``required_permissions`` list is inherited
        by every nav_item unless the item explicitly overrides.

        Called with ``user=None`` (e.g. an internal caller collecting
        the full catalog) returns everything unfiltered.
        """
        items = []
        # Import lazily so this module stays importable at loader init.
        _has_perm = None
        if user is not None and db is not None:
            from auth.permissions import has_global_permission as _has_perm

        for plugin in self.plugins.values():
            if not (plugin.is_active and plugin.has_nav_items):
                continue
            plugin_perms = list(plugin.manifest.required_permissions or [])
            for nav in plugin.manifest.nav_items:
                # Per-item permissions win when present; otherwise fall
                # back to the manifest-level list.
                required = list(nav.get("required_permissions") or plugin_perms)

                if user is not None and required:
                    ok = True
                    for pname in required:
                        try:
                            perm = _resolve_permission(pname)
                        except ValueError:
                            # Unknown permission — hide the item rather
                            # than show a link the user can never use.
                            ok = False
                            break
                        if not await _has_perm(user, perm, db):
                            ok = False
                            break
                    if not ok:
                        continue

                items.append({
                    **nav,
                    "plugin_id": plugin.id,
                    "plugin_name": plugin.manifest.name,
                    "path": nav.get("path", f"/plugins/{plugin.slug}"),
                })
        return items

    async def get_extensions(self, slot: str, user=None, db=None, engagement_id: str | None = None) -> list[dict]:
        """Return every plugin extension registered against ``slot``,
        filtered by the caller's permissions.

        Without ``engagement_id`` the entry's required permissions must be
        held globally. Slots rendered inside an engagement (``engagement.*``)
        pass its id, and then a permission held on that engagement counts
        too: an entry gated on ``engagement_view`` was otherwise visible to
        admins only, since that permission is granted per engagement.

        The frontend passes a slot name (e.g. ``engagement.tabs``) and
        gets back a list of ``{plugin_id, plugin_slug, component, label,
        ...}`` entries it can render. The component name is what the
        generated ``_extensions.generated.tsx`` registry keys on.
        """
        items = []
        _has_perm = None
        if user is not None and db is not None:
            from auth.permissions import has_global_permission as _has_perm

        for plugin in self.plugins.values():
            if not plugin.is_active:
                continue
            plugin_perms = list(plugin.manifest.required_permissions or [])
            for entry in (plugin.manifest.extensions.get(slot) or []):
                if not isinstance(entry, dict):
                    continue
                required = list(entry.get("required_permissions") or plugin_perms)
                if user is not None and required:
                    ok = True
                    for pname in required:
                        try:
                            perm = _resolve_permission(pname)
                        except ValueError:
                            ok = False
                            break
                        if await _has_perm(user, perm, db):
                            continue
                        if engagement_id:
                            # With the role bypasses, as every engagement
                            # gate: a team lead sees an engagement_view tab.
                            from auth.rbac import has_engagement_perm
                            if await has_engagement_perm(user, engagement_id, perm, db):
                                continue
                        ok = False
                        break
                    if not ok:
                        continue
                items.append({
                    **entry,
                    "plugin_id": plugin.id,
                    "plugin_slug": plugin.slug,
                    "slot": slot,
                })
        return items

    def _parse_manifest(self, dir_name: str, path: Path) -> PluginManifest:
        """Parse plugin.yaml into a PluginManifest."""
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        return PluginManifest(
            id=dir_name,
            name=data.get("name", dir_name),
            version=str(data.get("version", "1.0.0")),
            author=data.get("author", ""),
            description=data.get("description", ""),
            min_redwire_version=str(data.get("min_redwire_version", "1.0.0")),
            provides=data.get("provides", {}),
            settings=data.get("settings", []),
            widgets=data.get("widgets", []),
            nav_items=data.get("nav_items", []),
            extensions=data.get("extensions", {}) or {},
            required_permissions=data.get("required_permissions", []),
            enabled=data.get("enabled", True),
        )

    def _load_plugin(self, plugin: LoadedPlugin, app: FastAPI, event_bus, db_factory):
        """Import plugin module and call its setup function.

        GHSA-2rv7-jv5j-m4jg follow-up: loads each plugin as a proper
        Python package via ``spec_from_file_location(...,
        submodule_search_locations=[plugin_dir])`` and does NOT touch
        ``sys.path``. Result: a plugin's internal modules import each
        other as relatives (``from .servicenow import ...``) and
        modules from one plugin can't accidentally satisfy
        ``import x`` in another plugin or in the backend. Plugin
        uninstall fully unloads without a path-cleanup step.

        Bare ``from servicenow import ...`` no longer works — plugin
        authors use relative imports going forward. The two in-tree
        plugins were migrated as part of this commit.
        """
        plugin_dir = Path(self._plugins_dir) / plugin.id
        plugin_dir_str = str(plugin_dir.resolve())
        pkg_name = f"plugins.{plugin.id}"

        # Import __init__.py as a PACKAGE (note submodule_search_locations).
        init_path = plugin_dir / "__init__.py"
        if init_path.exists():
            spec = importlib.util.spec_from_file_location(
                pkg_name,
                str(init_path),
                submodule_search_locations=[plugin_dir_str],
            )
            module = importlib.util.module_from_spec(spec)
            sys.modules[pkg_name] = module
            try:
                spec.loader.exec_module(module)
            except Exception:
                # Best-effort cleanup so a failed exec doesn't leave a
                # half-initialised package in sys.modules to confuse
                # later imports.
                sys.modules.pop(pkg_name, None)
                raise
            plugin.module = module

            # Call setup() if it exists
            if hasattr(module, "setup"):
                module.setup(
                    app=app,
                    event_bus=event_bus,
                    db_factory=db_factory,
                    manifest=plugin.manifest,
                )

        # Register declarative scoring models the plugin ships. Each entry under
        # provides.scoring_models is a path (relative to the plugin dir) to a
        # ScoringModel JSON; it is merged into the shared scoring registry.
        scoring_models = plugin.manifest.provides.get("scoring_models")
        if scoring_models:
            try:
                import json as _json
                from scoring.registry import scoring_registry
                from scoring.types import ScoringModel
                scoring_registry.load_builtins()  # avoid lazy-load clobber
                for rel in scoring_models:
                    model_path = plugin_dir / rel
                    with open(model_path, "r", encoding="utf-8") as fh:
                        model = ScoringModel.model_validate(_json.load(fh))
                    scoring_registry.register(model, source=f"plugin:{plugin.id}")
                    logger.info(f"{plugin.manifest.name}: registered scoring model '{model.id}'")
            except Exception as e:
                logger.warning(f"{plugin.manifest.name}: scoring_models load failed: {e}")

        # Import router.py if plugin provides routes
        if plugin.manifest.provides.get("routes", False):
            router_path = plugin_dir / "router.py"
            if router_path.exists():
                # A plain submodule of the plugin package (whose __path__ is
                # the plugin dir), so `from .enricher import x` in router.py
                # resolves to the same module __init__ uses. Loading router.py
                # as a package of its own made that `plugins.<id>.router.enricher`,
                # a second copy with its own module state.
                router_mod_name = f"{pkg_name}.router"
                sys.modules.pop(router_mod_name, None)
                router_module = importlib.import_module(router_mod_name)
                if hasattr(router_module, "router"):
                    plugin.router = router_module.router


# Singleton
plugin_registry = PluginRegistry()
