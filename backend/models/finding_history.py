"""Finding history across a client's engagements (docs/finding-history.md).

``FindingLink``: a finding of this engagement is the same issue as (or one
related to) a finding of an earlier engagement of the same client.
``FindingVerification``: an earlier engagement's finding, checked in a later
engagement and found fixed, or not tested there.

Both carry a snapshot of the older finding (its report number, title,
severity, marking, its engagement's name and start) taken when the row was
written: reports print from it, so regenerating a report gives the same
text whatever happens to the older engagement since, and a row survives the
older finding being deleted (``previous_finding_id`` is then null: a
snapshot-only row, as an engagement import makes when the older finding is
not on the server).
"""
import enum
import uuid

from sqlalchemy import Boolean, Column, DateTime, Enum as SQLEnum, ForeignKey, Index, String, Text, UniqueConstraint

from database import AuditMixin, Base


class FindingLinkRelation(str, enum.Enum):
    STILL_OPEN = "STILL_OPEN"          # never fixed; found again as it was
    REFOUND = "REFOUND"                # was fixed (or reported fixed), came back
    PARTIALLY_FIXED = "PARTIALLY_FIXED"  # fixed in part; some instances remain
    RELATED = "RELATED"                # same weakness class / root cause


class VerificationOutcome(str, enum.Enum):
    FIXED = "FIXED"
    NOT_TESTED = "NOT_TESTED"


class _Snapshot:
    """The older finding as it was when the row was written."""
    prev_engagement_id = Column(String, nullable=True, index=True)
    prev_engagement_name = Column(String(255), nullable=True)
    prev_engagement_date = Column(DateTime, nullable=True)
    prev_report_number = Column(String(20), nullable=True)   # "F04"; null when it never had one
    prev_title = Column(String(500), nullable=True)
    prev_severity = Column(String(20), nullable=True)
    prev_classification_level = Column(String(20), nullable=True)
    prev_classification_suffix = Column(String(120), nullable=True)


class FindingLink(Base, AuditMixin, _Snapshot):
    __tablename__ = "finding_links"
    __table_args__ = (
        UniqueConstraint("finding_id", "previous_finding_id", name="uq_finding_links_pair"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # The newer finding (this engagement).
    finding_id = Column(String, ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True)
    # The older finding; SET NULL keeps the row (and what reports print) as
    # a snapshot when the older finding is deleted.
    previous_finding_id = Column(String, ForeignKey("findings.id", ondelete="SET NULL"), nullable=True, index=True)
    relation = Column(SQLEnum(FindingLinkRelation, name="findinglinkrelation"), nullable=False)
    note = Column(Text, nullable=True)


class FindingVerification(Base, AuditMixin, _Snapshot):
    __tablename__ = "finding_verifications"
    __table_args__ = (
        UniqueConstraint("engagement_id", "previous_finding_id", name="uq_finding_verifications_pair"),
        Index("ix_finding_verifications_engagement", "engagement_id"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # The engagement it was checked in.
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False)
    previous_finding_id = Column(String, ForeignKey("findings.id", ondelete="SET NULL"), nullable=True, index=True)
    outcome = Column(SQLEnum(VerificationOutcome, name="findingverificationoutcome"), nullable=False)
    note = Column(Text, nullable=True)
    # Whether the older finding was also moved to its fixed status.
    marked_fixed = Column(Boolean, nullable=False, default=False, server_default="false")
