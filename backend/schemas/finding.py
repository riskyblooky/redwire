from pydantic import BaseModel, Field, computed_field, ConfigDict
from typing import Annotated, Optional, List
from models.finding import Severity
from models.template_status import TemplateStatus
from schemas.evidence import EvidenceResponse
from schemas.asset import AssetBase
from scoring.display import outcome_label
from schemas._field_limits import (
    CLASSIFICATION_LEVEL,
    CLASSIFICATION_SUFFIX,
    CVSS_VECTOR,
    DESCRIPTION,
    ID_LIST,
    IdStr,
    LONG_TEXT,
    REVIEW_STATUS,
    SCORE_MODEL,
    SHORT_LABEL,
    STATUS_KEY,
    TITLE,
    UUID_FIELD,
)
from schemas.base import Instant, ResponseModel, Timestamp, read_fields
from schemas.user_ref import UserRef



class TagSummary(BaseModel):
    id: str
    name: str
    color: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class FindingLinkedTestCaseResponse(BaseModel):
    id: str
    title: str

    model_config = ConfigDict(from_attributes=True)

class LinkedVaultItemResponse(BaseModel):
    id: str
    name: str
    item_type: str

    model_config = ConfigDict(from_attributes=True)

class LinkedCleanupArtifactResponse(BaseModel):
    id: str
    title: str
    artifact_type: str
    status: str

    model_config = ConfigDict(from_attributes=True)

class FindingLinkedAssetResponse(read_fields(AssetBase)):
    id: str
    remediated: bool = False
    remediated_at: Optional[Timestamp] = None
    remediated_by: Optional[str] = None
    port_ids: Optional[List[str]] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    remediated_by_username: Optional[str] = None
    remediated_by_full_name: Optional[str] = None
    remediated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class FindingBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=SHORT_LABEL)
    description: str = Field(..., min_length=1, max_length=LONG_TEXT)
    severity: Severity
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    technical_details: Optional[str] = Field(None, max_length=LONG_TEXT)
    steps_to_reproduce: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    fix_verification: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=DESCRIPTION)
    cvss_score: Optional[float] = Field(None, ge=0.0, le=10.0)
    cvss_vector: Optional[str] = Field(None, max_length=CVSS_VECTOR)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    custom_fields: Optional[dict] = None
    # Pluggable scoring. When score_model + score_inputs are supplied, the server
    # authoritatively (re)computes severity / cvss_score / cvss_vector from the
    # model; otherwise the raw severity/cvss values above are accepted as-is.
    score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    score_inputs: Optional[dict] = None

class FindingCreate(FindingBase):
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    asset_ids: list[IdStr] = Field([], max_length=ID_LIST)
    asset_port_ids: Optional[dict[IdStr, Annotated[list[IdStr], Field(max_length=ID_LIST)]]] = Field(None, max_length=ID_LIST)  # {asset_id: [port_id, ...]}
    tag_ids: list[IdStr] = Field([], max_length=ID_LIST)
    testcase_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    attack_technique_ids: list[IdStr] = Field([], max_length=ID_LIST)
    # The finding template the form was filled from (picker), recorded as
    # source_template_id for recurring-finding analytics.
    template_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    # "Create finding from this" on an intel item: links that item to the new
    # finding in the same commit (needs intel_edit, as linking does).
    intel_item_id: Optional[str] = Field(None, max_length=UUID_FIELD)

class FindingUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=SHORT_LABEL)
    description: Optional[str] = Field(None, min_length=1, max_length=LONG_TEXT)
    severity: Optional[Severity] = None
    # A finding_statuses key (checked against the configured statuses).
    status: Optional[str] = Field(None, max_length=STATUS_KEY)
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    technical_details: Optional[str] = Field(None, max_length=LONG_TEXT)
    steps_to_reproduce: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    fix_verification: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=DESCRIPTION)
    cvss_score: Optional[float] = Field(None, ge=0.0, le=10.0)
    cvss_vector: Optional[str] = Field(None, max_length=CVSS_VECTOR)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    asset_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    asset_port_ids: Optional[dict[IdStr, Annotated[list[IdStr], Field(max_length=ID_LIST)]]] = Field(None, max_length=ID_LIST)  # {asset_id: [port_id, ...]}
    tag_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    attack_technique_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    custom_fields: Optional[dict] = None
    score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    score_inputs: Optional[dict] = None
    # A finding template applied on the edit page: re-links the finding to it
    # (source_template_id + its current revision), as template_id does on
    # create. Omitted = the link stays as it is.
    template_id: Optional[str] = Field(None, max_length=UUID_FIELD)

