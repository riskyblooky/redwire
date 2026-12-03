"""configurable finding statuses

Creates ``finding_statuses`` (immutable key + editable label / colour / order
+ roles, docs/configurable-statuses.md), seeds the eight built-in statuses,
and turns ``findings.status`` from the ``findingstatus`` Postgres enum into a
string foreign key onto ``finding_statuses.key``. Existing values keep their
keys; REPORTED, RISK_ACCEPTED and WITHDRAWN are new.

Downgrade maps the new and any admin-added statuses back onto the five enum
values (REPORTED → VERIFIED, RISK_ACCEPTED / WITHDRAWN → CLOSED, others →
their role's built-in equivalent, else OPEN) before recreating the enum.

Revision ID: e4b8d2f6a1c9
Revises: d7a2c4e9f1b3
Create Date: 2026-12-03
"""

import json
import uuid

import sqlalchemy as sa
from alembic import op

revision = "e4b8d2f6a1c9"
down_revision = "d7a2c4e9f1b3"
branch_labels = None
depends_on = None

# A frozen copy of utils/status_roles.FINDING_STATUS_DEFAULTS as of this
# revision (migrations must not change when the app's defaults do).
_DEFAULTS = (
    ("OPEN", "Draft", "#64748b", "open", ["initial", "outstanding"]),
    ("IN_REVIEW", "In Review", "#3b82f6", "open", ["outstanding"]),
    ("VERIFIED", "Confirmed", "#8b5cf6", "open", ["needs_peer_review", "no_self_attest", "evidence_locked"]),
    ("REPORTED", "Reported", "#6366f1", "open", ["no_self_attest", "evidence_locked"]),
    ("REMEDIATED", "Fix Pending Retest", "#f59e0b", "progress", ["no_self_attest", "remediation_target"]),
    ("CLOSED", "Closed – Fixed", "#10b981", "remediated", ["no_self_attest", "resolved", "fixed"]),
    ("RISK_ACCEPTED", "Risk Accepted", "#14b8a6", "accepted", ["resolved"]),
    ("WITHDRAWN", "Withdrawn", "#94a3b8", "open", ["excluded"]),
)
_ENUM_VALUES = ("OPEN", "IN_REVIEW", "VERIFIED", "REMEDIATED", "CLOSED")


def upgrade() -> None:
    op.create_table(
        "finding_statuses",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("key", sa.String(50), nullable=False, unique=True),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("color", sa.String(7), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("report_group", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    insert = sa.text(
        "INSERT INTO finding_statuses (id, key, label, color, sort_order, roles, report_group) "
        "VALUES (:id, :key, :label, :color, :sort_order, CAST(:roles AS json), :report_group)"
    )
    for i, (key, label, color, group, roles) in enumerate(_DEFAULTS, 1):
        op.execute(insert.bindparams(id=str(uuid.uuid4()), key=key, label=label, color=color,
                                     sort_order=i, roles=json.dumps(roles), report_group=group))

    op.execute("ALTER TABLE findings ALTER COLUMN status DROP DEFAULT")
    op.execute("ALTER TABLE findings ALTER COLUMN status TYPE VARCHAR(50) USING status::text")
    op.create_foreign_key("fk_findings_status_finding_statuses", "findings", "finding_statuses",
                          ["status"], ["key"], ondelete="RESTRICT")
    op.create_index("ix_findings_status", "findings", ["status"])
    op.execute("DROP TYPE IF EXISTS findingstatus")


def downgrade() -> None:
    op.drop_index("ix_findings_status", table_name="findings")
    op.drop_constraint("fk_findings_status_finding_statuses", "findings", type_="foreignkey")
    # Fold statuses the enum can't hold onto one it can, by role.
    op.execute(sa.text(
        "UPDATE findings f SET status = CASE "
        " WHEN s.key = 'REPORTED' THEN 'VERIFIED' "
        " WHEN s.roles::jsonb ? 'fixed' OR s.roles::jsonb ? 'resolved' OR s.roles::jsonb ? 'excluded' THEN 'CLOSED' "
        " WHEN s.roles::jsonb ? 'needs_peer_review' OR s.roles::jsonb ? 'evidence_locked' THEN 'VERIFIED' "
        " WHEN s.roles::jsonb ? 'remediation_target' THEN 'REMEDIATED' "
        " WHEN s.roles::jsonb ? 'outstanding' AND NOT s.roles::jsonb ? 'initial' THEN 'IN_REVIEW' "
        " ELSE 'OPEN' END "
        "FROM finding_statuses s WHERE s.key = f.status AND f.status NOT IN :keep"
    ).bindparams(sa.bindparam("keep", expanding=True, value=list(_ENUM_VALUES))))
    values = ", ".join(f"'{v}'" for v in _ENUM_VALUES)  # constants, not input
    op.execute(f"CREATE TYPE findingstatus AS ENUM ({values})")
    op.execute("ALTER TABLE findings ALTER COLUMN status TYPE findingstatus USING status::findingstatus")
    op.drop_table("finding_statuses")
