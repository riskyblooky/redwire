from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Enum as SQLEnum, JSON, Integer, Float
from sqlalchemy.orm import relationship
from database import Base, AuditMixin
from models.template_status import TemplateStatus
from models.finding import Severity
import uuid


class FindingTemplate(Base, AuditMixin):
    __tablename__ = "finding_templates"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(500), nullable=False, index=True)
    category = Column(String(255), nullable=True, index=True)
    description = Column(Text, nullable=False)
    impact = Column(Text)
    mitigations = Column(Text)
    # Pre-fills Finding.fix_verification (how to confirm the fix).
    fix_verification = Column(Text, nullable=True)
    references = Column(Text)
    # Internal-only operator notes (markdown): gotchas, what evidence to
    # capture, how to verify. Never copied onto a finding and never in report
    # output, exports for clients, template variables or AI draft context;
    # records made from the template read them live (TemplateDrift).
    internal_notes = Column(Text, nullable=True)
    # MITRE ATT&CK technique IDs (e.g. ["T1059", "T1190.001"]). JSON array
    # rather than a join table — templates aren't engagement-scoped and we
    # don't query "which template uses technique X", so simpler wins.
    attack_technique_ids = Column(JSON, nullable=False, default=list, server_default='[]')

    # Defaults the template picker pre-fills on a new finding. All optional:
    # unset (NULL) keeps the form's own defaults (MEDIUM / 5.0, no tags).
    # With a scoring model + inputs the server computes severity / score /
    # vector, as it does on a finding (routers.findings._apply_scoring).
    default_severity = Column(SQLEnum(Severity, name="severity", create_type=False), nullable=True)
    default_cvss_score = Column(Float, nullable=True)
    default_cvss_vector = Column(String(100), nullable=True)
    default_score_model = Column(String(64), nullable=True)
    default_score_inputs = Column(JSON, nullable=True)
    # Finding tag ids (JSON, like attack_technique_ids). A tag merge rewrites
    # them and a tag delete drops them (utils.template_revisions).
    default_tag_ids = Column(JSON, nullable=False, default=list, server_default='[]')

    # How many times this template has been applied (via the picker). Drives
    # "popular" sorting and template-usage analytics.
    usage_count = Column(Integer, nullable=False, default=0, server_default='0')

    status = Column(
        SQLEnum(TemplateStatus, name="templatestatus"),
        nullable=False,
        default=TemplateStatus.DRAFT,
        # Matches the ORM default (it was "PUBLISHED", left over from the
        # backfill that published existing rows when the workflow arrived).
        server_default="DRAFT",
        index=True,
    )
    submitted_at = Column(DateTime, nullable=True)
    published_at = Column(DateTime, nullable=True)
    published_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    review_note = Column(Text, nullable=True)

    # Relationships
    created_by_user = relationship("User", foreign_keys="FindingTemplate.created_by")
    updated_by_user = relationship("User", foreign_keys="FindingTemplate.updated_by")
    published_by_user = relationship("User", foreign_keys="FindingTemplate.published_by")
