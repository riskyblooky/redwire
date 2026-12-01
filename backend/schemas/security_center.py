"""Response models for /admin/security (Security Center)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from schemas.base import ResponseModel, Timestamp
from schemas.page import Page
from schemas.user_ref import UserRef
from pydantic import BaseModel
from pydantic import Field

CheckStatus = Literal["pass", "warn", "fail", "info"]


class SecurityEvent(UserRef("actor"), ResponseModel):
    """``user_id`` / ``username`` name the account the event is about (for a
    failed sign-in, the name typed); ``actor`` is who did it."""
    id: str
    created_at: Optional[Timestamp] = None
    event_type: str
    outcome: str
    user_id: Optional[str] = None
    username: Optional[str] = None
    ip: Optional[str] = None
    user_agent: Optional[str] = None
    reason: Optional[str] = None
    details: Optional[dict[str, Any]] = None


SecurityEventPage = Page[SecurityEvent]


class HourlySignins(ResponseModel):
    bucket: Timestamp
    success: int
    failure: int


class SigninIp(ResponseModel):
    ip: str
    failures: int
    usernames: int
    last: Optional[Timestamp] = None


class SigninUsername(ResponseModel):
    username: str
    failures: int
    ips: int
    last: Optional[Timestamp] = None


class SigninTotals(ResponseModel):
    logins_ok: int
    logins_failed: int
    mfa_failed: int
    rate_limited: int
    failing_ips: int
    hourly: list[HourlySignins]


class SigninSummary(SigninTotals):
    hours: int
    counts: dict[str, int]  # "<event_type>:<outcome>" -> count
    top_ips: list[SigninIp]
    top_usernames: list[SigninUsername]


class HourlyTraffic(ResponseModel):
    bucket: Timestamp
    requests: int
    s4xx: int
    s5xx: int
    flagged: int


class CountRow(ResponseModel):
    value: str
    count: int


class TrafficIp(ResponseModel):
    ip: str
    requests: int
    errors: int
    flagged: int
    last: Optional[Timestamp] = None


class IngestStatus(ResponseModel):
    configured: bool
    path: str
    last_ingest: Optional[Timestamp] = None
    pending_bytes: Optional[int] = None


class TrafficTotals(ResponseModel):
    requests: int
    unique_ips: int
    s4xx: int
    s5xx: int
    s429: int
    probes: int
    scanner: int
    hourly: list[HourlyTraffic]


class TrafficSummary(TrafficTotals):
    hours: int
    top_ips: list[TrafficIp]
    top_404: list[CountRow]
    top_probes: list[CountRow]
    top_user_agents: list[CountRow]
    flagged_user_agents: list[CountRow]
    top_5xx: list[CountRow]
    ingest: IngestStatus


class HttpRequestRow(ResponseModel):
    id: str
    ts: Optional[Timestamp] = None
    ip: Optional[str] = None
    method: Optional[str] = None
    path: Optional[str] = None
    status: int
    bytes: Optional[int] = None
    duration_ms: Optional[int] = None
    host: Optional[str] = None
    user_agent: Optional[str] = None
    referer: Optional[str] = None
    area: Optional[str] = None
    flags: list[str]


HttpRequestPage = Page[HttpRequestRow]


class TrafficDay(ResponseModel):
    day: Timestamp
    requests: int
    s4xx: int
    s5xx: int
    s429: int
    probes: int
    scanner: int


class SecurityAccount(ResponseModel):
    id: str
    username: str
    full_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_active: bool
    auth_provider: str
    mfa: bool
    last_login: Optional[Timestamp] = None
    last_active: Optional[Timestamp] = None
    created_at: Optional[Timestamp] = None
    last_ip: Optional[str] = None
    failed_24h: int
    active_tokens: int
    privileged: bool
    dormant: bool
    must_change_password: bool
    can_manage: bool  # the caller may act on this account


class SecurityToken(ResponseModel):
    id: str
    name: str
    token_prefix: str
    permission: str
    user_id: str
    username: Optional[str] = None
    created_at: Optional[Timestamp] = None
    last_used_at: Optional[Timestamp] = None
    expires_at: Optional[Timestamp] = None
    is_active: bool
    flags: list[str]


class Accounts(ResponseModel):
    users: list[SecurityAccount]
    tokens: list[SecurityToken]
    dormant_days: int
    stale_token_days: int


class SensitiveActivity(UserRef("actor"), ResponseModel):
    id: str
    created_at: Optional[Timestamp] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    resource_name: Optional[str] = None
    engagement_id: Optional[str] = None
    details: Optional[str] = None


SensitiveActivityPage = Page[SensitiveActivity]


class PostureCheck(ResponseModel):
    id: str
    title: str
    status: CheckStatus
    detail: str
    fix: str
    category: str


class Posture(ResponseModel):
    checks: list[PostureCheck]
    tally: dict[CheckStatus, int]
    generated_at: Timestamp


class AttentionItem(ResponseModel):
    severity: Literal["high", "medium"]
    title: str
    detail: str
    tab: str
    ip: Optional[str] = None


class Overview(ResponseModel):
    version: str
    signins: SigninTotals
    traffic: TrafficTotals
    posture: dict[CheckStatus, int]
    tls: Optional[PostureCheck] = None
    attention: list[AttentionItem]


class Retention(ResponseModel):
    http_days: int
    events_days: int
    rollup_days: int


class SecuritySettings(ResponseModel):
    retention: Retention



class RetentionUpdate(BaseModel):
    http_days: Optional[int] = Field(None, ge=1, le=90)
    events_days: Optional[int] = Field(None, ge=30, le=3650)
    rollup_days: Optional[int] = Field(None, ge=30, le=3650)
