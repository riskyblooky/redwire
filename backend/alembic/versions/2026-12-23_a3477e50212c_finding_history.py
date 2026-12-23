"""finding history across a client's engagements

Revision ID: a3477e50212c
Revises: 7bf60d6c18b7
Create Date: 2026-12-23

``finding_links``: a finding is the same issue as (or related to) a finding
of an earlier engagement of the same client. ``finding_verifications``: an
earlier engagement's finding checked in a later one (fixed / not tested).
Both carry a snapshot of the older finding for reports; the older finding's
id is SET NULL when it is deleted, so what a report prints survives
(docs/finding-history.md).

Two new enum types, created explicitly before the tables.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'a3477e50212c'
down_revision = '7bf60d6c18b7'
branch_labels = None
depends_on = None

RELATION = postgresql.ENUM('STILL_OPEN', 'REFOUND', 'PARTIALLY_FIXED', 'RELATED',
                           name='findinglinkrelation', create_type=False)
OUTCOME = postgresql.ENUM('FIXED', 'NOT_TESTED', name='findingverificationoutcome', create_type=False)


def _snapshot_columns():
    return [
        sa.Column('prev_engagement_id', sa.String(), nullable=True),
        sa.Column('prev_engagement_name', sa.String(length=255), nullable=True),
        sa.Column('prev_engagement_date', sa.DateTime(), nullable=True),
        sa.Column('prev_report_number', sa.String(length=20), nullable=True),
        sa.Column('prev_title', sa.String(length=500), nullable=True),
        sa.Column('prev_severity', sa.String(length=20), nullable=True),
        sa.Column('prev_classification_level', sa.String(length=20), nullable=True),
        sa.Column('prev_classification_suffix', sa.String(length=120), nullable=True),
    ]


def _audit_columns():
    return [
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(), nullable=True),
        sa.Column('updated_by', sa.String(), nullable=True),
    ]


def upgrade() -> None:
    bind = op.get_bind()
    postgresql.ENUM('STILL_OPEN', 'REFOUND', 'PARTIALLY_FIXED', 'RELATED',
                    name='findinglinkrelation').create(bind, checkfirst=True)
    postgresql.ENUM('FIXED', 'NOT_TESTED', name='findingverificationoutcome').create(bind, checkfirst=True)

    op.create_table(
        'finding_links',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('finding_id', sa.String(), nullable=False),
        sa.Column('previous_finding_id', sa.String(), nullable=True),
        sa.Column('relation', RELATION, nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        *_snapshot_columns(),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['finding_id'], ['findings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['previous_finding_id'], ['findings.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('finding_id', 'previous_finding_id', name='uq_finding_links_pair'),
    )
    op.create_index(op.f('ix_finding_links_finding_id'), 'finding_links', ['finding_id'], unique=False)
    op.create_index(op.f('ix_finding_links_previous_finding_id'), 'finding_links', ['previous_finding_id'],
                    unique=False)
    op.create_index(op.f('ix_finding_links_prev_engagement_id'), 'finding_links', ['prev_engagement_id'],
                    unique=False)

    op.create_table(
        'finding_verifications',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('engagement_id', sa.String(), nullable=False),
        sa.Column('previous_finding_id', sa.String(), nullable=True),
        sa.Column('outcome', OUTCOME, nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('marked_fixed', sa.Boolean(), server_default='false', nullable=False),
        *_snapshot_columns(),
        *_audit_columns(),
        sa.ForeignKeyConstraint(['engagement_id'], ['engagements.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['previous_finding_id'], ['findings.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('engagement_id', 'previous_finding_id', name='uq_finding_verifications_pair'),
    )
    op.create_index('ix_finding_verifications_engagement', 'finding_verifications', ['engagement_id'],
                    unique=False)
    op.create_index(op.f('ix_finding_verifications_previous_finding_id'), 'finding_verifications',
                    ['previous_finding_id'], unique=False)
    op.create_index(op.f('ix_finding_verifications_prev_engagement_id'), 'finding_verifications',
                    ['prev_engagement_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_finding_verifications_prev_engagement_id'), table_name='finding_verifications')
    op.drop_index(op.f('ix_finding_verifications_previous_finding_id'), table_name='finding_verifications')
    op.drop_index('ix_finding_verifications_engagement', table_name='finding_verifications')
    op.drop_table('finding_verifications')
    op.drop_index(op.f('ix_finding_links_prev_engagement_id'), table_name='finding_links')
    op.drop_index(op.f('ix_finding_links_previous_finding_id'), table_name='finding_links')
    op.drop_index(op.f('ix_finding_links_finding_id'), table_name='finding_links')
    op.drop_table('finding_links')
    bind = op.get_bind()
    postgresql.ENUM(name='findingverificationoutcome').drop(bind, checkfirst=True)
    postgresql.ENUM(name='findinglinkrelation').drop(bind, checkfirst=True)
