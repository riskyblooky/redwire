"""Schemas for infrastructure domains, engagement usage history
(assignments), the DNS check and the infra site settings."""

import re
from datetime import date
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from models.infra_domain import InfraDomainStatus
from schemas._field_limits import (
    HOSTNAME, ID_LIST, LONG_TEXT, NARROW_LABEL, NOTE, SHORT_ENUM_STR, UUID_FIELD,
)
from schemas.base import Instant, ResponseModel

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
    # Servers (infra item ids) the domain points at.
    server_ids: Optional[List[str]] = Field(None, max_length=ID_LIST)

    _v_name = field_validator("name")(normalize_domain)
    _v_status = field_validator("status")(_status)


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
    server_ids: Optional[List[str]] = Field(None, max_length=ID_LIST)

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


class InfraSettingsUpdate(BaseModel):
    dns_check_enabled: bool

