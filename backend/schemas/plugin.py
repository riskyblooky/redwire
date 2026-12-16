"""Response models for /plugins. Widget, nav-item, extension and settings
entries spread the plugin's own plugin.yaml entry, so those models declare
the keys RedWire adds or relies on and let the plugin's own keys through."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import ConfigDict

from schemas.base import Instant, ResponseModel
from pydantic import BaseModel
from pydantic import Field
from schemas._field_limits import LONG_TEXT, PLUGIN_SETTING_KEY


class _ManifestEntry(ResponseModel):
    model_config = ConfigDict(extra="allow")  # plugin-defined keys


class PluginInfo(ResponseModel):
    id: str
    slug: str
    name: str
    version: Optional[str] = None
    author: Optional[str] = None
    description: Optional[str] = None
    enabled: bool
    has_routes: bool
    has_event_listeners: bool
    has_widgets: bool
    has_nav_items: bool
    widgets: list[dict[str, Any]]
    nav_items: list[dict[str, Any]]
    settings_schema: list[dict[str, Any]]
    error: Optional[str] = None
    loaded: bool
    requires_restart: bool


class PluginNavItem(_ManifestEntry):
    label: Optional[str] = None
    plugin_id: str
    plugin_name: str
    path: str


class PluginWidget(_ManifestEntry):
    id: str  # "plugin:<plugin id>:<widget id>"
    plugin_id: str
    plugin_name: str


class PluginExtension(_ManifestEntry):
    component: str
    plugin_id: str
    plugin_slug: str
    slot: str


class PluginEnabled(ResponseModel):
    plugin_id: str
    enabled: bool
    requires_restart: bool


class PluginSetting(_ManifestEntry):
    """The manifest's setting entry plus its current value (a secret masked)."""
    key: str
    value: Any = None
    has_value: bool


class PluginSettings(ResponseModel):
    plugin_id: str
    settings: list[PluginSetting]



class PluginSettingUpdate(BaseModel):
    key: str = Field(..., max_length=PLUGIN_SETTING_KEY)
    # Plugin setting values can carry serialized config blobs — pick a cap
    # that survives larger JSON dumps but blocks the multi-MB-DoS path.
    value: Optional[str] = Field(None, max_length=LONG_TEXT)


class PluginSettingsUpdate(BaseModel):
    settings: list[PluginSettingUpdate]


# ── Runtime health (GET /plugins/health) ─────────────────────────────

class PluginPendingReason(ResponseModel):
    # enabled | installed | upgraded | removed | settings
    code: str
    message: str


class PluginPending(ResponseModel):
    id: str
    name: str
    reasons: list[PluginPendingReason]


class PluginMigrationHealth(ResponseModel):
    # none | applied | pending | unknown
    status: str
    heads: list[str] = []
    current: list[str] = []


class PluginRouteHealth(ResponseModel):
    provided: bool
    registered: bool
    count: int


class PluginEventHealth(ResponseModel):
    provided: bool
    count: int
    events: list[str]


class PluginHealthEntry(ResponseModel):
    id: str
    slug: str
    name: str
    version: Optional[str] = None
    # loaded | failed | disabled | pending_restart
    status: str
    enabled: bool
    loaded: bool
    # One line, no traceback, credentials redacted (utils/plugin_health).
    error: Optional[str] = None
    pending_restart: bool
    pending_reasons: list[PluginPendingReason]
    migrations: PluginMigrationHealth
    routes: PluginRouteHealth
    event_handlers: PluginEventHealth


class PluginHealth(ResponseModel):
    restart_required: bool
    pending: list[PluginPending]
    booted_at: Instant
    plugins: list[PluginHealthEntry]


class PluginPageInfo(ResponseModel):
    """What the shared /plugins/<slug> layout renders around a plugin page."""
    slug: str
    # active | disabled | failed | pending_restart | forbidden | not_found
    status: str
    plugin_id: Optional[str] = None
    name: Optional[str] = None
    version: Optional[str] = None
    description: Optional[str] = None
