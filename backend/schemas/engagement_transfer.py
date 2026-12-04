"""Response models for engagement export / import. The import preview
echoes values read from the uploaded archive, so those are typed loosely
(a malformed archive must not turn into a 500 here)."""

from __future__ import annotations

from typing import Any, Optional

from schemas.base import ResponseModel


class ExportPreview(ResponseModel):
    vault_item_count: int
    webhook_rule_count: int = 0
    contains_plaintext_secrets: bool


class ArchivedEngagement(ResponseModel):
    name: Any = None
    client_name: Any = None
    engagement_type: Any = None
    status: Any = None
    start_date: Any = None
    end_date: Any = None
    description: Any = None


class ArchiveInfo(ResponseModel):
    exported_at: Any = None
    source_version: Any = None
    contains_plaintext_secrets: bool
    root_digest: Any = None


class ArchivedUser(ResponseModel):
    """A user referenced by the archive; when matched, ``suggested_id`` is
    the local account found by ``match`` ("id" or "username")."""
    id: str
    username: Any = None
    full_name: Any = None
    email: Any = None
    suggested_id: Optional[str] = None
    match: Optional[str] = None
    local_username: Optional[str] = None
    local_full_name: Optional[str] = None


class LocalUser(ResponseModel):
    id: str
    username: str
    full_name: str


class ImportPreview(ResponseModel):
    engagement_name: Any = None
    engagement: ArchivedEngagement
    archive: ArchiveInfo
    counts: dict[str, int]  # records per kind in the archive
    matched_users: list[ArchivedUser]
    unmatched_users: list[ArchivedUser]
    local_users: list[LocalUser]


class SkippedFile(ResponseModel):
    kind: str
    name: Optional[str] = None


class ImportResult(ResponseModel):
    id: str
    name: str
    message: str
    skipped_files: list[SkippedFile]  # files missing from the archive
