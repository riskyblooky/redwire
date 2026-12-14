"""calendar_feed_tokens: per-user secret iCal subscribe-feed tokens

Revision ID: 96d7b99b5e70
Revises: b7aff2687973
Create Date: 2026-12-14

A new table, nothing existing changes. One row per user (user_id unique,
ON DELETE CASCADE) holding only the SHA-256 of the feed token, as API tokens
are stored; regenerate replaces the hash in place, revoke deletes the row.

calendar_events already has location and is_all_day (initial schema), so
all-day and location events need no column changes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '96d7b99b5e70'
down_revision: Union[str, None] = 'b7aff2687973'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('calendar_feed_tokens',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('hide_client_names', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('issued_at', sa.DateTime(), nullable=False),
    sa.Column('last_used_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=True),
    sa.Column('updated_by', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash'),
    sa.UniqueConstraint('user_id')
    )


def downgrade() -> None:
    op.drop_table('calendar_feed_tokens')
