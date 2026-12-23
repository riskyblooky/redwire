from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint
from database import Base
from datetime import datetime
import uuid


class ReportReview(Base):
    """A review of an issued draft report (``EngagementReport`` with
    ``issue_status`` DRAFT): the report's answer to finding peer review
    (``FindingReview``), and built the same way.

    One row per (report, reviewer): a reviewer's latest verdict, upserted.
    status: "APPROVED" | "CHANGES_REQUESTED". The person who issued the draft
    can't review it (the two-person rule). When report review is required
    (AuthSetting REPORT_REVIEW_REQUIRED), a final version can only be issued
    from the engagement's latest issued draft once it has
    REPORT_REVIEW_MIN_APPROVALS approvals and no reviewer asking for changes
    (utils/report_review.py). Discussion happens elsewhere (the report's
    threads), so a review is just the verdict.
    """
    __tablename__ = "report_reviews"
    __table_args__ = (
        UniqueConstraint("report_id", "reviewer_id", name="uq_report_review_reviewer"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id = Column(String, ForeignKey("engagement_reports.id", ondelete="CASCADE"), nullable=False, index=True)
    # SET NULL: the review record outlives a deleted reviewer.
    reviewer_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    status = Column(String(24), nullable=False)  # APPROVED | CHANGES_REQUESTED
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
