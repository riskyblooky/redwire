"""Template-library import / export (docs/template-import-export.md).

The portable document (``kind: redwire-template-export``, ``version: 1``)
carries content fields only: no ids, statuses, owners or timestamps. An
uploaded document is untrusted input, so the request shapes forbid unknown
keys, cap every string and list, and bound the runbook trees (nodes per
runbook, total nodes, nesting depth). Response shapes are ResponseModels
without input limits (a stored value longer than today's cap still exports).
"""

from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from models.finding import Severity
from models.template_status import TemplateStatus
from schemas._field_limits import (
    CVSS_VECTOR, DESCRIPTION, ID_LIST, IDENTIFIER, IdStr, LONG_TEXT, MAX_LIST_LIMIT, MAX_RUNBOOK_ITEMS,
    NARROW_LABEL, SCORE_MODEL, SHORT_LABEL, TAG_NAME, TITLE,
)
from schemas.base import Instant, ResponseModel

EXPORT_KIND = "redwire-template-export"
FORMAT_VERSION = 1

#: Templates per array in one document (finding_templates / testcase_templates).
MAX_TRANSFER_TEMPLATES = ID_LIST
#: Runbooks in one document.
MAX_TRANSFER_RUNBOOKS = MAX_LIST_LIMIT
#: Runbook item nodes across every runbook in one document.
MAX_TRANSFER_RUNBOOK_NODES = 10 * MAX_RUNBOOK_ITEMS
#: Deepest runbook item nesting accepted (the editor builds a few levels).
MAX_RUNBOOK_DEPTH = 16
#: Notes an export lists about what it changed to stay importable.
MAX_EXPORT_WARNINGS = 200

TransferType = Literal["finding", "testcase", "runbook"]
Decision = Literal["keep_existing", "replace"]


def normalize_name(name: str) -> str:
    """Names match case-insensitively, ignoring surrounding whitespace
    (the SQL side is ``lower(trim(col))``)."""
    return (name or "").strip().lower()


#: Scoring-calculator inputs: flat metric → scalar (CVSS "AV" → "N", ...).
MAX_SCORE_INPUTS = 100
ScoreInputKey = Annotated[str, Field(max_length=IDENTIFIER)]
ScoreInputValue = Union[Annotated[str, Field(max_length=SHORT_LABEL)], bool, int, float, None]


class _Strict(BaseModel):
    # No passthrough: a key the format doesn't define is refused.
    model_config = ConfigDict(extra="forbid")


class FindingTemplateTransfer(_Strict):
    title: str = Field(..., min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=SHORT_LABEL)
    description: str = Field(..., min_length=1, max_length=LONG_TEXT)
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    # How to confirm the fix (optional: older documents lack the key).
    fix_verification: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=DESCRIPTION)
    # Internal-only operator notes (optional: older documents lack the key).
    internal_notes: Optional[str] = Field(None, max_length=DESCRIPTION)
    attack_technique_ids: list[IdStr] = Field([], max_length=ID_LIST)
    # Picker defaults. Score inputs are re-evaluated on import (as on a save);
    # tags travel by name and map to the finding tags that exist here.
    default_severity: Optional[Severity] = None
    default_cvss_score: Optional[float] = Field(None, ge=0.0, le=10.0)
    default_cvss_vector: Optional[str] = Field(None, max_length=CVSS_VECTOR)
    default_score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    default_score_inputs: Optional[dict[ScoreInputKey, ScoreInputValue]] = Field(None, max_length=MAX_SCORE_INPUTS)
    default_tags: list[Annotated[str, Field(min_length=1, max_length=TAG_NAME)]] = Field([], max_length=ID_LIST)


class TestCaseTemplateTransfer(_Strict):
    title: str = Field(..., min_length=1, max_length=TITLE)
    # Required on the model: a test case without one is refused, not guessed.
    category: str = Field(..., min_length=1, max_length=NARROW_LABEL)
    description: str = Field("", max_length=LONG_TEXT)
    steps: Optional[str] = Field(None, max_length=LONG_TEXT)
    expected_result: Optional[str] = Field(None, max_length=LONG_TEXT)
    internal_notes: Optional[str] = Field(None, max_length=DESCRIPTION)
    attack_technique_ids: list[IdStr] = Field([], max_length=ID_LIST)


