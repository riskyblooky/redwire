"""Schemas for infrastructure domains, engagement usage history
(assignments), the DNS check and the infra site settings."""

import re
from datetime import date
from decimal import Decimal
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from models.infra_domain import InfraDomainStatus
from schemas._field_limits import (
    HOSTNAME, ID_LIST, LONG_TEXT, NARROW_LABEL, NOTE, SHORT_ENUM_STR, UUID_FIELD,
)
from schemas.base import Instant, ResponseModel
from schemas.infra import COST_PERIOD, CostAmount, InfraUsage, normalize_cost_period

DOMAIN_STATUSES = tuple(s.value for s in InfraDomainStatus)

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def normalize_domain(value: str) -> str:
    """Lowercased, IDNA-encoded hostname with at least two labels; raises
    ValueError (a 422) otherwise. A trailing dot and surrounding spaces go."""
    v = (value or "").strip().rstrip(".").lower()
    if not v:
        raise ValueError("Domain name is required")
    try:
        v = v.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError("Not a valid domain name")
    labels = v.split(".")
    if len(v) > 253 or len(labels) < 2 or not all(_LABEL.match(lbl) for lbl in labels):
        raise ValueError("Not a valid domain name (e.g. example.com)")
    if labels[-1].isdigit():
        raise ValueError("Not a valid domain name: the top-level label can't be numeric")
    return v


