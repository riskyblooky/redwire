"""No print / console.log in server or client code; client errors are scrubbed."""

from __future__ import annotations
import os
import pytest
import re
from pathlib import Path


# Backend root, wherever the suite runs (/app in the container, backend/ in CI).
_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_FRONTEND = os.path.join(os.path.dirname(_BACKEND), "frontend")

_needs_frontend = pytest.mark.skipif(
    not os.path.isdir(os.path.join(_FRONTEND, "src")),
    reason="frontend/ not checked out next to backend/ (e.g. inside the backend container)",
)


@_needs_frontend
def test_presence_ws_console_log_removed():
    src = open(os.path.join(_FRONTEND, "src/lib/hooks/use-collaboration.ts")).read()
    assert "console.log(`Connecting to WS" not in src


@_needs_frontend
def test_axios_scrubber_helper_present():
    src = open(os.path.join(_FRONTEND, "src/lib/api.ts")).read()
    assert "_redactAuthOnError(error)" in src
    assert "_redactAuthOnError(refreshError)" in src
    for slot in ("err?.config?.headers?.Authorization",
                 "err?.request?.config?.headers?.Authorization",
                 "err?.response?.config?.headers?.Authorization"):
        assert slot in src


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
