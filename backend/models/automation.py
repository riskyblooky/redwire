from sqlalchemy import Column, String, DateTime, Boolean, ForeignKey, Text, Integer, JSON, Index, UniqueConstraint
from database import Base
from utils.encrypted_types import EncryptedJSON
from datetime import datetime
import uuid


class AutomationRule(Base):
    __tablename__ = "automation_rules"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    trigger_type = Column(String(64), nullable=False, index=True)
    conditions = Column(JSON, nullable=False, default=list)   # [{field, operator, value}]
    # [{type, ...config}]. Encrypted at rest: webhook actions carry the
    # receiver's URL, whose path is the credential (Slack / Teams / Discord).
    actions = Column(EncryptedJSON, nullable=False, default=list)
    is_enabled = Column(Boolean, default=True, nullable=False)
    # SET NULL: an org rule outlives its author (personal rules go with owner_user_id).
    created_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # GHSA-jvcx-44v2-gc9m: NULL means a global rule (fires for every
    # engagement, gated at create time by VIEW_ALL_ENGAGEMENTS); a non-NULL
    # value scopes the rule to a single engagement.
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=True, index=True)
    # NULL = org rule (created_by / engagement_id govern access, existing
    # semantics). Non-NULL = personal rule scoped to that user: engine only
    # dispatches when the triggering event's actor matches this owner, and
    # the router bypasses AUTOMATION_* permission gates for the owner.
    owner_user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    last_triggered_at = Column(DateTime, nullable=True)
    trigger_count = Column(Integer, default=0, nullable=False)
    # Parameters of the trigger itself, e.g. {"days": 7} for engagement_ending.
    # NULL for every event trigger.
    trigger_config = Column(JSON, nullable=True)


