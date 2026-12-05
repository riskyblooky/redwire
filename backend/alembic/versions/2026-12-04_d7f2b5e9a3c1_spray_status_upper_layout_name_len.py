"""SprayCampaign.status UPPERCASE; AttackGraphLayout.name String(255)

Revision ID: d7f2b5e9a3c1
Revises: c3a8e1f6d2b9
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "d7f2b5e9a3c1"
down_revision = "c3a8e1f6d2b9"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("UPDATE spray_campaigns SET status = upper(status) WHERE status IS NOT NULL AND status <> upper(status)")
    op.execute("UPDATE attack_graph_layouts SET name = left(name, 255) WHERE length(name) > 255")
    op.alter_column("attack_graph_layouts", "name", type_=sa.String(255), existing_type=sa.String(),
                    existing_nullable=False)


def downgrade():
    op.alter_column("attack_graph_layouts", "name", type_=sa.String(), existing_type=sa.String(255),
                    existing_nullable=False)
    op.execute("UPDATE spray_campaigns SET status = lower(status) WHERE status IN ('IMPORTED', 'MANUAL')")
