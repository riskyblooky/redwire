"""Version history responses (findings, test cases, assets)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel
from schemas.base import Instant


class VersionSummary(BaseModel):
    id: str
    version: int
    changed_fields: list[str]
    changed_by: Optional[str] = None
    changed_by_username: Optional[str] = None
    changed_by_full_name: Optional[str] = None
    changed_by_profile_photo: Optional[str] = None
    created_at: Instant


class VersionDetail(VersionSummary):
    snapshot: dict[str, Any]


class VersionRestored(BaseModel):
    restored_version: int
