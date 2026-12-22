"""Schemas for the report content library (``/report-content``), the report
variables catalogue (``/report-variables``) and the mention picker
(``/reports/mention-targets``). docs/report-engine-weasyprint.md 9.4, 9.5, 7.3."""
from typing import Annotated, List, Optional

from pydantic import BaseModel, Field, StringConstraints

from schemas._field_limits import LONG_TEXT, NAME, SHORT_DESCRIPTION, TAG_NAME
from schemas.base import Instant, ResponseModel

Tag = Annotated[str, StringConstraints(min_length=1, max_length=TAG_NAME, strip_whitespace=True)]


class ReportContentItemCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=SHORT_DESCRIPTION)
    # Markdown; may hold report variables ({{ engagement.name }}).
    content: str = Field("", max_length=LONG_TEXT)
    tags: Optional[List[Tag]] = Field(None, max_length=20)


class ReportContentItemUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=SHORT_DESCRIPTION)
    content: Optional[str] = Field(None, max_length=LONG_TEXT)
    tags: Optional[List[Tag]] = Field(None, max_length=20)


class ReportContentItemResponse(ResponseModel):
    id: str
    name: str
    description: Optional[str] = None
    content: str = ""
    tags: Optional[List[str]] = None
    # Seeded by RedWire: editable by managers, not deletable. ``slug`` is how
    # the seeder finds it; read-only.
    is_system: bool = False
    slug: Optional[str] = None
    # Text blocks that print it: in engagement layouts, in layout templates.
    used_in_layouts: int = 0
    used_in_templates: int = 0
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    # Who, by name (filled in by utils.user_refs).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None



class ReportVariableResponse(ResponseModel):
    name: str
    group: str
    description: str
    example: str


class MentionFindingResponse(ResponseModel):
    id: str
    title: str
    severity: str
    # The reference this report prints (a frozen number once issued); None
    # when the report leaves the finding out (a mention prints
    # "[finding not in this report]").
    ref: Optional[str] = None


class MentionFigureResponse(ResponseModel):
    id: str                 # evidence id
    finding_id: str
    finding_ref: str
    caption: str
    filename: str


class MentionTargetsResponse(ResponseModel):
    findings: List[MentionFindingResponse]
    figures: List[MentionFigureResponse]
