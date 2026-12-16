from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant, read_fields
from typing import Optional
from models.template_status import TemplateStatus
from schemas._field_limits import DESCRIPTION, LONG_TEXT, NARROW_LABEL, TITLE


class TestCaseTemplateBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=TITLE)
    category: str = Field(..., max_length=NARROW_LABEL)
    description: str = Field(..., max_length=LONG_TEXT)
    steps: Optional[str] = Field(None, max_length=LONG_TEXT)
    expected_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    # Internal-only operator notes (markdown); see FindingTemplateBase.
    internal_notes: Optional[str] = Field(None, max_length=DESCRIPTION)
    attack_technique_ids: list[str] = []


class TestCaseTemplateCreate(TestCaseTemplateBase):
    pass


class TestCaseTemplateUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=NARROW_LABEL)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    steps: Optional[str] = Field(None, max_length=LONG_TEXT)
    expected_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    internal_notes: Optional[str] = Field(None, max_length=DESCRIPTION)
    attack_technique_ids: Optional[list[str]] = None


class TestCaseTemplateResponse(read_fields(TestCaseTemplateBase)):
    id: str
    usage_count: int = 0
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None  # SET NULL when the creator is deleted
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