class RunbookItemTransfer(_Strict):
    """One node of a runbook's item tree, naming its test case template by
    title (ids aren't portable). Children are ordered by ``sort_order``,
    then by their position."""
    template_title: str = Field(..., min_length=1, max_length=TITLE)
    sort_order: int = Field(0, ge=0, le=1_000_000)
    children: list["RunbookItemTransfer"] = Field([], max_length=MAX_RUNBOOK_ITEMS)


def _tree_stats(nodes, depth: int = 1) -> tuple[int, int]:
    """(node count, max depth) of an item tree."""
    count, deepest = 0, depth - 1 if not nodes else depth
    for n in nodes:
        c, d = _tree_stats(n.children, depth + 1)
        count += 1 + c
        deepest = max(deepest, d)
    return count, deepest


class RunbookTransfer(_Strict):
    name: str = Field(..., min_length=1, max_length=TITLE)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    runbook_type: Optional[str] = Field(None, max_length=NARROW_LABEL)
    items: list[RunbookItemTransfer] = Field([], max_length=MAX_RUNBOOK_ITEMS)

    @model_validator(mode="after")
    def _bounded_tree(self):
        count, depth = _tree_stats(self.items)
        if count > MAX_RUNBOOK_ITEMS:
            raise ValueError(f"runbook '{self.name}' has {count} items (max {MAX_RUNBOOK_ITEMS})")
        if depth > MAX_RUNBOOK_DEPTH:
            raise ValueError(f"runbook '{self.name}' nests {depth} levels deep (max {MAX_RUNBOOK_DEPTH})")
        return self


def _unique(names, label: str) -> None:
    seen = set()
    for n in names:
        k = normalize_name(n)
        if k in seen:
            raise ValueError(f"{label} '{n}' appears more than once")
        seen.add(k)


class TemplateTransferDocument(_Strict):
    """The export file. ``type`` decides which arrays may be filled: finding
    → finding_templates; testcase → testcase_templates; runbook → runbooks
    plus the test case templates they reference."""
    kind: Literal["redwire-template-export"]
    version: Literal[1]
    type: TransferType
    exported_at: Optional[str] = Field(None, max_length=64)
    finding_templates: list[FindingTemplateTransfer] = Field([], max_length=MAX_TRANSFER_TEMPLATES)
    testcase_templates: list[TestCaseTemplateTransfer] = Field([], max_length=MAX_TRANSFER_TEMPLATES)
    runbooks: list[RunbookTransfer] = Field([], max_length=MAX_TRANSFER_RUNBOOKS)
    #: What the export changed to keep the file importable (read by people,
    #: ignored by the import).
    export_warnings: list[Annotated[str, Field(max_length=DESCRIPTION)]] = Field([], max_length=MAX_EXPORT_WARNINGS)

    @model_validator(mode="after")
    def _consistent(self):
        if self.type != "finding" and self.finding_templates:
            raise ValueError("finding_templates is only allowed in a finding export")
        if self.type == "finding" and self.testcase_templates:
            raise ValueError("testcase_templates is not allowed in a finding export")
        if self.type != "runbook" and self.runbooks:
            raise ValueError("runbooks is only allowed in a runbook export")
        _unique((t.title for t in self.finding_templates), "Finding template")
        _unique((t.title for t in self.testcase_templates), "Test case template")
        _unique((r.name for r in self.runbooks), "Runbook")
        nodes = sum(_tree_stats(r.items)[0] for r in self.runbooks)
        if nodes > MAX_TRANSFER_RUNBOOK_NODES:
            raise ValueError(f"the runbooks hold {nodes} items in all (max {MAX_TRANSFER_RUNBOOK_NODES})")
        return self


class TemplateImportApply(_Strict):
    """The import itself: the document, a keep/replace decision per
    conflicting name (unlisted conflicts keep the existing row), and whether
    the rows it creates are published straight away."""
    document: TemplateTransferDocument
    decisions: dict[Annotated[str, Field(max_length=TITLE)], Decision] = Field(
        {}, max_length=MAX_TRANSFER_TEMPLATES + MAX_TRANSFER_RUNBOOKS)
    publish: bool = False


