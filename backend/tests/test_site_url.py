"""FRONTEND_URL is read in one place with one fallback."""

from __future__ import annotations
from pathlib import Path


BACKEND = Path(__file__).resolve().parent.parent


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
