"""user ui preferences: sidebar pins and the setup-checklist dismissal

Revision ID: b7d2e4f6a813
Revises: a3c71e9b5d24
Create Date: 2026-12-15

users gets a nullable JSON ``ui_preferences`` (GET/PUT /users/me/preferences):
pinned sidebar items and whether the first-run setup checklist was
dismissed. Existing rows stay NULL, read as the defaults.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d2e4f6a813'
down_revision: Union[str, None] = 'a3c71e9b5d24'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('ui_preferences', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'ui_preferences')
