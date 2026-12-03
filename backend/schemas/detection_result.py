"""Configurable test case detection results (docs/configurable-statuses.md §3)."""

from typing import Optional

from pydantic import BaseModel, Field

_HEX = r"^#[0-9a-fA-F]{6}$"
_KEY = r"^[A-Z][A-Z0-9_]{0,49}$"


class DetectionResultResponse(BaseModel):
    key: str
    label: str
    color: str
    sort_order: int
    outcome: str
    #: The column default (NOT_ASSESSED): renamable, not deletable.
    is_default: bool = False
    #: Test cases with this result (administrators only; null otherwise).
    usage: Optional[int] = None


class DetectionOutcomeResponse(BaseModel):
    outcome: str
    description: str


class DetectionResultCatalogResponse(BaseModel):
    results: list[DetectionResultResponse]
    outcomes: list[DetectionOutcomeResponse]


class DetectionResultCreate(BaseModel):
    key: Optional[str] = Field(None, max_length=50, pattern=_KEY)
    label: str = Field(..., min_length=1, max_length=100)
    color: str = Field("#64748b", max_length=7, pattern=_HEX)
    outcome: str = Field(..., max_length=20)


class DetectionResultUpdate(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=100)
    color: Optional[str] = Field(None, max_length=7, pattern=_HEX)
    outcome: Optional[str] = Field(None, max_length=20)


class DetectionResultOrder(BaseModel):
    keys: list[str] = Field(..., min_length=1, max_length=100)
