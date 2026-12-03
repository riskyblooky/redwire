"""test case detection result

Creates ``detection_results`` (immutable key + editable label / colour /
order + outcome, docs/configurable-statuses.md §3), seeds the four built-in
results, and adds ``testcases.detection_result``: a foreign key onto
``detection_results.key`` with server default NOT_ASSESSED, so existing test
cases (and every create path) start "not assessed".

Revision ID: f5c9e3a7b2d1
Revises: e4b8d2f6a1c9
Create Date: 2026-12-03
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "f5c9e3a7b2d1"
down_revision = "e4b8d2f6a1c9"
branch_labels = None
depends_on = None

# Frozen copy of utils/status_roles.DETECTION_RESULT_DEFAULTS at this revision.
_DEFAULTS = (
    ("DETECTED", "Detected", "#10b981", "detected"),
    ("PARTIAL", "Partially Detected", "#f59e0b", "partial"),
    ("NOT_DETECTED", "Not Detected", "#ef4444", "missed"),
    ("NOT_ASSESSED", "Not Assessed", "#64748b", "not_assessed"),
)


def upgrade() -> None:
    op.create_table(
        "detection_results",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("key", sa.String(50), nullable=False, unique=True),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("color", sa.String(7), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    insert = sa.text(
        "INSERT INTO detection_results (id, key, label, color, sort_order, outcome) "
        "VALUES (:id, :key, :label, :color, :sort_order, :outcome)"
    )
    for i, (key, label, color, outcome) in enumerate(_DEFAULTS, 1):
        op.execute(insert.bindparams(id=str(uuid.uuid4()), key=key, label=label, color=color,
                                     sort_order=i, outcome=outcome))

    op.add_column("testcases", sa.Column("detection_result", sa.String(50), nullable=False,
                                         server_default="NOT_ASSESSED"))
    op.create_foreign_key("fk_testcases_detection_result", "testcases", "detection_results",
                          ["detection_result"], ["key"], ondelete="RESTRICT")
    op.create_index("ix_testcases_detection_result", "testcases", ["detection_result"])


def downgrade() -> None:
    op.drop_index("ix_testcases_detection_result", table_name="testcases")
    op.drop_constraint("fk_testcases_detection_result", "testcases", type_="foreignkey")
    op.drop_column("testcases", "detection_result")
    op.drop_table("detection_results")
