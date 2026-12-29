"""
Plugins Router — Admin endpoints for managing plugins + settings.

GET    /plugins/              — List all discovered plugins
GET    /plugins/{id}          — Get single plugin details
PUT    /plugins/{id}/toggle   — Enable/disable a plugin
GET    /plugins/{id}/settings — Get plugin settings
PUT    /plugins/{id}/settings — Update plugin settings
GET    /plugins/nav-items     — Get all nav items from active plugins
GET    /plugins/widgets       — Get all widget defs from active plugins
GET    /plugins/health        — Per-plugin runtime health + pending restart
GET    /plugins/pages/{slug}  — Name and state for the shared plugin page layout
"""

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional

from database import get_db
from auth.dependencies import get_current_user, require_global_perm_read
from auth.permissions import require_global_permission
from models.permission import Permission
from models.user import User
from models.plugin import PluginSetting, PluginState, upsert_plugin_setting
from plugin_loader import plugin_registry

import schemas.plugin as plugin_schemas

from utils.secret_mask import is_masked, mask_secret

router = APIRouter(prefix="/plugins", tags=["plugins"])


# ── Schemas ──────────────────────────────────────────────────────────

from schemas.plugin import (
    PluginSettingsUpdate,
)


# ── List all plugins ─────────────────────────────────────────────────

@router.get("", response_model=list[plugin_schemas.PluginInfo], dependencies=[Depends(require_global_perm_read(Permission.MANAGE_PLUGINS))])
async def list_plugins(current_user: User = Depends(get_current_user)):
    """List all discovered plugins with their status.

    GHSA-7x2f-ff7r-h388 #7 (CWE-200): the response includes each
    plugin's manifest, which contains admin-configurable settings
    including default values for secrets. Previously exposed to any
    authenticated user — now manage_plugins (read-only admins included). The nav-items and widgets endpoints below stay
    open because they only return purely UI-relevant metadata (icon,
    label, path) that any user needs to render the sidebar.
    """
    return [p.to_dict() for p in plugin_registry.plugins.values()]


