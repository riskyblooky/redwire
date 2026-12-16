"""Template revision history, "where used" and "changed since" responses
(routers/template_history.py)."""

from typing import Any, Literal, Optional

from models.template_status import TemplateStatus
from schemas.base import Instant, ResponseModel
from schemas.user_ref import UserRef


class TemplateRevisionSummary(UserRef("created_by"), ResponseModel):
    """One published version of a template: who wrote it and when."""
    id: str
    revision: int
    # "published", "edited" (a published template's edit) or "baseline"
    # (the version the template had when revision history arrived).
    event: str
    changed_fields: list[str] = []
    created_at: Instant


class TemplateRevisionDetail(TemplateRevisionSummary):
    snapshot: dict[str, Any]


class TemplateFieldChange(ResponseModel):
    field: str
    before: Any = None
    after: Any = None


class TemplateRevisionDiff(ResponseModel):
    """Field-level changes from one revision to another (``from_revision``
    is None when ``to`` is the first revision: every field is new)."""
    template_id: str
    from_revision: Optional[TemplateRevisionDetail] = None
    to_revision: TemplateRevisionDetail
    changes: list[TemplateFieldChange] = []


class TemplateUseRecord(UserRef("created_by"), ResponseModel):
    """A finding or test case made from a template, in an engagement the
    caller can view."""
    kind: Literal["finding", "testcase"]
    id: str
    title: str
    engagement_id: Optional[str] = None
    engagement_name: Optional[str] = None
    client_id: Optional[str] = None
    client_name: Optional[str] = None
    # Findings: severity and status key; test cases: the detection result key.
    severity: Optional[str] = None
    status: Optional[str] = None
    created_at: Instant
    source_template_revision: Optional[int] = None


class TemplateDrift(ResponseModel):
    """Whether the template a finding / test case was made from changed
    since. ``visible`` is False (and the rest empty) when the caller can't
    see the template any more (unpublished to someone else's draft)."""
    template_id: Optional[str] = None
    template_title: Optional[str] = None
    template_status: Optional[TemplateStatus] = None
    visible: bool = False
    created_from_revision: Optional[int] = None
    current_revision: Optional[int] = None
    changed: bool = False
    changed_fields: list[str] = []
    # The template's current internal-only operator notes (markdown), when
    # visible: shown on the record's page as "Template notes", never in
    # reports or client output.
    internal_notes: Optional[str] = None
