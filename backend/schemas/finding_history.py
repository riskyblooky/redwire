"""Finding history across a client's engagements (routers/finding_history.py)."""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from schemas._field_limits import NOTE, UUID_FIELD
from schemas.base import Instant, ResponseModel, WallClock
from schemas.user_ref import UserRef

Relation = Literal["STILL_OPEN", "REFOUND", "PARTIALLY_FIXED", "RELATED"]
ReviewOutcome = Literal["STILL_OPEN", "REFOUND", "PARTIALLY_FIXED", "FIXED", "NOT_TESTED"]
HistoryScope = Literal["tree", "exact"]


class FindingLinkCreate(BaseModel):
    finding_id: str = Field(..., max_length=UUID_FIELD, description="The newer finding (this engagement).")
    previous_finding_id: str = Field(..., max_length=UUID_FIELD,
                                     description="The older finding, in an earlier engagement of the same client.")
    relation: Relation = "STILL_OPEN"
    note: Optional[str] = Field(None, max_length=NOTE)


class FindingLinkUpdate(BaseModel):
    relation: Optional[Relation] = None
    note: Optional[str] = Field(None, max_length=NOTE)


class PreviousFindingRef(ResponseModel):
    """The older finding. ``visible`` false: the caller can't open its
    engagement, so nothing names it (title, number, engagement are null)."""
    visible: bool
    finding_id: Optional[str] = None
    title: Optional[str] = None
    report_number: Optional[str] = None
    severity: Optional[str] = None
    status: Optional[str] = None
    status_label: Optional[str] = None
    engagement_id: Optional[str] = None
    engagement_name: Optional[str] = None
    engagement_start: Optional[WallClock] = None
    # The older finding is gone (deleted, or not on this server after an
    # import): the snapshot is all there is.
    snapshot_only: bool = False


class FindingLinkResponse(ResponseModel, UserRef("created_by")):
    id: str
    finding_id: str
    relation: Relation
    relation_label: str
    note: Optional[str] = None
    previous: PreviousFindingRef
    # The line reports print under the newer finding.
    report_line: str
    created_at: Instant


class FindingLinksResponse(ResponseModel):
    items: List[FindingLinkResponse]
    total: int
    # Whether the finding's engagement has a client (no client: no history).
    has_client: bool
    can_edit: bool


class FindingSuggestionResponse(ResponseModel):
    previous_finding_id: str
    title: str
    severity: str
    status: str
    status_label: str
    report_number: Optional[str] = None
    engagement_id: str
    engagement_name: str
    engagement_start: Optional[WallClock] = None
    score: float
    reasons: List[str]  # template | title | assets
    suggested_relation: Relation


class FindingSuggestionsResponse(ResponseModel):
    items: List[FindingSuggestionResponse]


class FindingVerificationResponse(ResponseModel, UserRef("created_by")):
    id: str
    engagement_id: str
    outcome: Literal["FIXED", "NOT_TESTED"]
    outcome_label: str
    note: Optional[str] = None
    marked_fixed: bool
    previous: PreviousFindingRef
    created_at: Instant


class ReviewLinkedFinding(ResponseModel):
    link_id: str
    finding_id: str
    title: str
    relation: Relation
    relation_label: str


class ReviewItemResponse(ResponseModel):
    """One finding of an earlier engagement that was not closed there, and
    what this engagement recorded about it."""
    previous: PreviousFindingRef
    state: Literal["unreviewed", "linked", "verified"]
    links: List[ReviewLinkedFinding]
    verification: Optional[FindingVerificationResponse] = None


class ReviewListResponse(ResponseModel):
    items: List[ReviewItemResponse]
    total: int
    reviewed: int
    unreviewed: int
    # Earlier engagements of the client the caller can't open: their
    # findings are not listed.
    hidden_engagements: int
    has_client: bool
    can_edit: bool
    can_create: bool


class ReviewRecord(BaseModel):
    previous_finding_id: str = Field(..., max_length=UUID_FIELD)
    outcome: ReviewOutcome
    # Still open / Re-found / Partially fixed: link this existing finding,
    # or (``create_finding``) copy the older one into a new finding here.
    finding_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    create_finding: bool = False
    note: Optional[str] = Field(None, max_length=NOTE)
    # Fixed only: also move the older finding to its fixed status (needs
    # finding_edit on the older engagement).
    mark_previous_fixed: bool = False


class ReviewRecordResponse(ResponseModel):
    item: ReviewItemResponse
    created_finding_id: Optional[str] = None


class FindingHistorySettingsResponse(ResponseModel):
    scope: HistoryScope


class FindingHistorySettingsUpdate(BaseModel):
    scope: HistoryScope
