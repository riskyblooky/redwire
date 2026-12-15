"""Response model for GET /admin/system-status (Admin → About)."""

from __future__ import annotations

from typing import Literal, Optional

from schemas.base import ResponseModel, Timestamp

StatusState = Literal["ok", "warn", "fail", "unknown"]


class StatusDetail(ResponseModel):
    label: str
    value: str


class StatusItem(ResponseModel):
    """One probe. ``unknown``: the probe couldn't run or timed out (it
    doesn't raise ``overall``). ``usage_pct``: how full, when it applies."""
    key: str
    label: str
    state: StatusState
    summary: str
    details: list[StatusDetail]
    usage_pct: Optional[float] = None


class SystemStatus(ResponseModel):
    overall: Literal["ok", "warn", "fail"]
    generated_at: Timestamp
    items: list[StatusItem]