@router.get("/nav-items", response_model=list[plugin_schemas.PluginNavItem])
async def get_plugin_nav_items(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get sidebar nav items from all active plugins, filtered by the
    caller's global permissions. See ``PluginRegistry.get_all_nav_items``:
    each nav_item entry can declare its own ``required_permissions``
    (falling back to the plugin-level list); anything the user can't
    satisfy is omitted so the sidebar doesn't render links that always
    403."""
    return await plugin_registry.get_all_nav_items(current_user, db)


@router.get("/widgets", response_model=list[plugin_schemas.PluginWidget])
async def get_plugin_widgets(current_user: User = Depends(get_current_user)):
    """Get dashboard widget definitions from all active plugins."""
    return plugin_registry.get_all_widgets()


@router.get("/extensions/{slot}", response_model=list[plugin_schemas.PluginExtension])
async def get_plugin_extensions(
    slot: str,
    engagement_id: Optional[str] = Query(None, max_length=64, description="Engagement the slot renders in; permissions held on it count"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get all plugin-registered extensions for a given slot.

    Slots are named after the core-page site that renders them (e.g.
    ``engagement.tabs``). Each returned entry names a component the
    frontend resolves via its extension registry (see
    ``frontend/src/app/plugins/_extensions.generated.tsx``).

    Results are RBAC-filtered per-entry: entries the caller can't reach
    are omitted. Slot name is passed through unvalidated because plugins
    can register into any slot they want — the render site decides which
    slot to ask for.
    """
    return await plugin_registry.get_extensions(slot, current_user, db, engagement_id=engagement_id)


@router.get("/health", response_model=plugin_schemas.PluginHealth, dependencies=[Depends(require_global_perm_read(Permission.MANAGE_PLUGINS))])
async def get_plugin_health(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Each plugin's runtime state (loaded / failed / disabled / pending
    restart), its migrations, mounted routes and event-bus handlers, and the
    changes that wait for a backend restart. Same gate as the plugin list.
    Errors are one-line summaries; tracebacks stay in the server log."""
    from utils.plugin_health import build_health
    return await build_health(plugin_registry, db)


@router.get("/pages/{slug}", response_model=plugin_schemas.PluginPageInfo)
async def get_plugin_page_info(
    slug: str = Path(..., max_length=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The plugin's name and whether its page can be used, for the shared
    ``/plugins/<slug>`` layout. Any signed-in user: it is the same UI
    metadata the sidebar shows; the load error is never included."""
    from utils.plugin_health import page_info
    return await page_info(plugin_registry, slug, current_user, db)


# ── Plugin details ───────────────────────────────────────────────────

@router.get("/{plugin_id}", response_model=plugin_schemas.PluginInfo, dependencies=[Depends(require_global_perm_read(Permission.MANAGE_PLUGINS))])
async def get_plugin(
    plugin_id: str,
    current_user: User = Depends(get_current_user),
):
    """Get details for a specific plugin.

    GHSA-7x2f-ff7r-h388 #7: same admin-only gate as the list endpoint —
    the response is `plugin.to_dict()` which includes the manifest with
    admin-configurable settings.
    """
    plugin = plugin_registry.plugins.get(plugin_id)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    return plugin.to_dict()


# ── Enable / disable plugin ──────────────────────────────────────────

@router.post("/{plugin_id}/enable", response_model=plugin_schemas.PluginEnabled)
async def enable_plugin(
    plugin_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Enable a plugin. Requires manage_plugins."""
    return await _set_plugin_enabled(plugin_id, True, current_user, db)


@router.post("/{plugin_id}/disable", response_model=plugin_schemas.PluginEnabled)
async def disable_plugin(
    plugin_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Disable a plugin. Requires manage_plugins."""
    return await _set_plugin_enabled(plugin_id, False, current_user, db)


async def _set_plugin_enabled(plugin_id: str, enabled: bool, current_user, db):
    await require_global_permission(Permission.MANAGE_PLUGINS, current_user, db)

    plugin = plugin_registry.plugins.get(plugin_id)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")

    # Persist state
    result = await db.execute(
        select(PluginState).where(PluginState.plugin_id == plugin_id)
    )
    state = result.scalar_one_or_none()
    if state:
        state.enabled = enabled
    else:
        state = PluginState(plugin_id=plugin_id, enabled=enabled)
        db.add(state)

    plugin.manifest.enabled = enabled
    await db.commit()

    # Other workers hold their own copy of the plugin registry.
    from utils.ws_bus import bus
    await bus.publish("plugin_toggle", {"id": plugin_id, "enabled": enabled})

    # Enabling a plugin that was disabled at boot only takes effect after a
    # restart (its code was never loaded); say so instead of showing a
    # plugin as on while its routes 404.
    return {"plugin_id": plugin_id, "enabled": enabled, "requires_restart": plugin.requires_restart}


# ── Plugin settings ──────────────────────────────────────────────────

@router.get("/{plugin_id}/settings", response_model=plugin_schemas.PluginSettings, dependencies=[Depends(require_global_perm_read(Permission.MANAGE_PLUGINS))])
async def get_plugin_settings(
    plugin_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get settings for a plugin. Secrets are masked, so read-only admins
    read them like the plugin list; saving needs manage_plugins."""
    plugin = plugin_registry.plugins.get(plugin_id)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")

    return await _settings_view(plugin, db)


async def _settings_view(plugin, db: AsyncSession) -> dict:
    """The manifest's settings with their saved values (secrets masked)."""
    plugin_id = plugin.id
    result = await db.execute(
        select(PluginSetting).where(PluginSetting.plugin_id == plugin_id)
    )
    saved = {s.key: s for s in result.scalars().all()}

    # Merge with schema from manifest
    settings = []
    for schema in plugin.manifest.settings:
        key = schema["key"]
        saved_setting = saved.get(key)
        value = saved_setting.value if saved_setting else schema.get("default")

        # Mask secrets
        if schema.get("type") == "secret" and value:
            display_value = mask_secret(value)
        else:
            display_value = value

        settings.append({
            **schema,
            "value": display_value,
            "has_value": value is not None and value != "",
        })

    return {"plugin_id": plugin_id, "settings": settings}


@router.put("/{plugin_id}/settings", response_model=plugin_schemas.PluginSettings)
async def update_plugin_settings(
    plugin_id: str,
    body: PluginSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update settings for a plugin. Requires manage_plugins."""
    plugin = plugin_registry.plugins.get(plugin_id)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")

    await require_global_permission(Permission.MANAGE_PLUGINS, current_user, db)

    # Build schema lookup
    schema_map = {s["key"]: s for s in plugin.manifest.settings}

    # Settings the manifest marks restart_required only apply on restart:
    # note which ones actually change so the Plugins tab can say so.
    restart_keys = {k for k, sch in schema_map.items() if sch.get("restart_required")}
    before: dict = {}
    if restart_keys:
        rows = (await db.execute(
            select(PluginSetting).where(PluginSetting.plugin_id == plugin_id,
                                        PluginSetting.key.in_(restart_keys))
        )).scalars().all()
        before = {r.key: r.value for r in rows}
    changed_restart: list[str] = []

    # A secret the manifest binds to other settings (``bound_to``: where it
    # is sent, who it logs in as) must be re-entered when one of those
    # changes: otherwise whoever may edit the settings, but not read the
    # secret, could send the stored one to a host of their choice.
    incoming = {st.key: st.value for st in body.settings if st.key in schema_map}
    for secret_key, sch in schema_map.items():
        bound = [k for k in (sch.get("bound_to") or []) if k in schema_map]
        if sch.get("type") != "secret" or not bound:
            continue
        if secret_key in incoming and not is_masked(incoming[secret_key]):
            continue  # re-entered in this request
        stored = {r.key: r.value for r in (await db.execute(
            select(PluginSetting).where(PluginSetting.plugin_id == plugin_id, PluginSetting.key.in_(bound))
        )).scalars().all()}
        moved = [k for k in bound if k in incoming and not is_masked(incoming[k])
                 and (incoming[k] or None) != (stored.get(k, schema_map[k].get("default")) or None)]
        if moved:
            raise HTTPException(
                status_code=400,
                detail=f"Re-enter {schema_map[secret_key].get('label') or secret_key} when changing "
                       f"{', '.join(schema_map[k].get('label') or k for k in moved)}.",
            )

    for setting in body.settings:
        if setting.key not in schema_map:
            continue

        # The mask echoed back keeps the stored value (utils/secret_mask).
        if is_masked(setting.value):
            continue

        is_secret = schema_map[setting.key].get("type") == "secret"

        if setting.key in restart_keys:
            old = before.get(setting.key, schema_map[setting.key].get("default"))
            if (old or None) != (setting.value or None) and setting.key not in changed_restart:
                changed_restart.append(setting.key)

        await upsert_plugin_setting(db, plugin_id, setting.key, setting.value, is_secret)

    await db.commit()
    if changed_restart and plugin.loaded:
        from utils.plugin_health import mark_settings_restart
        await mark_settings_restart(plugin_id, changed_restart, plugin_registry.booted_at)
    return await _settings_view(plugin, db)
