from pydantic import BaseModel, ConfigDict, Field, model_validator
from schemas.base import Instant, read_fields
from typing import Annotated, Any, Dict, List, Literal, Optional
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


# Block type: a registry kind (utils/reports/blocks.KINDS).
BLOCK_TYPE = 40
# A stored options object, serialised: generous for a block's options, far
# below anything that could hurt (field_labels, key_facts, definitions).
BLOCK_OPTIONS_MAX_CHARS = 16 * 1024


def _check_block(data: "ReportSectionBase") -> "ReportSectionBase":
    """Options are validated against the block's model when the block type
    is sent (unknown keys are an error, not ignored); a text block may link
    a content library item, no other block can; section_type follows the
    block type (it is still written for the four old kinds)."""
    if data.block_type is None:
        if "options" in data.model_fields_set and data.options is not None:
            # Options without a type are only meaningful for an existing
            # section (the router checks them against its stored type).
            pass
        return data
    import json
    from utils.reports import blocks
    from utils.reports.blocks.legacy import section_type_for
    try:
        blocks.validate_options(data.block_type, data.options)
    except blocks.BlockOptionsError as exc:
        raise ValueError(str(exc))
    if data.options is not None and len(json.dumps(data.options)) > BLOCK_OPTIONS_MAX_CHARS:
        raise ValueError(f"Block options are too large (over {BLOCK_OPTIONS_MAX_CHARS} characters).")
    if data.content_ref_id and data.block_type != "text":
        raise ValueError("Only a text block can link a content library item (content_ref_id).")
    st = section_type_for(data.block_type)
    data.section_type = SectionType(st) if st else None
    return data


# ── Report Section schemas ──

class ReportSectionBase(BaseModel):
    """A layout section is a block (docs/report-engine-weasyprint.md 9.1):
    ``block_type`` names its kind and ``options`` its options (GET
    /report-blocks lists both). ``section_type`` is the old kind, still
    returned and derived from the block type; a client that sends only
    ``section_type`` (no ``block_type``) is understood as before."""
    block_type: Optional[str] = Field(None, max_length=BLOCK_TYPE)
    section_type: Optional[SectionType] = None
    title: str = Field(..., max_length=TITLE)
    content: Optional[str] = Field("", max_length=LONG_TEXT)
    sort_order: int = 0
    options: Optional[Dict[str, Any]] = None
    # A text block printing a content library item's current text.
    content_ref_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    page_break_before: Optional[bool] = False

    _block = model_validator(mode="after")(_check_block)


class ReportSectionCreate(ReportSectionBase):
    # Id of an existing section of the same layout, to update it in place (keeps
    # its review threads attached). Omitted or unknown ⇒ a new section.
    id: Optional[str] = Field(None, max_length=UUID_FIELD)


class ReportSectionResponse(read_fields(ReportSectionBase)):
    id: str
    block_type: str = "text"

    model_config = ConfigDict(from_attributes=True)


class LayoutSettings(BaseModel):
    """Layout-wide choices (9.1). ``kind`` letter: the new PDF engine
    prints a letterhead on the first page instead of a cover, and no
    contents (the letters among the starting layouts, M9). The other
    formats print a letter's blocks as they print any layout's.
    ``default_theme_id``: the theme the Reporting tab picks for a layout
    made from this template. ``cover_title`` / ``cover_subtitle``: the
    cover's title and subtitle for this layout, over the theme's (report
    variables allowed); empty: the theme's."""
    model_config = ConfigDict(extra="forbid")

    kind: Literal["report", "letter"] = "report"
    number_headings: bool = False
    default_theme_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    cover_title: Optional[str] = Field(None, max_length=TITLE)
    cover_subtitle: Optional[str] = Field(None, max_length=TITLE)


# ── Report Layout schemas (engagement-scoped) ──

class ReportLayoutCreate(BaseModel):
    name: str = Field(..., max_length=NAME)
    is_default: bool = False
    settings: Optional[LayoutSettings] = None
    sections: List[ReportSectionCreate] = Field([], max_length=200)


class ReportLayoutUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=NAME)
    is_default: Optional[bool] = None
    settings: Optional[LayoutSettings] = None
    sections: Optional[List[ReportSectionCreate]] = Field(None, max_length=200)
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
    settings: Optional[Dict[str, Any]] = None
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
    """A template section: a block, as on a layout, including its marking
    and page break (templates used to drop those). An unknown field is a
    422."""
    model_config = ConfigDict(extra="forbid")

    block_type: Optional[str] = Field(None, max_length=BLOCK_TYPE)
    section_type: Optional[SectionType] = None
    title: str = Field(..., max_length=TITLE)
    content: Optional[str] = Field("", max_length=LONG_TEXT)
    sort_order: int = 0
    options: Optional[Dict[str, Any]] = None
    content_ref_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    page_break_before: Optional[bool] = False

    _block = model_validator(mode="after")(_check_block)


class ReportLayoutTemplateSectionCreate(ReportLayoutTemplateSectionBase):
    pass


class ReportLayoutTemplateSectionResponse(read_fields(ReportLayoutTemplateSectionBase)):
    model_config = ConfigDict(extra="ignore", from_attributes=True)
    id: str
    block_type: str = "text"


EngagementTypeName = Annotated[str, Field(min_length=1, max_length=100)]


class ReportLayoutTemplateCreate(BaseModel):
    name: str = Field(..., max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    settings: Optional[LayoutSettings] = None
    # Engagement types this template is the starting layout for.
    engagement_types: Optional[List[EngagementTypeName]] = Field(None, max_length=50)
    sections: List[ReportLayoutTemplateSectionCreate] = Field([], max_length=200)


class ReportLayoutTemplateUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    settings: Optional[LayoutSettings] = None
    engagement_types: Optional[List[EngagementTypeName]] = Field(None, max_length=50)
    sections: Optional[List[ReportLayoutTemplateSectionCreate]] = Field(None, max_length=200)


class ReportLayoutTemplateResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    # Seeded starting layouts: found by slug, not deletable (read-only here).
    slug: Optional[str] = None
    is_system: bool = False
    engagement_types: Optional[List[str]] = None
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
