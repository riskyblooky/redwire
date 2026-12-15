from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant
from typing import Optional, List
from models.template_status import TemplateStatus
from schemas._field_limits import (
    IdStr,
    LONG_TEXT,
    MAX_RUNBOOK_ITEMS,
    NARROW_LABEL,
    SLUG,
    TITLE,
    UUID_FIELD,
)


class RunbookItemCreate(BaseModel):
    template_id: str = Field(..., max_length=UUID_FIELD)
    temp_key: str = Field(..., max_length=SLUG, description="Temporary client-side key for referencing parent items during creation")
    parent_temp_key: Optional[str] = Field(None, max_length=SLUG, description="temp_key of parent item, null for root items")
    sort_order: int = 0


class RunbookCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=TITLE)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    runbook_type: Optional[str] = Field(None, max_length=NARROW_LABEL)
    # GHSA-7x2f-ff7r-h388 #13 (CWE-770): items[] was unbounded, so a
    # single POST could enqueue N `db.add(RunbookItem(...))` calls for
    # any N the client sent. Cap at MAX_RUNBOOK_ITEMS.
    items: List[RunbookItemCreate] = Field(default_factory=list, max_length=MAX_RUNBOOK_ITEMS)


class RunbookUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=TITLE)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    runbook_type: Optional[str] = Field(None, max_length=NARROW_LABEL)
    items: Optional[List[RunbookItemCreate]] = Field(None, max_length=MAX_RUNBOOK_ITEMS)


class RunbookItemTemplateResponse(BaseModel):
    id: str
    title: str
    category: str
    description: str
    steps: Optional[str] = None
    expected_result: Optional[str] = None
    # ARCHIVED: the runbook still uses a retired template (warned in the UI).
    status: Optional[TemplateStatus] = None

    model_config = ConfigDict(from_attributes=True)


class RunbookItemResponse(BaseModel):
    id: str
    runbook_id: str
    template_id: str
    parent_id: Optional[str] = None
    sort_order: int
    template: Optional[RunbookItemTemplateResponse] = None
    frozen_at: Optional[Instant] = None

    model_config = ConfigDict(from_attributes=True)


class RunbookResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    runbook_type: Optional[str] = None
    usage_count: int = 0
    items: List[RunbookItemResponse] = []
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None  # NULL once the user is deleted
    updated_by: Optional[str] = None
    status: TemplateStatus
    submitted_at: Optional[Instant] = None
    published_at: Optional[Instant] = None
    published_by: Optional[str] = None
    review_note: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None
    published_by_username: Optional[str] = None
    published_by_full_name: Optional[str] = None
    published_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)



class RunbookApply(BaseModel):
    # Nest the created test cases under this test case (same engagement).
    parent_testcase_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    # Apply only these runbook items (None = all). An item left out is
    # skipped and its chosen descendants move up to the nearest chosen
    # ancestor (or to parent_testcase_id / the top level).
    item_ids: Optional[List[IdStr]] = Field(None, max_length=MAX_RUNBOOK_ITEMS)
