from pydantic import BaseModel, Field, ConfigDict, field_validator
from models.infra_item import InfraStatus
from schemas.base import Instant
from typing import Optional, List
from schemas._field_limits import (
    ENUM_STR,
    HOSTNAME,
    IP_ADDR,
    LONG_TEXT,
    NAME,
    NARROW_LABEL,
    SHORT_ENUM_STR,
    SHORT_LABEL,
    SLUG,
)


# ── Infra Item Schemas ───────────────────────────────────────────

_INFRA_STATUSES = tuple(s.value for s in InfraStatus)


def _infra_status(value):
    """ACTIVE / STANDBY / DECOMMISSIONED, any case (a 422 otherwise). The
    type is checked against the configured infra types in the router (400)."""
    if value is None:
        raise ValueError("status can't be empty")
    v = value.strip().upper()
    if v not in _INFRA_STATUSES:
        raise ValueError(f"status must be one of {', '.join(_INFRA_STATUSES)}")
    return v

class InfraItemCreate(BaseModel):
    name: str = Field(..., max_length=NAME)
    infra_type: Optional[str] = Field("OTHER", max_length=SHORT_ENUM_STR)
    status: Optional[str] = Field("ACTIVE", max_length=SHORT_ENUM_STR)
    ip_address: Optional[str] = Field(None, max_length=IP_ADDR)
    internal_ip: Optional[str] = Field(None, max_length=IP_ADDR)
    hostname: Optional[str] = Field(None, max_length=HOSTNAME)
    provider: Optional[str] = Field(None, max_length=NARROW_LABEL)
    region: Optional[str] = Field(None, max_length=NARROW_LABEL)
    os: Optional[str] = Field(None, max_length=NARROW_LABEL)
    point_of_presence: Optional[str] = Field(None, max_length=SHORT_LABEL)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)

    _v_status = field_validator("status")(_infra_status)


class InfraItemUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=NAME)
    infra_type: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    status: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    ip_address: Optional[str] = Field(None, max_length=IP_ADDR)
    internal_ip: Optional[str] = Field(None, max_length=IP_ADDR)
    hostname: Optional[str] = Field(None, max_length=HOSTNAME)
    provider: Optional[str] = Field(None, max_length=NARROW_LABEL)
    region: Optional[str] = Field(None, max_length=NARROW_LABEL)
    os: Optional[str] = Field(None, max_length=NARROW_LABEL)
    point_of_presence: Optional[str] = Field(None, max_length=SHORT_LABEL)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)

    _v_status = field_validator("status")(_infra_status)


class InfraItemResponse(BaseModel):
    id: str
    name: str
    infra_type: str
    status: str
    ip_address: Optional[str] = None
    internal_ip: Optional[str] = None
    hostname: Optional[str] = None
    provider: Optional[str] = None
    region: Optional[str] = None
    os: Optional[str] = None
    point_of_presence: Optional[str] = None
    notes: Optional[str] = None
    created_by: Optional[str] = None
    created_at: Instant
    updated_at: Instant

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class InfraLinkedEntitySummary(BaseModel):
    id: str
    title: str
    type: str  # 'finding', 'testcase', 'note'


class InfraItemDetailResponse(InfraItemResponse):
    linked_findings: List[InfraLinkedEntitySummary] = []
    linked_testcases: List[InfraLinkedEntitySummary] = []
    linked_notes: List[InfraLinkedEntitySummary] = []
    linked_count: int = 0


# ── Link/Unlink Schemas ─────────────────────────────────────────

class InfraLinkRequest(BaseModel):
    entity_type: str = Field(..., max_length=ENUM_STR)  # 'finding', 'testcase', 'note'
    entity_id: str = Field(..., max_length=SLUG)
