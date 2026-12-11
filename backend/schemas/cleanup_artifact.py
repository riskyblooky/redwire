from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant, read_fields
from typing import Optional, List
from models.cleanup_artifact import CleanupArtifactStatus
from schemas._field_limits import (
    CLASSIFICATION_LEVEL,
    CLASSIFICATION_SUFFIX,
    LONG_TEXT,
    NARROW_LABEL,
    TITLE,
    UUID_FIELD,
)
from schemas.user_ref import UserRef
from utils.status_roles import CLEANUP_INITIAL


class LinkedFindingSummary(BaseModel):
    id: str
    title: str
    severity: str

    model_config = ConfigDict(from_attributes=True)


class LinkedTestCaseSummary(BaseModel):
    id: str
    title: str

    model_config = ConfigDict(from_attributes=True)


class LinkedAssetSummary(BaseModel):
    id: str
    name: str
    identifier: str

    model_config = ConfigDict(from_attributes=True)


class CleanupArtifactBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=TITLE)
    artifact_type: str = Field(..., max_length=NARROW_LABEL)
    status: Optional[CleanupArtifactStatus] = CLEANUP_INITIAL
    location: Optional[str] = Field(None, max_length=TITLE)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    cleanup_notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)


class CleanupArtifactCreate(CleanupArtifactBase):
    engagement_id: str = Field(..., max_length=UUID_FIELD)


class CleanupArtifactUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=TITLE)
    artifact_type: Optional[str] = Field(None, max_length=NARROW_LABEL)
    status: Optional[CleanupArtifactStatus] = None
    location: Optional[str] = Field(None, max_length=TITLE)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    cleanup_notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)


class CleanupArtifactResponse(read_fields(CleanupArtifactBase), UserRef("created_by"), UserRef("cleaned_by")):
    id: str
    engagement_id: str
    cleaned_at: Optional[Instant] = None
    created_at: Instant
    updated_at: Instant
    updated_by: Optional[str] = None
    findings: List[LinkedFindingSummary] = []
    testcases: List[LinkedTestCaseSummary] = []
    assets: List[LinkedAssetSummary] = []

    # Who, by name (filled in by utils.user_refs for any route returning this).
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

