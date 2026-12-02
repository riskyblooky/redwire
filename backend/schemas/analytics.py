"""Response model for /analytics/dashboard-stats. In global mode a
non-admin gets the identifying fields (titles, names, ids) null."""

from __future__ import annotations

from typing import Optional

from schemas.base import ResponseModel, Timestamp, WallClockTimestamp
from schemas.user_ref import UserRef


class ActiveEngagements(ResponseModel):
    total: int
    in_progress: int
    planning: int
    reporting: int


class SeverityBreakdown(ResponseModel):
    severity: str
    count: int
    color: str  # a Tailwind class


class StatusBreakdown(ResponseModel):
    status: str
    label: str
    count: int


class FindingTotals(ResponseModel):
    total: int
    critical: int
    resolved_this_month: int
    severity_breakdown: list[SeverityBreakdown]
    status_breakdown: list[StatusBreakdown]


class TopFinding(ResponseModel):
    id: str
    title: Optional[str] = None
    severity: Optional[str] = None
    status: Optional[str] = None
    engagement_id: Optional[str] = None
    engagement_name: Optional[str] = None
    created_at: Optional[Timestamp] = None


class MyEngagement(ResponseModel):
    id: str
    name: str
    client_name: Optional[str] = None
    status: str
    engagement_type: Optional[str] = None
    start_date: Optional[WallClockTimestamp] = None
    end_date: Optional[WallClockTimestamp] = None
    finding_count: int
    testcase_count: int
    user_role: Optional[str] = None


class UpcomingEngagement(ResponseModel):
    id: Optional[str] = None
    name: Optional[str] = None
    client_name: Optional[str] = None
    status: str
    start_date: Optional[WallClockTimestamp] = None
    end_date: Optional[WallClockTimestamp] = None


class TeamUtilization(ResponseModel):
    total_operators: int
    assigned_operators: int
    utilization_pct: int


class RecentActivity(UserRef("actor"), ResponseModel):
    id: str
    type: str
    title: str
    time: Timestamp
    severity: Optional[str] = None
    action: str
    resource_id: Optional[str] = None
    engagement_id: Optional[str] = None
    engagement_name: Optional[str] = None
    resource_name: Optional[str] = None


class PersonalStats(ResponseModel):
    my_active_engagements: int
    my_open_findings: int
    my_pending_tests: int
    my_findings_this_month: int
    my_pending_cleanup: int
    my_unread_notifications: int


class DashboardStats(ResponseModel):
    active_engagements: ActiveEngagements
    findings: FindingTotals
    top_findings: list[TopFinding]
    pending_cleanup: int
    my_engagements: list[MyEngagement]
    upcoming_engagements: list[UpcomingEngagement]
    team_utilization: TeamUtilization
    recent_activity: list[RecentActivity]
    personal_stats: PersonalStats
    engagement_id: Optional[str] = None  # echoed for client verification
