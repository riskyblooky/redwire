"""
schemas/imports.py — Pydantic models for the import preview/commit flow.
"""

from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant, ResponseModel, Timestamp
from typing import Optional
from schemas._field_limits import (
    CVSS_VECTOR,
    ENUM_STR,
    LONG_TEXT,
    NAME,
    SHORT_LABEL,
    TITLE,
    UUID_FIELD,
)
from schemas.user_ref import UserRef


class PreviewPort(BaseModel):
    port_number: int
    protocol: str = Field("TCP", max_length=ENUM_STR)
    service_name: Optional[str] = Field(None, max_length=SHORT_LABEL)
    state: str = Field("OPEN", max_length=ENUM_STR)
    version: Optional[str] = Field(None, max_length=SHORT_LABEL)


class PreviewAsset(BaseModel):
    index: int
    name: str = Field(..., max_length=NAME)
    asset_type: str = Field(..., max_length=SHORT_LABEL)
    identifier: str = Field(..., max_length=TITLE)
    description: str = Field("", max_length=LONG_TEXT)
    ports: list[PreviewPort] = []
    is_duplicate: bool = False          # True if identifier already exists in engagement
    # For a duplicate: how many of its ports the existing asset doesn't have
    # yet (the import adds them) and how many it already has (updated in place).
    new_port_count: int = 0
    known_port_count: int = 0


class PreviewFinding(BaseModel):
    index: int
    title: str = Field(..., max_length=TITLE)
    severity: str = Field(..., max_length=ENUM_STR)
    description: str = Field("", max_length=LONG_TEXT)
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=LONG_TEXT)
    cvss_score: Optional[float] = None
    cvss_vector: Optional[str] = Field(None, max_length=CVSS_VECTOR)
    category: Optional[str] = Field(None, max_length=SHORT_LABEL)
    affected_asset_count: int = 0
    # Identifiers of the hosts it was seen on (for the expandable row).
    affected_assets: list[str] = []
    is_duplicate: bool = False          # True if title already exists in engagement
    # For a duplicate: how many of its hosts the existing finding isn't
    # linked to yet (the import links them; nothing else changes).
    new_asset_link_count: int = 0


class PreviewResponse(BaseModel):
    source_tool: str = Field(..., max_length=SHORT_LABEL)
    assets: list[PreviewAsset] = []
    findings: list[PreviewFinding] = []
    warnings: list[str] = []
    metadata: dict = {}


class CommitRequest(BaseModel):
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    import_assets: bool = True
    import_findings: bool = True
    asset_indices: Optional[list[int]] = None   # None = all
    finding_indices: Optional[list[int]] = None  # None = all


class CommitResponse(BaseModel):
    assets_created: int = 0
    assets_skipped: int = 0
    findings_created: int = 0
    findings_skipped: int = 0
    ports_added: int = 0
    finding_asset_links: int = 0
    errors: list[str] = []
    scan_import_id: Optional[str] = None


class ScanImportResponse(UserRef("created_by"), UserRef("undone_by")):
    id: str
    engagement_id: str
    source_tool: str
    source_format: Optional[str] = None
    filename: Optional[str] = None
    command: Optional[str] = None
    scanner: Optional[str] = None
    scanner_version: Optional[str] = None
    started_at: Optional[Timestamp] = None
    finished_at: Optional[Timestamp] = None
    elapsed_seconds: Optional[float] = None
    summary: Optional[str] = None
    hosts_total: Optional[int] = None
    hosts_up: Optional[int] = None
    hosts_down: Optional[int] = None
    assets_created: int = 0
    assets_merged: int = 0
    findings_created: int = 0
    ports_added: int = 0
    created_at: Optional[Instant] = None
    undone_at: Optional[Instant] = None

    model_config = ConfigDict(from_attributes=True)


class ImportRecord(ResponseModel):
    """One record a scanner import created, and whether an undo would remove
    it now (``reason`` says why not). Response only."""
    kind: str                           # asset | port | finding
    id: str
    label: str
    asset_id: Optional[str] = None      # a port's asset
    asset_label: Optional[str] = None
    severity: Optional[str] = None      # findings
    removable: bool = True
    reason: Optional[str] = None


class ImportRecordsResponse(ResponseModel):
    """What an import created (GET /imports/scans/{scan_import_id}/records)."""
    scan_import_id: str
    undone_at: Optional[Instant] = None
    records: list[ImportRecord] = []


class ImportUndoResponse(ResponseModel):
    """The outcome of POST /imports/scans/{scan_import_id}/undo."""
    scan_import_id: str
    already_undone: bool = False
    message: str
    removed: list[ImportRecord] = []
    kept: list[ImportRecord] = []