def _status(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    v = value.strip().upper().replace(" ", "_")
    if v not in DOMAIN_STATUSES:
        raise ValueError(f"status must be one of {', '.join(DOMAIN_STATUSES)}")
    return v


# ── Domains ─────────────────────────────────────────────────────

class InfraDomainCreate(BaseModel):
    name: str = Field(..., max_length=HOSTNAME)
    registrar: Optional[str] = Field(None, max_length=NARROW_LABEL)
    purchased_on: Optional[date] = None
    expires_on: Optional[date] = None
    auto_renew: bool = False
    status: str = Field(InfraDomainStatus.AVAILABLE.value, max_length=SHORT_ENUM_STR)
    burned_on: Optional[date] = None
    burned_reason: Optional[str] = Field(None, max_length=NOTE)
    categorisation: Optional[str] = Field(None, max_length=NOTE)
    health_notes: Optional[str] = Field(None, max_length=NOTE)
    dns_provider: Optional[str] = Field(None, max_length=NARROW_LABEL)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    cost_amount: Optional[Decimal] = CostAmount()
    cost_period: Optional[str] = Field(None, max_length=COST_PERIOD)
    # Servers (infra item ids) the domain points at.
    server_ids: Optional[List[str]] = Field(None, max_length=ID_LIST)

    _v_name = field_validator("name")(normalize_domain)
    _v_status = field_validator("status")(_status)
    _v_cost_period = field_validator("cost_period")(normalize_cost_period)


class InfraDomainUpdate(BaseModel):
    """Only the fields sent change; null clears an optional one.
    ``server_ids`` replaces the linked servers when sent."""
    name: Optional[str] = Field(None, max_length=HOSTNAME)
    registrar: Optional[str] = Field(None, max_length=NARROW_LABEL)
    purchased_on: Optional[date] = None
    expires_on: Optional[date] = None
    auto_renew: Optional[bool] = None
    status: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    burned_on: Optional[date] = None
    burned_reason: Optional[str] = Field(None, max_length=NOTE)
    categorisation: Optional[str] = Field(None, max_length=NOTE)
    health_notes: Optional[str] = Field(None, max_length=NOTE)
    dns_provider: Optional[str] = Field(None, max_length=NARROW_LABEL)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    cost_amount: Optional[Decimal] = CostAmount()
    cost_period: Optional[str] = Field(None, max_length=COST_PERIOD)
    server_ids: Optional[List[str]] = Field(None, max_length=ID_LIST)

    _v_cost_period = field_validator("cost_period")(normalize_cost_period)

    @field_validator("name")
    @classmethod
    def _v_name(cls, v):
        if v is None:
            raise ValueError("name can't be cleared")
        return normalize_domain(v)

    @field_validator("status")
    @classmethod
    def _v_status(cls, v):
        if v is None:
            raise ValueError("status can't be cleared")
        return _status(v)

    @field_validator("auto_renew")
    @classmethod
    def _v_auto_renew(cls, v):
        if v is None:
            raise ValueError("auto_renew can't be cleared")
        return v


class InfraDomainServerRef(ResponseModel):
    id: str
    name: str
    infra_type: str
    status: str
    ip_address: Optional[str] = None
    hostname: Optional[str] = None


class InfraDomainResponse(ResponseModel):
    id: str
    name: str
    registrar: Optional[str] = None
    purchased_on: Optional[date] = None
    expires_on: Optional[date] = None
    auto_renew: bool = False
    status: str
    burned_on: Optional[date] = None
    burned_reason: Optional[str] = None
    categorisation: Optional[str] = None
    health_notes: Optional[str] = None
    dns_provider: Optional[str] = None
    notes: Optional[str] = None
    last_dns_check_at: Optional[Instant] = None
    last_dns_check_result: Optional[dict[str, Any]] = None
    last_expiry_notice_days: Optional[int] = None
    cost_amount: Optional[float] = None
    cost_period: Optional[str] = None
    # cost_amount as a monthly run rate (yearly / 12; none for one-time).
    monthly_cost: Optional[float] = None
    # Filled in by the list and detail reads (None elsewhere).
    usage: Optional[InfraUsage] = None
    servers: List[InfraDomainServerRef] = []
    created_at: Instant
    updated_at: Instant

    created_by: Optional[str] = None
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None


# ── Assignments (engagement usage history) ──────────────────────

class InfraAssignmentCreate(BaseModel):
    """Exactly one of infra_item_id / domain_id. ``confirm`` acknowledges a
    burned-domain or same-client warning (the first try answers 409)."""
    infra_item_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    domain_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    purpose: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    started_on: date
    ended_on: Optional[date] = None
    notes: Optional[str] = Field(None, max_length=NOTE)
    confirm: bool = False

    @model_validator(mode="after")
    def _one_target_and_dates(self):
        if bool(self.infra_item_id) == bool(self.domain_id):
            raise ValueError("Give exactly one of infra_item_id or domain_id")
        if self.ended_on and self.ended_on < self.started_on:
            raise ValueError("ended_on can't be before started_on")
        return self


class InfraAssignmentEnd(BaseModel):
    """End an assignment; today when no date is given."""
    ended_on: Optional[date] = None


class InfraAssignmentResponse(ResponseModel):
    id: str
    infra_item_id: Optional[str] = None
    domain_id: Optional[str] = None
    kind: Literal["server", "domain"]
    target_name: str
    target_type: Optional[str] = None  # server: infra_type; domain: status
    engagement_id: str
    engagement_name: Optional[str] = None
    client_id: Optional[str] = None
    client_name: Optional[str] = None
    purpose: Optional[str] = None
    started_on: date
    ended_on: Optional[date] = None
    is_active: bool
    notes: Optional[str] = None
    created_at: Instant
    updated_at: Instant

    created_by: Optional[str] = None
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None


class EngagementInfrastructureResponse(ResponseModel):
    engagement_id: str
    servers: List[InfraAssignmentResponse] = []
    domains: List[InfraAssignmentResponse] = []


# ── DNS check + settings ────────────────────────────────────────

class DnsRecordSet(ResponseModel):
    A: List[str] = []
    AAAA: List[str] = []
    CNAME: List[str] = []


class DnsCheckResponse(ResponseModel):
    records: DnsRecordSet
    matches_linked_servers: bool
    linked_addresses: List[str] = []
    unmatched_addresses: List[str] = []
    errors: dict[str, str] = {}
    checked_at: Instant


class InfraSettingsResponse(ResponseModel):
    dns_check_enabled: bool
    # ISO 4217 code every infra cost is in (one org currency).
    currency: str = "USD"


class InfraSettingsUpdate(BaseModel):
    """Only the settings sent change."""
    dns_check_enabled: Optional[bool] = None
    currency: Optional[str] = Field(None, max_length=3)

    @field_validator("currency")
    @classmethod
    def _v_currency(cls, v):
        if v is None:
            raise ValueError("currency can't be cleared")
        v = v.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", v):
            raise ValueError("currency must be a three-letter ISO 4217 code (e.g. USD, EUR)")
        return v


# ── Summary strip ───────────────────────────────────────────────

class InfraKindSummary(ResponseModel):
    total: int
    in_use: int        # has a current assignment (any engagement)
    idle: int          # live (not decommissioned / retired / expired) and not in use
    burned: int
    expiring_30: int   # expires within 30 days (or lapsed but not yet marked expired)


class InfraSummaryResponse(ResponseModel):
    currency: str
    servers: InfraKindSummary
    domains: InfraKindSummary
    # Monthly run rate of live servers and domains (yearly / 12, one-time
    # costs left out), and the part of it on items not in use.
    monthly_spend: float
    idle_monthly_spend: float


# ── Bulk ────────────────────────────────────────────────────────

BULK_MAX = 200
BULK_TEXT_MAX = BULK_MAX * 300


class InfraDomainBulkAdd(BaseModel):
    """Pasted domains, one per line (or separated by spaces, commas or
    semicolons; ``#`` starts a comment). The other fields apply to every
    domain created. Existing names are skipped, invalid ones reported."""
    text: str = Field(..., max_length=BULK_TEXT_MAX)
    registrar: Optional[str] = Field(None, max_length=NARROW_LABEL)
    purchased_on: Optional[date] = None
    expires_on: Optional[date] = None
    auto_renew: bool = False
    status: str = Field(InfraDomainStatus.AVAILABLE.value, max_length=SHORT_ENUM_STR)
    dns_provider: Optional[str] = Field(None, max_length=NARROW_LABEL)
    cost_amount: Optional[Decimal] = CostAmount()
    cost_period: Optional[str] = Field(None, max_length=COST_PERIOD)

    _v_status = field_validator("status")(_status)
    _v_cost_period = field_validator("cost_period")(normalize_cost_period)


class InfraBulkInvalid(ResponseModel):
    value: str
    error: str


class InfraDomainBulkAddResponse(ResponseModel):
    created: List[InfraDomainResponse] = []
    existing: List[str] = []     # already registered: skipped
    duplicates: List[str] = []   # repeated in the paste: added once
    invalid: List[InfraBulkInvalid] = []


class InfraBulkAction(BaseModel):
    """One action on many servers or domains.

    - ``set_status``: ``status`` (a server or domain status) on each.
    - ``burn``: status BURNED, burned_on today unless already set, and
      ``burned_reason`` when given.
    - ``end_assignments``: end each one's current assignments (on
      ``ended_on``, today by default); assignments on engagements the caller
      can't view are left alone and reported as skipped."""
    kind: Literal["server", "domain"]
    action: Literal["set_status", "burn", "end_assignments"]
    ids: List[str] = Field(..., min_length=1, max_length=BULK_MAX)
    status: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    burned_reason: Optional[str] = Field(None, max_length=NOTE)
    ended_on: Optional[date] = None

    @field_validator("ids")
    @classmethod
    def _v_ids(cls, v):
        if any(not i or len(i) > UUID_FIELD for i in v):
            raise ValueError(f"ids must be non-empty and at most {UUID_FIELD} characters")
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def _v_action(self):
        if self.action == "set_status" and not self.status:
            raise ValueError("set_status needs a status")
        return self


class InfraBulkSkipped(ResponseModel):
    id: str
    name: str
    reason: str


class InfraBulkResponse(ResponseModel):
    action: str
    updated: int = 0                # items changed
    unchanged: int = 0              # already in that state / nothing to end
    ended_assignments: int = 0
    skipped: List[InfraBulkSkipped] = []

