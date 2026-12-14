from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, ConfigDict, field_validator
from models.infra_item import CostPeriod, InfraStatus
from schemas.base import Instant, ResponseModel
from typing import Optional, List
from schemas._field_limits import (
    ENUM_STR,
    HOSTNAME,
    IP_ADDR,
    LONG_TEXT,
    NAME,
    NARROW_LABEL,
    NOTE,
    SHORT_ENUM_STR,
    SHORT_LABEL,
    SLUG,
)


# ── Cost (servers and domains) ──────────────────────────────────

COST_PERIODS = tuple(p.value for p in CostPeriod)
COST_PERIOD = 10  # infra_items / infra_domains.cost_period String(10)
# NUMERIC(12,2): up to 9,999,999,999.99 in the org currency.
COST_MAX = Decimal("9999999999.99")


def normalize_cost_period(value: Optional[str]) -> Optional[str]:
    """MONTHLY / YEARLY / ONE_TIME, any case or separator (a 422 otherwise);
    None clears it."""
    if value is None:
        return None
    v = value.strip().upper().replace("-", "_").replace(" ", "_")
    if not v:
        return None
    if v not in COST_PERIODS:
        raise ValueError(f"cost_period must be one of {', '.join(COST_PERIODS)}")
    return v


def CostAmount():  # noqa: N802 — a Field factory, used like a type
    return Field(None, ge=0, le=COST_MAX, max_digits=12, decimal_places=2)


# ── Usage: which engagement is using a server / domain right now ─

class InfraUsageEngagement(ResponseModel):
    """A current assignment on an engagement the caller can view."""
    assignment_id: str
    engagement_id: str
    engagement_name: Optional[str] = None
    client_name: Optional[str] = None
    purpose: Optional[str] = None
    started_on: date
    ended_on: Optional[date] = None


class InfraUsage(ResponseModel):
    """``in_use`` counts every current assignment; the engagements listed are
    only those the caller can view, the rest are ``restricted_count``
    (named nowhere). When not in use, ``idle_since`` is the day after the
    last assignment ended (or the day it was created, if never assigned)."""
    in_use: bool
    engagements: List[InfraUsageEngagement] = []
    restricted_count: int = 0
    idle_since: Optional[date] = None
    idle_days: Optional[int] = None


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
    expires_on: Optional[date] = None
    auto_renew: bool = False
    burned_on: Optional[date] = None
    burned_reason: Optional[str] = Field(None, max_length=NOTE)
    cost_amount: Optional[Decimal] = CostAmount()
    cost_period: Optional[str] = Field(None, max_length=COST_PERIOD)

    _v_status = field_validator("status")(_infra_status)
    _v_cost_period = field_validator("cost_period")(normalize_cost_period)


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
    expires_on: Optional[date] = None
    auto_renew: Optional[bool] = None
    burned_on: Optional[date] = None
    burned_reason: Optional[str] = Field(None, max_length=NOTE)
    cost_amount: Optional[Decimal] = CostAmount()
    cost_period: Optional[str] = Field(None, max_length=COST_PERIOD)

    _v_status = field_validator("status")(_infra_status)
    _v_cost_period = field_validator("cost_period")(normalize_cost_period)

    @field_validator("auto_renew")
    @classmethod
    def _v_auto_renew(cls, v):
        if v is None:
            raise ValueError("auto_renew can't be cleared")
        return v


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
    expires_on: Optional[date] = None
    auto_renew: bool = False
    burned_on: Optional[date] = None
    burned_reason: Optional[str] = None
    last_expiry_notice_days: Optional[int] = None
    cost_amount: Optional[float] = None
    cost_period: Optional[str] = None
    # cost_amount as a monthly run rate (yearly / 12; none for one-time).
    monthly_cost: Optional[float] = None
    # Filled in by the list and detail reads (None elsewhere).
    usage: Optional[InfraUsage] = None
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


class InfraServerDomainRef(ResponseModel):
    """A domain that points at this server."""
    id: str
    name: str
    status: str
    expires_on: Optional[date] = None


class InfraItemDetailResponse(InfraItemResponse):
    domains: List[InfraServerDomainRef] = []
    linked_findings: List[InfraLinkedEntitySummary] = []
    linked_testcases: List[InfraLinkedEntitySummary] = []
    linked_notes: List[InfraLinkedEntitySummary] = []
    linked_count: int = 0


# ── Link/Unlink Schemas ─────────────────────────────────────────

class InfraLinkRequest(BaseModel):
    entity_type: str = Field(..., max_length=ENUM_STR)  # 'finding', 'testcase', 'note'
    entity_id: str = Field(..., max_length=SLUG)
