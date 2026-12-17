"""Responses of the cross-engagement work views: the remediation queue
(GET /remediation/queue), an asset's "seen before" list
(GET /assets/{asset_id}/seen-before) and the caller's own queue
(GET /users/me/queue)."""

from __future__ import annotations

from typing import List, Optional

from schemas.base import Instant, ResponseModel, WallClock


# ── Remediation queue ───────────────────────────────────────────────────

class RemediationQueueRow(ResponseModel):
    engagement_id: str
    engagement_name: str
    client_name: Optional[str] = None
    status: str
    start_date: Optional[WallClock] = None
    end_date: Optional[WallClock] = None
    #: Every finding, excluded ones included.
    total_findings: int
    #: Findings whose status isn't *excluded* (the remediation denominator).
    counted_findings: int
    fixed_findings: int
    open_findings: int
    #: fixed ÷ counted, as the client analytics compute it; None with nothing counted.
    remediation_pct: Optional[float] = None
    open_critical: int
    open_high: int
    #: Outstanding cleanup artifacts; None when the caller can't view cleanup there.
    pending_cleanup: Optional[int] = None
    #: Days since the oldest open finding was created; None with nothing open.
    oldest_open_days: Optional[int] = None
    oldest_open_created_at: Optional[Instant] = None


class RemediationQueue(ResponseModel):
    items: List[RemediationQueueRow]


# ── Seen before ─────────────────────────────────────────────────────────

class AssetSeenBeforeRow(ResponseModel):
    asset_id: str
    asset_name: str
    identifier: str
    is_pwned: bool
    engagement_id: str
    engagement_name: str
    client_name: Optional[str] = None
    engagement_status: str
    start_date: Optional[WallClock] = None
    end_date: Optional[WallClock] = None
    #: Non-excluded findings linked to the asset there; None without finding_view.
    finding_count: Optional[int] = None


class AssetSeenBefore(ResponseModel):
    #: The comparison form every engagement was matched on.
    match_key: str
    items: List[AssetSeenBeforeRow]
    #: Matching engagements in all; more than ``items`` when the list was cut
    #: to the newest (utils.work_queue.SEEN_BEFORE_MAX).
    total: int = 0


# ── My queue ────────────────────────────────────────────────────────────

class MyQueueItem(ResponseModel):
    id: str
    title: str
    link: Optional[str] = None
    subtitle: Optional[str] = None
    severity: Optional[str] = None
    status_label: Optional[str] = None
    #: Finding / template library ("finding", "testcase", "runbook").
    library: Optional[str] = None
    #: When it started waiting (status change, mention, submission).
    at: Optional[Instant] = None
    #: An engagement's end date (as entered, not shifted).
    due: Optional[WallClock] = None


class MyQueueGroup(ResponseModel):
    total: int
    items: List[MyQueueItem]


class MyQueue(ResponseModel):
    reviews: MyQueueGroup
    mentions: MyQueueGroup
    ending_soon: MyQueueGroup
    #: None when the caller curates no template library.
    template_reviews: Optional[MyQueueGroup] = None