class TemplateExportRequest(_Strict):
    """What to export: the selected ids, or else the library's current
    filtered list (the same filters as its list endpoint)."""
    type: TransferType
    ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    q: Optional[str] = Field(None, max_length=200)
    category: Optional[list[Annotated[str, Field(max_length=SHORT_LABEL)]]] = Field(None, max_length=MAX_LIST_LIMIT)
    runbook_type: Optional[str] = Field(None, max_length=NARROW_LABEL)
    status: Optional[TemplateStatus] = None
    mine: bool = False
    #: "Never used" / "Not updated in 12 months", as the list endpoints' ``unused`` / ``stale``.
    unused: bool = False
    stale: bool = False


# ── Responses ─────────────────────────────────────────────────────────────

class _OmitEmptyNotes(ResponseModel):
    """Leaves ``internal_notes`` and ``fix_verification`` out of the document
    when empty: a version-1 reader that predates the key (it refuses unknown
    keys) still imports a library without them."""

    @model_serializer(mode="wrap")
    def _omit_empty_notes(self, handler):
        out = handler(self)
        if isinstance(out, dict):
            for key in ("internal_notes", "fix_verification"):
                if not out.get(key):
                    out.pop(key, None)
        return out


class FindingTemplateExportResponse(_OmitEmptyNotes):
    title: str
    category: Optional[str] = None
    description: str
    impact: Optional[str] = None
    mitigations: Optional[str] = None
    fix_verification: Optional[str] = None
    references: Optional[str] = None
    internal_notes: Optional[str] = None
    attack_technique_ids: list[str] = []
    default_severity: Optional[Severity] = None
    default_cvss_score: Optional[float] = None
    default_cvss_vector: Optional[str] = None
    default_score_model: Optional[str] = None
    default_score_inputs: Optional[dict] = None
    default_tags: list[str] = []


class TestCaseTemplateExportResponse(_OmitEmptyNotes):
    title: str
    category: str
    description: str
    steps: Optional[str] = None
    expected_result: Optional[str] = None
    internal_notes: Optional[str] = None
    attack_technique_ids: list[str] = []


class RunbookItemExportResponse(ResponseModel):
    template_title: str
    sort_order: int
    children: list["RunbookItemExportResponse"] = []


class RunbookExportResponse(ResponseModel):
    name: str
    description: Optional[str] = None
    runbook_type: Optional[str] = None
    items: list[RunbookItemExportResponse] = []


class TemplateExportResponse(ResponseModel):
    kind: str
    version: int
    type: TransferType
    exported_at: Instant
    finding_templates: list[FindingTemplateExportResponse] = []
    testcase_templates: list[TestCaseTemplateExportResponse] = []
    runbooks: list[RunbookExportResponse] = []
    #: What was changed so the file imports (duplicate names numbered, an
    #: empty test case category as General, over-deep runbook steps moved
    #: up). Left out when empty, so an older reader still takes the file.
    export_warnings: list[str] = []

    @model_serializer(mode="wrap")
    def _omit_empty_warnings(self, handler):
        out = handler(self)
        if isinstance(out, dict) and not out.get("export_warnings"):
            out.pop("export_warnings", None)
        return out


class FieldDiffResponse(ResponseModel):
    old: Optional[str] = None
    new: Optional[str] = None


class ImportPreviewItemResponse(ResponseModel):
    name: str
    #: new (created) · identical (skipped) · conflict (keep or replace) ·
    #: exists (a runbook's test case already there: reused)
    action: Literal["new", "identical", "conflict", "exists"]
    existing_id: Optional[str] = None
    existing_status: Optional[TemplateStatus] = None
    #: May the caller replace the existing row (its edit rules)?
    can_replace: bool = False
    diff: dict[str, FieldDiffResponse] = {}
    #: Runbook mode: the runbooks that use this test case.
    used_by: list[str] = []
    #: Runbook mode: item titles that match neither the document nor the library.
    missing_templates: list[str] = []


class TemplateImportPreviewResponse(ResponseModel):
    type: TransferType
    items: list[ImportPreviewItemResponse] = []
    testcases: list[ImportPreviewItemResponse] = []
    runbooks: list[ImportPreviewItemResponse] = []
    #: Whether the caller may tick "Publish on import" for this document.
    can_publish: bool
    warnings: list[str] = []


class TemplateImportResultResponse(ResponseModel):
    type: TransferType
    created: int
    updated: int
    skipped: int
    testcases_created: int = 0
    testcases_reused: int = 0
    items_skipped: int = 0
    status: TemplateStatus
    warnings: list[str] = []