# The long-form report sections: the list leaves them out (the detail GET
# has them), which is most of a finding's bytes.
FINDING_LIST_OMITS = ("impact", "technical_details", "steps_to_reproduce", "mitigations", "fix_verification",
                      "references")


class FindingListItemResponse(read_fields(FindingBase, exclude=FINDING_LIST_OMITS, name="FindingListRead"),
                              UserRef("created_by")):
    """A row of GET /findings: everything but FINDING_LIST_OMITS."""
    # created_by is nullable (the mixin's fields all are): the column is ON
    # DELETE SET NULL, so a finding whose creator was deleted must still
    # serialize (was a 500 before).
    id: str
    engagement_id: str
    status: str
    created_at: Instant
    updated_at: Instant
    status_changed_at: Optional[Instant] = None
    closed_at: Optional[Instant] = None
    source_template_id: Optional[str] = None
    source_template_revision: Optional[int] = None
    # Permanent report number (3 = F03), fixed when a report holding the
    # finding was issued (when, and that report's name then); null before.
    report_number: Optional[int] = None
    report_number_frozen_at: Optional[Instant] = None
    report_number_frozen_in: Optional[str] = None
    updated_by: Optional[str] = None
    evidence: list[EvidenceResponse] = []
    assets: list[FindingLinkedAssetResponse] = []
    tags: list[TagSummary] = []
    testcases: list[FindingLinkedTestCaseResponse] = []
    vault_items: list[LinkedVaultItemResponse] = []
    cleanup_artifacts: list[LinkedCleanupArtifactResponse] = []
    attack_technique_ids: list[str] = []
    unresolved_thread_count: int = 0
    # Filled in by the global list (GET /findings) for its Engagement and
    # Client columns; None elsewhere.
    engagement_name: Optional[str] = None
    client_id: Optional[str] = None
    client_name: Optional[str] = None

    @computed_field
    @property
    def score_outcome(self) -> Optional[str]:
        """Outcome label for categorical scoring models (e.g. "Extremely High");
        None for numeric models, whose cvss_score is the real score."""
        return outcome_label(self.score_model, self.score_inputs)

    # Who, by name (filled in by utils.user_refs for any route returning this).
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class FindingResponse(FindingListItemResponse):
    impact: Optional[str] = None
    technical_details: Optional[str] = None
    steps_to_reproduce: Optional[str] = None
    mitigations: Optional[str] = None
    fix_verification: Optional[str] = None
    references: Optional[str] = None


# Findings Template Schemas
class FindingTemplateBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=SHORT_LABEL)
    description: str = Field(..., min_length=1, max_length=LONG_TEXT)
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    fix_verification: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=DESCRIPTION)
    # Internal-only operator notes (markdown). Shown to operators in the
    # picker and on findings made from the template (read live); never
    # copied onto the finding or into reports / client output.
    internal_notes: Optional[str] = Field(None, max_length=DESCRIPTION)
    attack_technique_ids: list[IdStr] = Field([], max_length=ID_LIST)
    # Defaults the picker pre-fills on a new finding (all optional; unset =
    # the form's own MEDIUM / 5.0 / no tags). With default_score_model +
    # default_score_inputs the server computes the severity, score and
    # vector from the scoring model, as on a finding.
    default_severity: Optional[Severity] = None
    default_cvss_score: Optional[float] = Field(None, ge=0.0, le=10.0)
    default_cvss_vector: Optional[str] = Field(None, max_length=CVSS_VECTOR)
    default_score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    default_score_inputs: Optional[dict] = None
    default_tag_ids: list[IdStr] = Field([], max_length=ID_LIST)

