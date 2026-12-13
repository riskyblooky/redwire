"""saved_views: personal named filter sets for the global lists

Revision ID: aa9acd59714d
Revises: 5f7a37652fb3
Create Date: 2026-12-13

A new table, nothing existing changes. Each row belongs to one user
(user_id ON DELETE CASCADE); the unique constraint keeps a user's view
names distinct per list.

Also ix_assets_identifier_key, a functional index on
lower(btrim(identifier)) for GET /assets/{id}/seen-before, which matches
assets across engagements on that key (uq_assets_engagement_identifier_ci
leads with engagement_id, so it can't serve that lookup). Created only when
missing, so a partly-applied upgrade can be rerun.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'aa9acd59714d'
down_revision: Union[str, None] = '5f7a37652fb3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ASSET_KEY_INDEX = 'ix_assets_identifier_key'


def _has_index(table: str, name: str) -> bool:
    return name in {ix['name'] for ix in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    op.create_table('saved_views',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('resource', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('query', sa.String(length=2000), server_default='', nullable=False),
    sa.Column('pinned', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('sort_order', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=True),
    sa.Column('updated_by', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'resource', 'name', name='uq_saved_views_user_resource_name')
    )
    op.create_index(op.f('ix_saved_views_user_id'), 'saved_views', ['user_id'], unique=False)

    if not _has_index('assets', ASSET_KEY_INDEX):
        op.create_index(ASSET_KEY_INDEX, 'assets', [sa.text('lower(btrim(identifier))')], unique=False)


def downgrade() -> None:
    if _has_index('assets', ASSET_KEY_INDEX):
        op.drop_index(ASSET_KEY_INDEX, table_name='assets')
    op.drop_index(op.f('ix_saved_views_user_id'), table_name='saved_views')
    op.drop_table('saved_views')
