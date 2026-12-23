from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List, Dict
from schemas.configurable_type import ConfigurableTypeResponse
from schemas._field_limits import DESCRIPTION, EMAIL, LONG_TEXT, NAME, UUID_FIELD
from schemas.base import Instant, ResponseModel, Timestamp, WallClock, read_fields


# ============ Client Schemas ============

class ClientBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    client_type_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    parent_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    contact_name: Optional[str] = Field(None, max_length=NAME)
    contact_email: Optional[str] = Field(None, max_length=EMAIL)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    custom_fields: Optional[dict] = None

class ClientCreate(ClientBase):
    pass

class ClientUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    client_type_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    parent_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    contact_name: Optional[str] = Field(None, max_length=NAME)
    contact_email: Optional[str] = Field(None, max_length=EMAIL)
    notes: Optional[str] = Field(None, max_length=LONG_TEXT)
    custom_fields: Optional[dict] = None

class ClientResponse(read_fields(ClientBase)):
    id: str
    sort_order: int
    client_type: Optional[ConfigurableTypeResponse] = None
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None
    engagement_count: int = 0

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class ClientTreeNode(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    client_type_id: Optional[str] = None
    client_type: Optional[ConfigurableTypeResponse] = None
    parent_id: Optional[str] = None
    sort_order: int = 0
    contact_name: Optional[str] = None
    contact_email: Optional[str] = None
    notes: Optional[str] = None
    custom_fields: Optional[dict] = None
    created_at: Instant
    updated_at: Instant
    engagement_count: int = 0
    children: List["ClientTreeNode"] = []

    model_config = ConfigDict(from_attributes=True)


# ============ Reorder Schema ============

class ClientReorderItem(BaseModel):
    id: str
    sort_order: int
    parent_id: Optional[str] = None

class ClientReorderRequest(BaseModel):
    items: List[ClientReorderItem]


# ============ Stats / Comparison Schemas ============

class EngagementSummary(BaseModel):
    """Per-engagement metrics, used for the Engagements list, Trends chart, and comparisons."""
    id: str
    name: str
    status: str
    engagement_type: Optional[str] = None
    client_id: Optional[str] = None
    client_name: Optional[str] = None
    start_date: Optional[WallClock] = None
    end_date: Optional[WallClock] = None
    finding_count: int = 0
    findings_by_severity: Dict[str, int] = Field(default_factory=dict)
    findings_by_status: Dict[str, int] = Field(default_factory=dict)
    open_findings: int = 0
    closed_findings: int = 0
    mttr_days: Optional[float] = None  # null if no closed findings


class ClientStatsResponse(BaseModel):
    client_id: str
    include_descendants: bool = False
    engagement_count: int = 0
    engagements_by_status: Dict[str, int] = Field(default_factory=dict)
    finding_count: int = 0
    findings_by_severity: Dict[str, int] = Field(default_factory=dict)
    findings_by_status: Dict[str, int] = Field(default_factory=dict)
    open_findings: int = 0
    closed_findings: int = 0
    mttr_days: Optional[float] = None
    first_engagement_at: Optional[WallClock] = None
    last_engagement_at: Optional[WallClock] = None


# ============ Client analytics (GET /clients/{id}/analytics) ============

class SeverityMttr(ResponseModel):
    severity: str
    mttr_days: Optional[float] = None
    count: int = 0  # fixed findings the average is over


class AgeingBucket(ResponseModel):
    bucket: str  # lt_30 | 30_90 | 90_180 | gt_180
    label: str
    by_severity: Dict[str, int]
    total: int


class EngagementRemediation(ResponseModel):
    engagement_id: str
    name: str
    start_date: Optional[WallClock] = None
    counted: int
    fixed: int
    resolved: int
    remediation_rate: Optional[float] = None  # percent; null with no counted findings
    mttr_days: Optional[float] = None


class ClientRemediation(ResponseModel):
    counted: int  # findings not in an excluded status
    fixed: int
    resolved: int
    open: int
    remediation_rate: Optional[float] = None  # fixed / counted, percent
    mttr_days: Optional[float] = None  # closed_at - created_at over fixed findings
    mttr_by_severity: List[SeverityMttr]
    ageing: List[AgeingBucket]  # open findings, by days since created
    per_engagement: List[EngagementRemediation]


class MonthPoint(ResponseModel):
    month: str  # YYYY-MM
    opened: int
    closed: int
    backlog: int  # open at month end
    critical_high_backlog: int
    critical_high_share: Optional[float] = None  # percent of the backlog


class DetectionCounts(ResponseModel):
    total: int
    executed: int
    detected: int
    partial: int
    missed: int
    not_assessed: int
    assessed: int
    detection_rate: Optional[float] = None  # detected / assessed, percent


class EngagementDetection(DetectionCounts):
    engagement_id: str
    name: str
    start_date: Optional[WallClock] = None


class ClientDetection(ResponseModel):
    engagements: List[EngagementDetection]  # chronological: the rate trend
    overall: DetectionCounts


class RecurringEngagement(ResponseModel):
    engagement_id: str
    name: str
    start_date: Optional[WallClock] = None
    status: str  # the finding's status key there
    status_label: str
    open: bool
    finding_count: int


class RecurringFinding(ResponseModel):
    key: str
    group_by: str  # template | title
    template_id: Optional[str] = None
    title: str  # as written in the latest engagement
    severity: str  # highest across the group
    engagement_count: int
    still_open: bool  # open in the latest engagement it appears in
    engagements: List[RecurringEngagement]


class RepeatChainEntry(ResponseModel):
    engagement_id: str
    name: str
    start_date: Optional[WallClock] = None
    finding_id: str
    title: str
    report_number: Optional[str] = None
    severity: str
    status: str
    status_label: str
    open: bool
    # How this finding was linked to the one before it (null: the first).
    relation: Optional[str] = None


class RepeatChain(ResponseModel):
    key: str
    title: str  # as written in the latest engagement shown
    severity: str
    engagement_count: int
    hidden_engagements: int  # engagements in the chain the caller can't open
    still_open: bool
    regressed: bool  # some link is "re-found"
    entries: List[RepeatChainEntry]


class RepeatCounts(ResponseModel):
    still_open: int
    refound: int
    partially_fixed: int
    related: int
    fixed: int
    not_tested: int
    repeat: int  # still open + re-found + partially fixed


class RepeatPerEngagement(ResponseModel):
    engagement_id: str
    name: str
    start_date: Optional[WallClock] = None
    repeat: int
    fixed: int
    not_tested: int


class ClientRepeatFindings(ResponseModel):
    counts: RepeatCounts
    per_engagement: List[RepeatPerEngagement]
    chains: List[RepeatChain]
    chains_total: int


class ClientAnalyticsResponse(ResponseModel):
    client_id: str
    include_descendants: bool
    range_start: str  # YYYY-MM-DD, the monthly series' range
    range_end: str
    remediation: ClientRemediation
    monthly: List[MonthPoint]
    detection: ClientDetection
    recurring: List[RecurringFinding]
    recurring_total: int  # groups before the cap
    repeat: ClientRepeatFindings  # from the finding links (docs/finding-history.md)


class EngagementCompareResponse(BaseModel):
    a: EngagementSummary
    b: EngagementSummary
    delta: Dict[str, object]  # finding_count, by_severity (dict), open_findings, closed_findings, mttr_days


class ClientAccessEntry(ResponseModel):
    """A user granted access to the client's engagements."""
    user_id: str
    username: str
    full_name: Optional[str] = None
    email: Optional[str] = None
    profile_photo: Optional[str] = None
    granted_at: Optional[Timestamp] = None



class ClientAccessGrant(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=UUID_FIELD)
