"""Response models for platform-level routes: health, root, changelog,
help, admin config."""

from __future__ import annotations

from schemas.base import ResponseModel


class RootInfo(ResponseModel):
    message: str
    version: str
    docs: str


class Health(ResponseModel):
    status: str
    service: str
    version: str
    commit: str  # short SHA, or "unknown"
    build_time: str  # or "unknown"


class ChangelogEntry(ResponseModel):
    version: str
    date: str
    body: str  # Markdown


class Changelog(ResponseModel):
    current_version: str
    entries: list[ChangelogEntry]


class UnseenChangelog(Changelog):
    """``entries``: the releases newer than the caller last saw."""
    has_unseen: bool


class HelpDocInfo(ResponseModel):
    slug: str
    title: str
    description: str
    admin_only: bool


class HelpDoc(ResponseModel):
    slug: str
    title: str
    content: str  # Markdown


class AdminConfig(ResponseModel):
    session_timeout_hours: float


class TemporaryPassword(ResponseModel):
    """Shown once; the user must change it at next sign-in."""
    temporary_password: str


class TemplateUsage(ResponseModel):
    """After POST /<templates>/{id}/use: the template's new usage count."""
    id: str
    usage_count: int


class UploadLimits(ResponseModel):
    """Per-kind upload caps in bytes, as the server enforces them."""
    evidence: int
    intel_attachment: int
    vault_file: int
