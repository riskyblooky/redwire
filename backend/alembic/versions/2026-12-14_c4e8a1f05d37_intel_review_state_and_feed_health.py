"""intel as a working queue: item review state, feed health

Revision ID: c4e8a1f05d37
Revises: 96d7b99b5e70
Create Date: 2026-12-14

intel_items gets a team-wide review state (new enum type intelreviewstatus:
NEW / REVIEWED / DISMISSED, created before its column) with who / when.
intel_feeds gets last_error / last_error_at (last_fetched_at stays "last
successful fetch").

Backfill: feed items stay NEW (the server default), so the queue starts
with what nobody has triaged yet. Manually created items, and feed items
already linked to a finding / test case / note, become REVIEWED: a person
wrote or acted on them, so putting them in the NEW queue would only be
noise. A manual item's reviewer is its creator at its creation time; a
linked feed item gets no reviewer (unknown) and its updated_at.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e8a1f05d37'
down_revision: Union[str, None] = '96d7b99b5e70'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    review_status = sa.Enum('NEW', 'REVIEWED', 'DISMISSED', name='intelreviewstatus')
    review_status.create(op.get_bind(), checkfirst=True)

    op.add_column('intel_items', sa.Column('review_status', review_status, server_default='NEW', nullable=False))
    op.add_column('intel_items', sa.Column('reviewed_by', sa.String(), nullable=True))
    op.add_column('intel_items', sa.Column('reviewed_at', sa.DateTime(), nullable=True))
    op.create_foreign_key('fk_intel_items_reviewed_by_users', 'intel_items', 'users',
                          ['reviewed_by'], ['id'], ondelete='SET NULL')
    op.create_index(op.f('ix_intel_items_review_status'), 'intel_items', ['review_status'], unique=False)

    op.add_column('intel_feeds', sa.Column('last_error', sa.Text(), nullable=True))
    op.add_column('intel_feeds', sa.Column('last_error_at', sa.DateTime(), nullable=True))

    op.execute(sa.text(
        "UPDATE intel_items SET review_status = 'REVIEWED', reviewed_by = created_by, reviewed_at = created_at "
        "WHERE feed_id IS NULL"
    ))
    op.execute(sa.text(
        "UPDATE intel_items i SET review_status = 'REVIEWED', reviewed_at = i.updated_at "
        "WHERE i.feed_id IS NOT NULL AND ("
        " EXISTS (SELECT 1 FROM intel_item_findings l WHERE l.intel_item_id = i.id)"
        " OR EXISTS (SELECT 1 FROM intel_item_testcases l WHERE l.intel_item_id = i.id)"
        " OR EXISTS (SELECT 1 FROM intel_item_notes l WHERE l.intel_item_id = i.id))"
    ))


def downgrade() -> None:
    op.drop_column('intel_feeds', 'last_error_at')
    op.drop_column('intel_feeds', 'last_error')

    op.drop_index(op.f('ix_intel_items_review_status'), table_name='intel_items')
    op.drop_constraint('fk_intel_items_reviewed_by_users', 'intel_items', type_='foreignkey')
    op.drop_column('intel_items', 'reviewed_at')
    op.drop_column('intel_items', 'reviewed_by')
    op.drop_column('intel_items', 'review_status')
    sa.Enum(name='intelreviewstatus').drop(op.get_bind(), checkfirst=True)
