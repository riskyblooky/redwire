from sqlalchemy import Column, String, DateTime, Text, Enum as SQLEnum, ForeignKey, Float, Integer, JSON, UniqueConstraint, Index, text
from sqlalchemy.orm import relationship, backref
from database import Base, AuditMixin
from datetime import datetime
import uuid
import enum

class Severity(str, enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"

class FindingStatus(str, enum.Enum):
    """Keys of the built-in finding statuses. Statuses are admin-configurable
    (models/finding_status.py, table finding_statuses); a finding stores the
    status *key*, and behaviour binds to roles (utils/status_roles.py), never
    to these names. Kept for seeds, tests and defaults."""
    OPEN = "OPEN"
    IN_REVIEW = "IN_REVIEW"
    VERIFIED = "VERIFIED"
    REPORTED = "REPORTED"
    REMEDIATED = "REMEDIATED"
    CLOSED = "CLOSED"
    RISK_ACCEPTED = "RISK_ACCEPTED"
    WITHDRAWN = "WITHDRAWN"




class Tag(Base):
    __tablename__ = "tags"
    # Tags are scoped to one entity type (finding / testcase / engagement), so a
    # name is unique per type rather than globally.
    __table_args__ = (
        UniqueConstraint("name", "entity_type", name="uq_tags_name_entity_type"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(50), nullable=False, index=True)
    entity_type = Column(String(20), nullable=False, server_default="finding", index=True)
    color = Column(String(20), nullable=True) # Hex color or tailwind class
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

class Finding(Base, AuditMixin):
    __tablename__ = "findings"
    __table_args__ = (
        # A permanent report number is unique within its engagement.
        Index("uq_findings_engagement_report_number", "engagement_id", "report_number", unique=True,
              postgresql_where=text("report_number IS NOT NULL")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(500), nullable=False, index=True)
    category = Column(String(255), nullable=True, index=True)
    description = Column(Text, nullable=False)
    severity = Column(SQLEnum(Severity), nullable=False, index=True)
    # A finding_statuses key. The default is the built-in initial status;
    # create paths set the configured initial status explicitly.
    status = Column(String(50), ForeignKey("finding_statuses.key", ondelete="RESTRICT", name="fk_findings_status_finding_statuses"),
                    default=FindingStatus.OPEN.value, nullable=False, index=True)
    
    # CVSS Scoring. cvss_score / cvss_vector hold the active model's numeric
    # score and (opaque) vector string — not necessarily CVSS; see score_model.
    cvss_score = Column(Float)
    cvss_vector = Column(String(100))
    # Pluggable scoring: which ScoringModel produced the current rating (null ⇒
    # legacy/free-form, treated as "cvss31" for display), and the raw metric
    # selections so the calculator can round-trip. See scoring/ + the design at
    # docs/pluggable-finding-scoring.md.
    score_model = Column(String(64), nullable=True)
    score_inputs = Column(JSON, nullable=True)
    
    # Technical Details
    impact = Column(Text)
    technical_details = Column(Text)
    steps_to_reproduce = Column(Text)
    mitigations = Column(Text)
    # How to confirm the fix worked (markdown): what the client runs or
    # checks after remediating. Reports print it as "How to confirm the fix".
    fix_verification = Column(Text, nullable=True)
    references = Column(Text)

    # Portion marking — null level means inherit (report default → engagement
    # default → clamp to ceiling). suffix is free-text caveat, e.g. "//SAR/123".
    classification_level = Column(String(20), nullable=True)
    classification_suffix = Column(String(120), nullable=True)

    # Admin-defined custom field values, keyed by CustomFieldDefinition.field_key.
    custom_fields = Column(JSON, nullable=True, default=dict)

    # Lifecycle timestamps, stamped by utils.record_lifecycle on every path
    # that moves the status (never set by hand). status_changed_at: the last
    # status transition (creation counts). closed_at: when the finding last
    # entered a *resolved* status; cleared when it moves back out. MTTR is
    # closed_at - created_at over the *fixed* status.
    status_changed_at = Column(DateTime, nullable=True)
    closed_at = Column(DateTime, nullable=True, index=True)
    # The finding template it was created from, if any (groups recurring
    # findings across engagements). Deleting the template clears the link.
    source_template_id = Column(String, ForeignKey("finding_templates.id", ondelete="SET NULL",
                                                   name="fk_findings_source_template_id"),
                                nullable=True, index=True)
    # The template's revision number when the finding was made from it
    # (template_revisions.revision; null: made from a draft, or before
    # revisions existed). Drives "template changed since this was created".
    source_template_revision = Column(Integer, nullable=True)
    # The scanner import that created this finding (null otherwise; see
    # Asset.import_id). A re-import that links a known finding to new hosts
    # doesn't change it.
    import_id = Column(String, ForeignKey("scan_imports.id", ondelete="SET NULL", name="fk_findings_import_id"),
                       nullable=True, index=True)
    # Permanent report number (F03 = 3), fixed when a report holding this
    # finding was first issued (utils/report_issue.py); null until then.
    # Never reused: a deleted finding's number stays a gap
    # (Engagement.last_report_number is the high-water mark). Set only by
    # issuing and by engagement import; no request schema takes it.
    report_number = Column(Integer, nullable=True)
    report_number_frozen_at = Column(DateTime, nullable=True)
    # The issued report's name when the number was fixed (label, else file
    # name): a snapshot, so it survives the report being renamed or deleted.
    report_number_frozen_in = Column(String(255), nullable=True)

    # Relationships
    engagement = relationship("Engagement", back_populates="findings")
    created_by_user = relationship("User", back_populates="findings", foreign_keys="Finding.created_by")
    updated_by_user = relationship("User", foreign_keys="Finding.updated_by")
    evidence = relationship("Evidence", back_populates="finding", cascade="all, delete-orphan", lazy="raise")
    assets = relationship("Asset", secondary="finding_assets", back_populates="findings", lazy="raise")
    tags = relationship("Tag", secondary="finding_tags", backref=backref("findings", lazy="raise"), lazy="raise")
    testcases = relationship("TestCase", secondary="finding_testcases", backref=backref("findings", lazy="raise"), lazy="raise")
    attack_techniques = relationship("FindingAttackTechnique", cascade="all, delete-orphan", lazy="raise")
