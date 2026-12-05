"""Environment settings read in more than one place, with one default each.

Each is a function read at call time, not a module constant, so a value set
after import (a test's monkeypatch, a reloaded worker) is seen. Settings
that a single module owns (object-store credentials in utils/storage.py, the vault
and TOTP keys in their crypto modules) stay there.
"""

from __future__ import annotations

import os
from typing import Optional

_DEFAULT_REDIS_URL = "redis://localhost:6379/0"
_DEFAULT_DATABASE_URL = "postgresql+asyncpg://redwire:changeme@localhost:5432/redwire"
_DEFAULT_CORS_ORIGINS = ["http://localhost:3000", "https://localhost:8443"]


def redis_url() -> str:
    return os.getenv("REDIS_URL") or _DEFAULT_REDIS_URL


def redis_configured() -> bool:
    """True when REDIS_URL is set explicitly (rate limiting falls back to
    per-worker memory rather than guessing localhost)."""
    return bool(os.getenv("REDIS_URL"))


def database_url() -> str:
    """The async (asyncpg) URL the app uses."""
    return os.getenv("DATABASE_URL") or _DEFAULT_DATABASE_URL


def sync_database_url() -> str:
    """The same database for sync (psycopg2) code: threads, scripts."""
    return database_url().replace("postgresql+asyncpg://", "postgresql://").replace("asyncpg://", "postgresql://")


def backend_url() -> str:
    """The backend's public base URL (SAML service-provider URLs)."""
    return (os.getenv("BACKEND_URL") or "http://localhost:8000").rstrip("/")


def cors_origins() -> list[str]:
    """CORS_ORIGINS as a list; the localhost pair when unset."""
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    return origins or list(_DEFAULT_CORS_ORIGINS)


def cors_origins_configured() -> bool:
    return bool(os.getenv("CORS_ORIGINS", "").strip())


def admin_username() -> str:
    """The seeded admin's username (ADMIN_USERNAME, default "admin")."""
    return (os.getenv("ADMIN_USERNAME") or "").strip() or "admin"


def email_domain_allowlist() -> Optional[set[str]]:
    """AUTOMATION_EMAIL_DOMAIN_ALLOWLIST as lower-cased domains; None when
    unset or blank (no restriction). Set but with no usable entry (",")
    is an empty set: nothing is allowed."""
    raw = os.getenv("AUTOMATION_EMAIL_DOMAIN_ALLOWLIST", "").strip()
    if not raw:
        return None
    return {d.strip().lower() for d in raw.split(",") if d.strip()}
