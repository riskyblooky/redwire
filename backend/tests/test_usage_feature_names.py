"""The browser's feature names (frontend/src/lib/usage-features.ts) all pass
the server's check, and clicks are tagged only through ``track()``.

Reads the frontend source; skipped where frontend/ isn't mounted (the dev
backend container). Run it with the frontend mounted, e.g.
``docker compose -f docker-compose.dev.yml run --rm -v ./frontend:/frontend backend
python -m pytest tests/test_usage_feature_names.py``.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from utils.usage_analytics import valid_key

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "frontend" / "src"
FEATURES = SRC / "lib" / "usage-features.ts"

pytestmark = pytest.mark.skipif(not FEATURES.exists(), reason="frontend/ not mounted")


def _source():
    return FEATURES.read_text(encoding="utf-8")


def _actions():
    body = _source().split("export const ACTIONS = {", 1)[1].split("} as const", 1)[0]
    return re.findall(r"^\s*'([^']+)':\s*\{", body, re.M)


def _static_pages():
    return re.findall(r"\['(page\.[^']+)',", _source())


def _tsx_files():
    return [p for p in SRC.rglob("*.ts*") if "node_modules" not in p.parts]


def test_every_click_name_passes_the_server_check():
    names = _actions()
    assert len(names) >= 20
    assert [n for n in names if not valid_key(n)] == []


def test_every_page_name_passes_the_server_check():
    src = _source()
    names = _static_pages()
    tabs = re.search(r"const ENGAGEMENT_TABS = \[(.*?)\]", src, re.S).group(1)
    names += [f"page.engagement.{t}" for t in re.findall(r"'([^']+)'", tabs)]
    admin = (SRC / "lib" / "admin-tabs.ts").read_text(encoding="utf-8")
    order = re.search(r"ADMIN_TAB_ORDER = \[(.*?)\]", admin, re.S).group(1)
    names += [f"page.admin.{t.replace('-', '_')}" for t in re.findall(r"'([^']+)'", order)]
    names += [f"page.plugin.{p.name.replace('-', '_')}" for p in (SRC / "app" / "plugins").iterdir()
              if p.is_dir()]
    assert len(names) > 40
    assert [n for n in names if not valid_key(n)] == []


def _track_args(text):
    """The source of each ``track(...)`` call's argument."""
    for m in re.finditer(r"\btrack\(", text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        yield text[m.end():i - 1].strip()


def test_clicks_are_tagged_only_through_track():
    known = set(_actions())
    bad = []
    for path in _tsx_files():
        rel = path.relative_to(SRC)
        if rel.as_posix() in ("lib/usage-features.ts", "lib/usage.ts"):
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"data-track\s*=", text):
            bad.append(f"{rel}: hand-written data-track")
        for arg in _track_args(text):
            names = re.findall(r"'([^']*)'", arg)
            # A literal name, or a ternary choosing between literal names on a
            # closed value: never a built string.
            if not names or "`" in arg or "+" in arg or '"' in arg:
                bad.append(f"{rel}: track({arg})")
            elif len(names) > 1 and "?" not in arg:
                bad.append(f"{rel}: track({arg})")
            bad += [f"{rel}: unknown name {n}" for n in names if n not in known and "?" not in arg]
            if "?" in arg:  # in a ternary, the names after ? and : are the tags
                tags = re.findall(r"[?:]\s*'([^']*)'", arg)
                bad += [f"{rel}: unknown name {n}" for n in tags if n not in known]
    assert bad == [], "tag clicks with {...track('name')}, a literal name from ACTIONS"
