from pydantic import BaseModel, Field, ConfigDict, field_validator
from typing import Annotated, Optional, List
from models.engagement import EngagementStatus
from utils.status_roles import ENGAGEMENT_INITIAL
from schemas.user import UserSummary
from schemas.rbac import EngagementAssignmentCreate, EngagementAssignmentResponse
from schemas.client import ClientResponse as ClientSchemaResponse
from schemas.finding import TagSummary
from schemas._field_limits import (
    CLASSIFICATION_LEVEL,
    CLASSIFICATION_SUFFIX,
    ID_LIST,
    IdStr,
    LONG_TEXT,
    NAME,
    NARROW_LABEL,
    REPORT_REFERENCE,
    SCORE_MODEL,
    SCORE_MODEL_LIST,
    UUID_FIELD,
)
from schemas.base import Instant, ResponseModel, WallClock, read_fields


# ── Phase Schemas ────────────────────────────────────────────────

class EngagementPhaseResponse(BaseModel):
    id: str
    engagement_id: str
    phase_name: str
    sort_order: int
    planned_start: Optional[WallClock] = None
    planned_end: Optional[WallClock] = None

    model_config = ConfigDict(from_attributes=True)

class EngagementPhaseUpdate(BaseModel):
    id: str = Field(..., max_length=UUID_FIELD)
    planned_start: Optional[WallClock] = None
    planned_end: Optional[WallClock] = None
    # Conditional write (Planning's Undo): when sent, the phase must still have
    # these dates (null = undated) or the whole request is refused with 409.
    expected_planned_start: Optional[WallClock] = None
    expected_planned_end: Optional[WallClock] = None


# ── Engagement Schemas ───────────────────────────────────────────

def _blank_to_none(v):
    if isinstance(v, str):
        v = " ".join(v.split())
        return v or None
    return v

class EngagementBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=NAME)
    client_name: str = Field(..., min_length=1, max_length=NAME)
    client_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    engagement_type: str = Field(..., max_length=NARROW_LABEL)
    status: Optional[EngagementStatus] = ENGAGEMENT_INITIAL
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    scope: Optional[str] = Field(None, max_length=LONG_TEXT)
    objectives: Optional[str] = Field(None, max_length=LONG_TEXT)
    start_date: Optional[WallClock] = None
    end_date: Optional[WallClock] = None
    # Portion marking
    marking_profile_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    default_classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    default_classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    ceiling_classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    custom_fields: Optional[dict] = None
    # Scoring policy: allowed model ids (null ⇒ inherit site), default model id.
    allowed_score_models: Optional[List[Annotated[str, Field(max_length=SCORE_MODEL)]]] = Field(None, max_length=SCORE_MODEL_LIST)
    default_score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    # Default report reference: prefills the generator (the last report's wins).
    report_reference: Optional[str] = Field(None, max_length=REPORT_REFERENCE)
    _report_reference = field_validator("report_reference", mode="before")(_blank_to_none)

class EngagementCreate(EngagementBase):
    # Override the Base's optional start_date to hard-require it at
    # create time. Existing rows may still be null (legacy imports,
    # older creates) — the DB column stays nullable so we don't have
    # to backfill — but every NEW engagement must anchor to a start
    # date so calendar/phase math has a real value to work with.
    start_date: WallClock
    assigned_user_ids: Optional[List[IdStr]] = Field([], max_length=ID_LIST)
    assignments: Optional[List[EngagementAssignmentCreate]] = Field([], max_length=ID_LIST)
    # Optional tag ids at create time — same shape as findings/testcases.
    # Foreign / unknown ids are silently dropped by the .in_() lookup so a
    # stale client can't poison the row with junk associations.
    tag_ids: Optional[List[IdStr]] = Field([], max_length=ID_LIST)

class EngagementUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    client_name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    client_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    engagement_type: Optional[str] = Field(None, max_length=NARROW_LABEL)
    status: Optional[EngagementStatus] = None
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    scope: Optional[str] = Field(None, max_length=LONG_TEXT)
    objectives: Optional[str] = Field(None, max_length=LONG_TEXT)
    start_date: Optional[WallClock] = None
    end_date: Optional[WallClock] = None
    marking_profile_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    default_classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    default_classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    ceiling_classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    assigned_user_ids: Optional[List[IdStr]] = Field(None, max_length=ID_LIST)
    assignments: Optional[List[EngagementAssignmentCreate]] = Field(None, max_length=ID_LIST)
    # None = don't touch, [] = clear all — same semantics as findings.
    tag_ids: Optional[List[IdStr]] = Field(None, max_length=ID_LIST)
    custom_fields: Optional[dict] = None
    allowed_score_models: Optional[List[Annotated[str, Field(max_length=SCORE_MODEL)]]] = Field(None, max_length=SCORE_MODEL_LIST)
    default_score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    report_reference: Optional[str] = Field(None, max_length=REPORT_REFERENCE)
    _report_reference = field_validator("report_reference", mode="before")(_blank_to_none)
    # On a date change, phases the automatic layout doesn't re-spread (someone
    # adjusted them) are shifted by this many days in the same transaction, so
    # a Planning move is one atomic save. Ignored when the dates don't change.
    shift_phases_days: Optional[int] = Field(None, ge=-36500, le=36500)
    # Conditional write (Planning's Undo): when sent, the engagement must still
    # have these dates (null end = open-ended) or the update is refused with 409.
    expected_start_date: Optional[WallClock] = None
    expected_end_date: Optional[WallClock] = None

class EngagementResponse(read_fields(EngagementBase)):
    id: str
    status: EngagementStatus
    created_by: Optional[str] = None  # NULL once the user is deleted
    created_at: Instant
    updated_at: Instant
    updated_by: Optional[str] = None
    assigned_users: List[UserSummary] = []
    assignment_details: List["EngagementAssignmentResponse"] = []
    client: Optional[ClientSchemaResponse] = None
    phases: List[EngagementPhaseResponse] = []
    tags: List[TagSummary] = []

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ── Tab counts and link maps ────────────────────────────────────────────


class EngagementCounts(ResponseModel):
    """Tab-badge counts; a count the caller can't view is left out."""
    assets: Optional[int] = None
    testcases: Optional[int] = None
    testcases_executed: Optional[int] = None
    findings: Optional[int] = None
    findings_critical: Optional[int] = None
    attack_techniques: Optional[int] = None
    notes: Optional[int] = None
    vault: Optional[int] = None
    evidence: Optional[int] = None
    cleanup: Optional[int] = None
    cleanup_pending: Optional[int] = None


class TitledRef(ResponseModel):
    id: str
    title: str


class NamedRef(ResponseModel):
    id: str
    name: str


class NoteLinks(ResponseModel):
    """Per resource type: resource id -> the notes linked to it."""
    finding: dict[str, list[TitledRef]]
    testcase: dict[str, list[TitledRef]]
    asset: dict[str, list[TitledRef]]
    vault_item: dict[str, list[TitledRef]]
    cleanup_artifact: dict[str, list[TitledRef]]


class AssetLinks(ResponseModel):
    """Per resource type: asset id -> the records linked to it."""
    finding: dict[str, list[TitledRef]]
    testcase: dict[str, list[TitledRef]]


class IntelLinks(ResponseModel):
    finding: dict[str, list[TitledRef]]
    testcase: dict[str, list[TitledRef]]


class InfraLinks(ResponseModel):
    finding: dict[str, list[NamedRef]]
    testcase: dict[str, list[NamedRef]]


class IntelInfraLinks(ResponseModel):
    """Finding / test case id -> the intel items / infra items linked to it."""
    intel: IntelLinks
    infra: InfraLinks
