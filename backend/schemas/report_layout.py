from pydantic import BaseModel, ConfigDict, Field
from schemas.base import Instant, read_fields
from typing import List, Optional
from schemas._field_limits import (
    CLASSIFICATION_LEVEL,
    CLASSIFICATION_SUFFIX,
    DESCRIPTION,
    LONG_TEXT,
    NAME,
    TITLE,
    UUID_FIELD,
)

# One definition, the model's: its values are what report layouts store.
from models.report_layout import SectionType


# ── Report Section schemas ──

class ReportSectionBase(BaseModel):
    section_type: SectionType = SectionType.TEXT
    title: str = Field(..., max_length=TITLE)
    content: Optional[str] = Field("", max_length=LONG_TEXT)
    sort_order: int = 0
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    page_break_before: Optional[bool] = False


class ReportSectionCreate(ReportSectionBase):
    # Id of an existing section of the same layout, to update it in place (keeps
    # its review threads attached). Omitted or unknown ⇒ a new section.
    id: Optional[str] = Field(None, max_length=UUID_FIELD)


class ReportSectionResponse(read_fields(ReportSectionBase)):
    id: str

    model_config = ConfigDict(from_attributes=True)


# ── Report Layout schemas (engagement-scoped) ──

class ReportLayoutCreate(BaseModel):
    name: str = Field(..., max_length=NAME)
    is_default: bool = False
    sections: List[ReportSectionCreate] = []


class ReportLayoutUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=NAME)
    is_default: Optional[bool] = None
    sections: Optional[List[ReportSectionCreate]] = None
    # The layout's updated_at as the client loaded it. Required when
    # ``sections`` is sent: replacing the section list from a stale copy
    # would overwrite co-editors' text and delete the sections they added
    # (with their review threads), so a mismatch is refused with 409.
    expected_updated_at: Optional[Instant] = None


class ReportLayoutResponse(BaseModel):
    id: str
    name: str
    engagement_id: str
    is_default: bool
    sections: List[ReportSectionResponse] = []
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None
    updated_by: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ── Report Layout Template schemas (global) ──

class ReportLayoutTemplateSectionBase(BaseModel):
    """A template section has no classification / page-break columns (those
    are set per engagement layout). They used to be accepted here and
    silently dropped; an unknown field is now a 422."""
    model_config = ConfigDict(extra="forbid")

    section_type: SectionType = SectionType.TEXT
    title: str = Field(..., max_length=TITLE)
    content: Optional[str] = Field("", max_length=LONG_TEXT)
    sort_order: int = 0


class ReportLayoutTemplateSectionCreate(ReportLayoutTemplateSectionBase):
    pass


class ReportLayoutTemplateSectionResponse(read_fields(ReportLayoutTemplateSectionBase)):
    model_config = ConfigDict(extra="ignore", from_attributes=True)
    id: str


class ReportLayoutTemplateCreate(BaseModel):
    name: str = Field(..., max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    sections: List[ReportLayoutTemplateSectionCreate] = []


class ReportLayoutTemplateUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    sections: Optional[List[ReportLayoutTemplateSectionCreate]] = None


class ReportLayoutTemplateResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    sections: List[ReportLayoutTemplateSectionResponse] = []
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None
    updated_by: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