class FindingTemplateCreate(FindingTemplateBase):
    pass

class FindingTemplateUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=TITLE)
    category: Optional[str] = Field(None, max_length=SHORT_LABEL)
    description: Optional[str] = Field(None, min_length=1, max_length=LONG_TEXT)
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    fix_verification: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=DESCRIPTION)
    internal_notes: Optional[str] = Field(None, max_length=DESCRIPTION)
    attack_technique_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)
    default_severity: Optional[Severity] = None
    default_cvss_score: Optional[float] = Field(None, ge=0.0, le=10.0)
    default_cvss_vector: Optional[str] = Field(None, max_length=CVSS_VECTOR)
    default_score_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    default_score_inputs: Optional[dict] = None
    default_tag_ids: Optional[list[IdStr]] = Field(None, max_length=ID_LIST)

class FindingTemplateResponse(read_fields(FindingTemplateBase)):
    id: str
    usage_count: int = 0
    created_at: Instant
    updated_at: Instant
    # Nullable for the same reason as FindingResponse.created_by above.
    created_by: Optional[str] = None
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



# ── Remediation responses ─────────────────────────────────────────────


class AssetRemediation(UserRef("remediated_by"), ResponseModel):
    finding_id: str
    asset_id: str
    remediated: bool
    remediated_at: Optional[Timestamp] = None


class RemediationAsset(UserRef("remediated_by"), ResponseModel):
    id: str
    name: str
    identifier: str
    asset_type: str
    remediated: bool
    remediated_at: Optional[Timestamp] = None


class RemediationTag(ResponseModel):
    id: str
    name: str
    color: Optional[str] = None


class RemediationFinding(ResponseModel):
    id: str
    title: str
    severity: str
    status: str
    cvss_score: Optional[float] = None
    score_outcome: Optional[str] = None
    category: Optional[str] = None
    created_at: Timestamp
    total_assets: int
    remediated_assets: int
    remediation_pct: float
    assets: list[RemediationAsset]
    tags: list[RemediationTag]
    unresolved_thread_count: int


class RemediationLinkedAsset(ResponseModel):
    id: str
    name: str
    identifier: Optional[str] = None
    asset_type: Optional[str] = None


class RemediationCleanup(ResponseModel):
    id: str
    title: str
    artifact_type: Optional[str] = None
    status: str
    location: Optional[str] = None
    description: Optional[str] = None
    cleanup_notes: Optional[str] = None
    cleaned_at: Optional[Timestamp] = None
    linked_assets: list[RemediationLinkedAsset]


class EngagementName(ResponseModel):
    id: str
    name: str


class RemediationTotals(ResponseModel):
    total_findings: int
    by_status: dict[str, int]
    by_severity: dict[str, int]
    total_assets: int
    remediated_assets: int
    overall_remediation_pct: float


class RemediationSummary(ResponseModel):
    engagement: EngagementName
    summary: RemediationTotals
    findings: list[RemediationFinding]
    cleanup_artifacts: list[RemediationCleanup]


class FindingReviewCreate(BaseModel):
    status: str = Field(..., max_length=REVIEW_STATUS, description="APPROVED | CHANGES_REQUESTED")


class FindingReviewResponse(UserRef("reviewer")):
    """``reviewer`` is None once the reviewer's account is deleted."""
    id: str
    finding_id: str
    status: str
    created_at: Instant
    updated_at: Instant

    model_config = ConfigDict(from_attributes=True)


class FindingReviews(ResponseModel):
    """A finding's reviews plus the peer-review policy status. The author's
    own review (shouldn't exist) never counts toward ``approvals``."""
    reviews: list[FindingReviewResponse]
    my_review: Optional[FindingReviewResponse] = None
    approvals: int
    changes_requested: int
    required: bool
    min_approvals: int
    satisfied: bool
    author_id: Optional[str] = None
    is_author: bool
