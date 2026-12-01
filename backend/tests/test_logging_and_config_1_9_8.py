"""Server code logs through ``logging`` (no bare print, which bypasses
LOG_LEVEL and the log format), and the web UI URL has one default."""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
SERVER = ["routers", "utils", "auth", "models", "schemas", "scoring"]
SERVER_FILES = ["main.py", "plugin_loader.py", "seed_permissions.py", "database.py"]


def test_no_print_in_server_code():
    paths = [BACKEND / f for f in SERVER_FILES]
    for d in SERVER:
        paths += [p for p in (BACKEND / d).rglob("*.py") if "__pycache__" not in p.parts]
    hits = []
    for p in paths:
        for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if re.match(r"\s*print\(", line) and p.name != "event_bus.py":
                hits.append(f"{p.relative_to(BACKEND)}:{i}")
    assert not hits, f"use logger, not print: {hits}"


def test_frontend_url_is_read_in_one_place():
    hits = []
    for p in BACKEND.rglob("*.py"):
        if p.relative_to(BACKEND).parts[0] in ("tests", "alembic") or p.name == "site_url.py":
            continue
        if "getenv(\"FRONTEND_URL\"" in p.read_text(errors="ignore"):
            hits.append(str(p.relative_to(BACKEND)))
    assert not hits, f"use utils.site_url.frontend_url(): {hits}"


def test_frontend_url_fallback(monkeypatch):
    from utils.site_url import frontend_url
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    monkeypatch.setenv("DOMAIN_NAME", "rw.example")
    assert frontend_url() == "https://rw.example"
    monkeypatch.setenv("FRONTEND_URL", "https://ui.example/")
    assert frontend_url() == "https://ui.example"
