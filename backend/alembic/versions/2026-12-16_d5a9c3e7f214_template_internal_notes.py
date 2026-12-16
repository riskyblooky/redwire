"""template internal notes: operator-only notes on finding / test case templates

Revision ID: d5a9c3e7f214
Revises: b7d2e4f6a813
Create Date: 2026-12-16

finding_templates and testcase_templates get a nullable Text
``internal_notes``: markdown reminders for operators (gotchas, what evidence
to capture, how to verify). Shown in the template picker and on records made
from the template (read live); never in reports or client output. Existing
rows stay NULL.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5a9c3e7f214'
down_revision: Union[str, None] = 'b7d2e4f6a813'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('finding_templates', sa.Column('internal_notes', sa.Text(), nullable=True))
    op.add_column('testcase_templates', sa.Column('internal_notes', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('testcase_templates', 'internal_notes')
    op.drop_column('finding_templates', 'internal_notes')