class AutomationRun(Base):
    """One firing of a rule: what triggered it and how each action went.

    Written by utils.automation_engine.execute_rule_actions in a SAVEPOINT,
    so a failed write never undoes the actions. Holds no secrets: no webhook
    headers or bodies, URLs masked (utils.automation_secrets.mask_url), and
    error text scrubbed of the URL. Each rule keeps its newest
    RUN_HISTORY_PER_RULE rows (pruned on write). Dry runs are not recorded."""
    __tablename__ = "automation_runs"
    __table_args__ = (
        Index("ix_automation_runs_rule_started", "rule_id", "started_at"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    rule_id = Column(String, ForeignKey("automation_rules.id", ondelete="CASCADE"), nullable=False)
    trigger_type = Column(String(64), nullable=False)
    resource_type = Column(String(64), nullable=True)
    resource_id = Column(String, nullable=True)
    resource_name = Column(String(255), nullable=True)
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="SET NULL"), nullable=True)
    started_at = Column(DateTime, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    # SUCCESS / PARTIAL / FAILED / SKIPPED (RUN_STATUSES)
    status = Column(String(16), nullable=False)
    # [{"index", "type", "status", "detail"}]; status per ACTION_STATUSES.
    action_results = Column(JSON, nullable=False, default=list)


class AutomationScheduleFire(Base):
    """A time-based trigger occurrence a rule has already fired for.

    One row per (rule, engagement, trigger, occurrence): ``occurrence`` is
    "engagement" or a phase id, ``anchor`` the date (or status) it fired on.
    A different anchor (the date moved) re-arms it; a row whose occurrence
    no longer qualifies is deleted, so it fires again if it qualifies later."""
    __tablename__ = "automation_schedule_fires"
    __table_args__ = (
        UniqueConstraint("rule_id", "engagement_id", "trigger_type", "occurrence",
                         name="uq_automation_schedule_fire"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    rule_id = Column(String, ForeignKey("automation_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    trigger_type = Column(String(64), nullable=False)
    occurrence = Column(String(64), nullable=False)
    anchor = Column(String(64), nullable=False)
    fired_at = Column(DateTime, default=datetime.utcnow, nullable=False)


RUN_STATUSES = ("SUCCESS", "PARTIAL", "FAILED", "SKIPPED")
ACTION_STATUSES = ("SUCCESS", "FAILED", "SKIPPED")
RUN_HISTORY_PER_RULE = 200

# Time-based triggers, fired by utils.automation_schedule (not by activity).
SCHEDULED_TRIGGERS = ("engagement_ending", "phase_overdue", "cleanup_pending_at_reporting")
DEFAULT_ENDING_DAYS = 7


# All trigger types the engine understands.
# `fields` are surfaced in the UI as filterable dropdowns. `tags` and
# `cvss_score` rely on extra_context being populated by the corresponding
# router (see findings.py / testcases.py).
TRIGGER_TYPES = {
    "created_finding": {
        "label": "Finding Created",
        "icon": "🔍",
        "fields": ["severity", "status", "tags", "cvss_score", "engagement_id", "resource_name"],
    },
    "updated_finding": {
        "label": "Finding Updated",
        "icon": "✏️",
        "fields": ["severity", "status", "tags", "cvss_score", "engagement_id", "resource_name"],
    },
    "finding_status_changed": {
        "label": "Finding Status Changed",
        "icon": "🔄",
        "fields": ["severity", "status", "tags", "cvss_score", "engagement_id", "resource_name"],
    },
    "created_engagement": {
        "label": "Engagement Created",
        "icon": "📋",
        "fields": ["engagement_id", "resource_name"],
    },
    "updated_engagement": {
        "label": "Engagement Updated",
        "icon": "✏️",
        "fields": ["engagement_id", "resource_name"],
    },
    "engagement_status_changed": {
        "label": "Engagement Status Changed",
        "icon": "📋",
        "fields": ["status", "engagement_id", "resource_name"],
    },
    "created_testcase": {
        "label": "Test Case Created",
        "icon": "🧪",
        "fields": ["tags", "detection_result", "engagement_id", "resource_name"],
    },
    "updated_testcase": {
        "label": "Test Case Updated",
        "icon": "✏️",
        "fields": ["tags", "detection_result", "engagement_id", "resource_name"],
    },
    "executed_testcase": {
        "label": "Test Case Executed",
        "icon": "✅",
        "fields": ["tags", "detection_result", "engagement_id", "resource_name"],
    },
    "created_asset": {
        "label": "Asset Created",
        "icon": "🖥️",
        "fields": ["asset_type", "engagement_id", "resource_name"],
    },
    "updated_asset": {
        "label": "Asset Updated",
        "icon": "🖥️",
        "fields": ["asset_type", "engagement_id", "resource_name"],
    },
    "uploaded_evidence": {
        "label": "Evidence Uploaded",
        "icon": "📎",
        "fields": ["engagement_id", "resource_name"],
    },
    "created_comment": {
        "label": "Comment Created",
        "icon": "💬",
        "fields": ["engagement_id", "resource_name"],
    },
    "created_note": {
        "label": "Note Created",
        "icon": "📝",
        "fields": ["engagement_id", "resource_name"],
    },
    "created_vault_item": {
        "label": "Vault Item Created",
        "icon": "🔐",
        "fields": ["engagement_id", "resource_name"],
    },
    "created_cleanup_artifact": {
        "label": "Cleanup Item Created",
        "icon": "🧹",
        "fields": ["engagement_id", "resource_name"],
    },
    "updated_cleanup_artifact": {
        "label": "Cleanup Item Updated",
        "icon": "🧹",
        "fields": ["status", "engagement_id", "resource_name"],
    },
    "cleanup_status_changed": {
        "label": "Cleanup Status Changed",
        "icon": "🔄",
        "fields": ["status", "engagement_id", "resource_name"],
    },
    "assigned_user": {
        "label": "User Assigned to Engagement",
        "icon": "👥",
        "fields": ["engagement_id", "resource_name"],
    },
    "removed_user": {
        "label": "User Removed from Engagement",
        "icon": "🚫",
        "fields": ["engagement_id", "resource_name"],
    },
    "infra_assigned": {
        "label": "Infrastructure Assigned to Engagement",
        "icon": "🛰️",
        "fields": ["engagement_id", "resource_name", "kind", "purpose"],
    },
    "domain_burned": {
        "label": "Domain Marked Burned",
        "icon": "🔥",
        "fields": ["resource_name", "status"],
    },
    "domain_expiring": {
        "label": "Domain Expiring / Expired",
        "icon": "⏳",
        "fields": ["resource_name", "days_left", "status"],
    },
    "server_burned": {
        "label": "Server Marked Burned",
        "icon": "🔥",
        "fields": ["resource_name", "status"],
    },
    "server_expiring": {
        "label": "Server Expiring / Expired",
        "icon": "⏳",
        "fields": ["resource_name", "days_left", "status"],
    },
    "engagement_ending": {
        "label": "Engagement Ending Soon",
        "icon": "⏰",
        "fields": ["engagement_id", "resource_name", "status", "days_left"],
        # Rule-level parameter (trigger_config.days): fire when the end date
        # is this many days away or fewer.
        "params": ["days"],
        "scheduled": True,
    },
    "phase_overdue": {
        "label": "Phase Overdue",
        "icon": "🚧",
        "fields": ["engagement_id", "resource_name", "status", "phase", "days_overdue"],
        "scheduled": True,
    },
    "cleanup_pending_at_reporting": {
        "label": "Cleanup Pending at Reporting",
        "icon": "🧹",
        "fields": ["engagement_id", "resource_name", "status", "pending_cleanup"],
        "scheduled": True,
    },
    "manual": {
        "label": "Manual Only",
        "icon": "▶️",
        "fields": [],
    },
}
