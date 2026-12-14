"""Response models for /stats. In global mode a non-admin sees aggregate
rows with the identifying fields (user, engagement, client names) null."""

from __future__ import annotations

from typing import Optional

from schemas.base import ResponseModel, Timestamp


class OverviewStats(ResponseModel):
    total_findings: int
    total_engagements: int
    active_engagements: int
    total_evidence: int
    critical_high_findings: int
    critical_findings: int
    active_users: int
    total_users: int
    avg_cvss: float


class DateCount(ResponseModel):
    date: str  # YYYY-MM-DD
    count: int


class FindingsTimeline(ResponseModel):
    timeline: list[DateCount]
    start_date: Timestamp
    end_date: Timestamp


class SeverityCount(ResponseModel):
    severity: str
    count: int


class SeverityDistribution(ResponseModel):
    distribution: list[SeverityCount]


class Contributor(ResponseModel):
    username: Optional[str] = None
    full_name: Optional[str] = None
    profile_photo: Optional[str] = None
    role: str
    activity_count: int


class UserActivity(ResponseModel):
    top_contributors: list[Contributor]


class StatusCount(ResponseModel):
    status: str
    count: int


class EngagementStatusDistribution(ResponseModel):
    distribution: list[StatusCount]


class CategoryCount(ResponseModel):
    category: Optional[str] = None
    count: int


class FindingsByCategory(ResponseModel):
    categories: list[CategoryCount]


class FindingsByStatus(ResponseModel):
    statuses: list[StatusCount]


class TypeCount(ResponseModel):
    type: Optional[str] = None
    count: int


class EngagementTypes(ResponseModel):
    types: list[TypeCount]


class EngagementFindings(ResponseModel):
    engagement_id: Optional[str] = None
    engagement: Optional[str] = None
    client: Optional[str] = None
    findings_count: int
    avg_cvss: float


class ClientCount(ResponseModel):
    client: Optional[str] = None
    # The client record; None for a free-text client name (and when
    # identifiers are stripped).
    client_id: Optional[str] = None
    count: int


class EngagementMetrics(ResponseModel):
    avg_duration_days: float
    per_engagement: list[EngagementFindings]
    by_client: list[ClientCount]


class OperatorStats(ResponseModel):
    user_id: Optional[str] = None
    username: Optional[str] = None
    full_name: Optional[str] = None
    profile_photo: Optional[str] = None
    role: str
    last_active: Optional[Timestamp] = None
    total_findings: int
    critical: int
    high: int
    medium: int
    low: int
    info: int
    engagement_count: int
    testcases_total: int
    testcases_executed: int
    testcases_successful: int


class OperatorPerformance(ResponseModel):
    operators: list[OperatorStats]


class TestcaseCategoryStats(ResponseModel):
    category: Optional[str] = None
    total: int
    executed: int
    successful: int


class DetectionCount(ResponseModel):
    result: str
    outcome: str
    count: int


class TestcaseStats(ResponseModel):
    total: int
    executed: int
    successful: int
    execution_rate: float
    success_rate: float
    by_category: list[TestcaseCategoryStats]
    # Detection (whether the blue team caught it), by configured result and
    # by outcome. detection_rate = detected / assessed (partial counts apart).
    by_detection: list[DetectionCount] = []
    assessed: int = 0
    detected: int = 0
    partial: int = 0
    missed: int = 0
    detection_rate: float = 0


class CleanupStats(ResponseModel):
    total: int
    distribution: list[StatusCount]


class ClientStats(ResponseModel):
    client: Optional[str] = None
    # The client record; null for engagements grouped by free-text name.
    client_id: Optional[str] = None
    engagement_count: int
    avg_duration_days: float
    total_findings: int
    critical: int
    high: int
    medium: int
    low: int
    info: int
    avg_cvss: float
    engagement_types: list[TypeCount]


class ClientStatsList(ResponseModel):
    clients: list[ClientStats]


class ResourceTypeTime(ResponseModel):
    resource_type: str
    total_minutes: float
    sessions: int
    contributors: int
    pings: int


class TimeOnTask(ResponseModel):
    days: int
    by_resource_type: list[ResourceTypeTime]
    total_minutes: float
