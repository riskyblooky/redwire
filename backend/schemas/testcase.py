from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant, read_fields
from typing import Optional
from schemas.finding import TagSummary
from schemas.evidence import EvidenceResponse
from schemas._field_limits import (
    CLASSIFICATION_LEVEL,
    CLASSIFICATION_SUFFIX,
    ID_LIST,
    IdStr,
    LONG_TEXT,
    NARROW_LABEL,
    STATUS_KEY,
    TITLE,
    UUID_FIELD,
)
from schemas.user_ref import UserRef

class TestCaseBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=TITLE)
    category: str = Field(..., max_length=NARROW_LABEL)
    description: str = Field(..., max_length=LONG_TEXT)
    steps: Optional[str] = Field(None, max_length=LONG_TEXT)
    expected_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    actual_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    is_executed: Optional[bool] = False
    is_successful: Optional[bool] = None
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    custom_fields: Optional[dict] = None

class TestCaseCreate(TestCaseBase):
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    # A detection_results key; omitted → the database default (not assessed).
    detection_result: Optional[str] = Field(None, max_length=STATUS_KEY)
    parent_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    tag_ids: list[IdStr] = Field([], max_length=ID_LIST)
    attack_technique_ids: list[IdStr] = Field([], max_length=ID_LIST)
    # The test case template the form was filled from (picker), recorded as
    # source_template_id (template "where used", "changed since").
    template_id: Optional[str] = Field(None, max_length=UUID_FIELD)

class TestCaseUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=NARROW_LABEL)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    engagement_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    parent_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    steps: Optional[str] = Field(None, max_length=LONG_TEXT)
    expected_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    actual_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    is_executed: Optional[bool] = None
    is_successful: Optional[bool] = None
    detection_result: Optional[str] = Field(None, max_length=STATUS_KEY)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    tag_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    attack_technique_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    custom_fields: Optional[dict] = None
    # A template applied on the edit page: re-links source_template_id to it.
    template_id: Optional[str] = Field(None, max_length=UUID_FIELD)

class LinkedFindingResponse(BaseModel):
    id: str
    title: str
    severity: str

    model_config = ConfigDict(from_attributes=True)

class LinkedVaultItemResponse(BaseModel):
    id: str
    name: str
    item_type: str

    model_config = ConfigDict(from_attributes=True)

class LinkedCleanupArtifactResponse(BaseModel):
    id: str
    title: str
    artifact_type: str
    status: str

    model_config = ConfigDict(from_attributes=True)

class LinkedPortResponse(BaseModel):
    id: str
    port_number: int
    protocol: str
    service_name: Optional[str] = None
    state: str

    model_config = ConfigDict(from_attributes=True)

class TestCaseAssetPorts(BaseModel):
    """Ports of a linked asset that a test case covers (None = the whole asset)."""
    port_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)


class TestCaseLinkedAssetResponse(BaseModel):
    id: str
    name: str
    asset_type: str
    identifier: str
    port_ids: Optional[list[str]] = None
    linked_ports: list[LinkedPortResponse] = []

    model_config = ConfigDict(from_attributes=True)


class TestCaseResponse(read_fields(TestCaseBase), UserRef("created_by")):
    id: str
    engagement_id: str
    parent_id: Optional[str] = None
    detection_result: str = "NOT_ASSESSED"
    created_at: Instant
    updated_at: Instant
    executed_at: Optional[Instant] = None
    updated_by: Optional[str] = None
    unresolved_thread_count: int = 0
    findings: list[LinkedFindingResponse] = []
    vault_items: list[LinkedVaultItemResponse] = []
    assets: list[TestCaseLinkedAssetResponse] = []
    cleanup_artifacts: list[LinkedCleanupArtifactResponse] = []
    evidence: list[EvidenceResponse] = []
    tags: list[TagSummary] = []
    attack_technique_ids: list[str] = []
    # The runbook an apply made this from (None: made by hand, or the
    # runbook was deleted since). The item id goes None when the runbook's
    # items are edited.
    source_runbook_id: Optional[str] = None
    source_runbook_item_id: Optional[str] = None
    source_runbook_name: Optional[str] = None
    # The template it was made from and that template's revision then.
    source_template_id: Optional[str] = None
    source_template_revision: Optional[int] = None
    # Filled in by the global list (GET /testcases); None elsewhere.
    engagement_name: Optional[str] = None
    client_id: Optional[str] = None
    client_name: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
