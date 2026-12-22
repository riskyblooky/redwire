from sqlalchemy import Column, String, DateTime, ForeignKey, Text, Boolean, Integer, Enum as SQLEnum
from sqlalchemy import event, Index
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime
import uuid
import enum

class ResourceType(str, enum.Enum):
    ENGAGEMENT = "engagement"
    FINDING = "finding"
    ASSET = "asset"
    TESTCASE = "testcase"
    EVIDENCE = "evidence"
    COMMENT = "comment"
    VAULT_ITEM = "vault_item"
    THREAD = "thread"
    TEMPLATE = "template"
    NOTE = "note"
    CLEANUP_ARTIFACT = "cleanup_artifact"
    FINDING_REMEDIATION = "finding_remediation"
    REPORT_SECTION = "report_section"

    @classmethod
    def _missing_(cls, value):
        # Deprecated client spelling (see LEGACY_RESOURCE_TYPES): lets
        # ResourceType("vault") parse, so request bodies and query params
        # from old clients still validate. Responses only emit vault_item.
        alias = LEGACY_RESOURCE_TYPES.get(value) if isinstance(value, str) else None
        return cls(alias) if alias else None


# Deprecated resource_type spellings still accepted from clients and old
# archives, mapped to the current name. Vault items were "vault" in activity
# logs and threads until 2026-12 (migration 7c1e4a9b2d58); everything stored
# is "vault_item" now.
LEGACY_RESOURCE_TYPES: dict[str, str] = {"vault": "vault_item"}


def canonical_resource_type(value):
    """The current spelling of a client- or archive-supplied resource_type."""
    return LEGACY_RESOURCE_TYPES.get(value, value) if isinstance(value, str) else value


def canonical_resource_type_csv(value):
    """canonical_resource_type over each comma-separated token of a filter
    value ("vault" or "finding, vault"), matched case-insensitively."""
    if not isinstance(value, str):
        return value
    return ",".join(
        LEGACY_RESOURCE_TYPES.get(tok.strip().lower(), tok) for tok in value.split(",")
    )


# Every resource_type an activity-log entry may carry. ActivityLog.resource_type
# is a plain string column, so this is the catalogue, not the ResourceType
# Postgres enum (threads/comments use that; don't add these values to it).
# tests/test_activity_log_call_sites.py keeps call sites inside this set.
ACTIVITY_RESOURCE_TYPES: frozenset[str] = frozenset({rt.value for rt in ResourceType} | {
    "user", "auth_setting", "import", "spray", "stats_page",
    "report", "report_layout", "attacker_node", "template_workflow",
    "finding_status", "detection_result", "tag",
    "infra_item", "infra_domain", "infra_assignment",
    "ai_setting", "intel_item", "intel_feed", "report_docx_template",
    "engagement_report", "report_layout_template", "report_content_item",
})

class Thread(Base):
    __tablename__ = "threads"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    resource_type = Column(String(50), nullable=False)  # Changed from Enum to String
    resource_id = Column(String, nullable=True, index=True) # ID of specific finding/asset/testcase
    title = Column(String(255), nullable=False)
    created_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_resolved = Column(Boolean, default=False)

    # Anchored peer-review comments: when set, this thread points at a span of
    # text inside a specific field of the resource (e.g. a finding's
    # `description`). Highlights are rendered from these via ProseMirror
    # decorations in "annotation mode" — see docs/anchored-comments-peer-review.md.
    # A thread is "anchored" iff anchor_field is not NULL; legacy threads keep
    # NULL and behave exactly as before.
    anchor_field = Column(String(64), nullable=True)       # which field, e.g. "description"
    anchor_quote = Column(Text, nullable=True)             # the highlighted text at creation
    anchor_prefix = Column(String(128), nullable=True)     # context immediately before the quote
    anchor_suffix = Column(String(128), nullable=True)     # context immediately after
    anchor_occurrence = Column(Integer, nullable=True)     # 0-based index among identical quotes (tiebreaker)
    anchor_status = Column(String(16), nullable=True)      # "active" | "orphaned"

    # Relationships
    engagement = relationship("Engagement", back_populates="threads", foreign_keys="Thread.engagement_id")
    author = relationship("User", foreign_keys="Thread.created_by")
    comments = relationship("Comment", back_populates="thread", cascade="all, delete-orphan", lazy="raise")

class Comment(Base):
    __tablename__ = "comments"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    thread_id = Column(String, ForeignKey("threads.id", ondelete="CASCADE"), nullable=False, index=True)
    content = Column(Text, nullable=False)
    created_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Resolvable features (for peer review)
    is_resolvable = Column(Boolean, default=False)
    is_resolved = Column(Boolean, default=False)
    resolved_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    
    # Relationships
    thread = relationship("Thread", back_populates="comments")
    author = relationship("User", foreign_keys="Comment.created_by")
    resolver = relationship("User", foreign_keys="Comment.resolved_by")

class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # GHSA-9h56-fv6g-5x98: nullable + ON DELETE SET NULL so audit rows survive
    # the parent engagement's deletion (with engagement_id then NULL). The
    # resource_id / resource_name / user_id / details fields keep the
    # forensic trail intact even after the parent row is gone.
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="SET NULL"), nullable=True)
    # Copy of engagement_id taken at insert (see the before_insert hook below).
    # No FK, so it survives the SET NULL above: lets the admin "deleted
    # engagement logs" view group orphaned rows by the engagement they came from.
    origin_engagement_id = Column(String, nullable=True, index=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(100), nullable=False) # e.g., "created", "updated", "deleted", "resolved"
    resource_type = Column(String(50), nullable=False)  # Changed from Enum to String
    resource_id = Column(String, nullable=False)
    resource_name = Column(String(255), nullable=True) # Friendly name of the resource
    details = Column(Text, nullable=True) # JSON or descriptive string of changes
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Feeds filter on engagement and sort newest-first; this also serves
    # plain engagement_id lookups, so there's no separate index for it.
    __table_args__ = (Index("ix_activity_logs_engagement_created", "engagement_id", "created_at"),)

    # Relationships
    engagement = relationship("Engagement", back_populates="activity_logs", foreign_keys="ActivityLog.engagement_id")
    user = relationship("User", foreign_keys="ActivityLog.user_id")


@event.listens_for(ActivityLog, "before_insert")
def _stamp_origin_engagement(_mapper, _conn, target: ActivityLog) -> None:
    if target.origin_engagement_id is None and target.engagement_id:
        target.origin_engagement_id = target.engagement_id
