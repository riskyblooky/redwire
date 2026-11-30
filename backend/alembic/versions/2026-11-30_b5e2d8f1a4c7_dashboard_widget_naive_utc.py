"""dashboard_widgets timestamps: timestamptz -> naive UTC

Every other DateTime column is naive UTC (utils/timeutil); these two were
the only tz-aware ones. Values are converted, not reinterpreted.

Revision ID: b5e2d8f1a4c7
Revises: 7c41e0b2d9f3
Create Date: 2026-11-30
"""
from alembic import op

revision = "b5e2d8f1a4c7"
down_revision = "7c41e0b2d9f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE dashboard_widgets ALTER COLUMN created_at "
               "TYPE TIMESTAMP WITHOUT TIME ZONE USING created_at AT TIME ZONE 'UTC'")
    op.execute("ALTER TABLE dashboard_widgets ALTER COLUMN updated_at "
               "TYPE TIMESTAMP WITHOUT TIME ZONE USING updated_at AT TIME ZONE 'UTC'")


def downgrade() -> None:
    op.execute("ALTER TABLE dashboard_widgets ALTER COLUMN created_at "
               "TYPE TIMESTAMP WITH TIME ZONE USING created_at AT TIME ZONE 'UTC'")
    op.execute("ALTER TABLE dashboard_widgets ALTER COLUMN updated_at "
               "TYPE TIMESTAMP WITH TIME ZONE USING updated_at AT TIME ZONE 'UTC'")
