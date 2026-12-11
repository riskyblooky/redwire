"""Template workflow display + review policy (docs/configurable-statuses.md §4)."""

from typing import Optional

from pydantic import BaseModel, Field
from schemas._field_limits import HEX_COLOR

_HEX = r"^#[0-9a-fA-F]{6}$"


class TemplateStatusDisplayResponse(BaseModel):
    label: str
    color: str


class TemplateWorkflowResponse(BaseModel):
    #: DRAFT / SUBMITTED / PUBLISHED / ARCHIVED → label + colour
    statuses: dict[str, TemplateStatusDisplayResponse]
    #: finding / testcase / runbook → does Submit need a reviewer?
    require_review: dict[str, bool]


class TemplateStatusDisplay(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=50)
    color: Optional[str] = Field(None, max_length=HEX_COLOR, pattern=_HEX)


class TemplateWorkflowUpdate(BaseModel):
    statuses: Optional[dict[str, TemplateStatusDisplay]] = Field(None, max_length=10)
    require_review: Optional[dict[str, bool]] = Field(None, max_length=10)
