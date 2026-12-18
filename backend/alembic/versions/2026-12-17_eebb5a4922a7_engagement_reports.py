"""engagement reports: the record behind a saved / uploaded report file

Revision ID: eebb5a4922a7
Revises: d5a9c3e7f214
Create Date: 2026-12-17

New table ``engagement_reports``: one row per report file (an ``evidence``
row, ON DELETE CASCADE), with the format, layout / theme / Word template
used (ids ON DELETE SET NULL, names as a snapshot), the generator settings,
a label, the source (new enum ``reportsource``: GENERATED | UPLOADED) and
``is_pinned`` — at most one pinned per engagement (partial unique index).
New table, so nothing to backfill; reports saved before this stay plain
Evidence files (they can be marked as reports from the Evidence tab).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'eebb5a4922a7'
down_revision: Union[str, None] = 'd5a9c3e7f214'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # The enum type first, then the column refers to it without re-creating it.
    report_source = postgresql.ENUM('GENERATED', 'UPLOADED', name='reportsource')
    report_source.create(op.get_bind(), checkfirst=True)

    op.create_table('engagement_reports',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('engagement_id', sa.String(), nullable=False),
    sa.Column('evidence_id', sa.String(), nullable=False),
    sa.Column('source', postgresql.ENUM('GENERATED', 'UPLOADED', name='reportsource', create_type=False), nullable=False),
    sa.Column('format', sa.String(length=20), nullable=False),
    sa.Column('layout_id', sa.String(), nullable=True),
    sa.Column('layout_name', sa.String(length=500), nullable=True),
    sa.Column('theme_id', sa.String(), nullable=True),
    sa.Column('theme_name', sa.String(length=255), nullable=True),
    sa.Column('docx_template_id', sa.String(), nullable=True),
    sa.Column('docx_template_name', sa.String(length=255), nullable=True),
    sa.Column('settings', sa.JSON(), nullable=True),
    sa.Column('label', sa.String(length=100), nullable=True),
    sa.Column('produced_in', sa.String(length=255), nullable=True),
    sa.Column('is_pinned', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=True),
    sa.Column('updated_by', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['docx_template_id'], ['report_docx_templates.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['engagement_id'], ['engagements.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['evidence_id'], ['evidence.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['layout_id'], ['report_layouts.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['theme_id'], ['report_themes.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('evidence_id')
    )
    op.create_index(op.f('ix_engagement_reports_engagement_id'), 'engagement_reports', ['engagement_id'], unique=False)
    # One pinned report per engagement.
    op.create_index('uq_engagement_reports_one_pinned', 'engagement_reports', ['engagement_id'], unique=True,
                    postgresql_where=sa.text('is_pinned'))


def downgrade() -> None:
    op.drop_index('uq_engagement_reports_one_pinned', table_name='engagement_reports',
                  postgresql_where=sa.text('is_pinned'))
    op.drop_index(op.f('ix_engagement_reports_engagement_id'), table_name='engagement_reports')
    op.drop_table('engagement_reports')
    postgresql.ENUM(name='reportsource').drop(op.get_bind(), checkfirst=True)
