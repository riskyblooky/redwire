"""A plugin's router.py is a plain submodule of the plugin package, so its
relative imports share the modules (and their state) that __init__ uses
instead of loading a second copy under ``plugins.<id>.router.*``."""

from __future__ import annotations

import sys
import uuid


def test_router_relative_import_shares_the_sibling_module(tmp_path):
    from plugin_loader import LoadedPlugin, PluginManifest, PluginRegistry

    pid = f"t_rel_{uuid.uuid4().hex[:8]}"
    d = tmp_path / pid
    d.mkdir()
    (d / "state.py").write_text("shared = object()\n")
    (d / "__init__.py").write_text(
        "from .state import shared\n"
        "def setup(**kwargs):\n    pass\n")
    (d / "router.py").write_text(
        "from fastapi import APIRouter\nfrom .state import shared\nrouter = APIRouter()\n")

    reg = PluginRegistry()
    reg._plugins_dir = str(tmp_path)
    plugin = LoadedPlugin(manifest=PluginManifest(id=pid, name=pid, provides={"routes": True}))
    try:
        reg._load_plugin(plugin, app=None, event_bus=None, db_factory=None)
        pkg = f"plugins.{pid}"
        assert plugin.router is not None
        assert sys.modules[f"{pkg}.router"].shared is sys.modules[f"{pkg}.state"].shared
        assert f"{pkg}.router.state" not in sys.modules
    finally:
        for name in [m for m in sys.modules if m == f"plugins.{pid}" or m.startswith(f"plugins.{pid}.")]:
            sys.modules.pop(name, None)
