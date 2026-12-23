"""reports: draft and final issued versions, and report review

Revision ID: 7bf60d6c18b7
Revises: 7d005fd01bc3
Create Date: 2026-12-22

An issued report version is now a DRAFT or the FINAL document
(``engagement_reports.issue_status``, a plain string like
``finding_reviews.status``; null until issued). Reports issued before this
are FINAL (they were the documents that went out), except a file that was
generated as a draft (watermarked, issued with "issue it anyway"): DRAFT,
which is what it says on every page.

A final issued from a reviewed draft records that draft
(``approved_from_id``) and the approvals it had (``approvals``, a JSON
snapshot). ``report_reviews`` holds the reviews of issued drafts, one row
per (report, reviewer), as ``finding_reviews`` does for findings.
"""
from alembic import op
import sqlalchemy as sa

revision = '7bf60d6c18b7'
down_revision = '7d005fd01bc3'
branch_labels = None
depends_on = None

# Issued before drafts and finals: FINAL, unless the file itself is a draft
# (its saved generate request said so, in a format that prints the
# watermark: utils/engagement_reports.is_draft). Tested on its own
# (tests/test_report_review.py).
BACKFILL = sa.text(
    "UPDATE engagement_reports SET issue_status = CASE "
    "WHEN (settings::jsonb ->> 'draft') = 'true' AND format IN ('pdf', 'html', 'docx') THEN 'DRAFT' "
    "ELSE 'FINAL' END "
    "WHERE issued_at IS NOT NULL AND issue_status IS NULL")


def upgrade() -> None:
    op.add_column('engagement_reports', sa.Column('issue_status', sa.String(length=16), nullable=True))
    op.add_column('engagement_reports', sa.Column('approved_from_id', sa.String(), nullable=True))
    op.add_column('engagement_reports', sa.Column('approvals', sa.JSON(), nullable=True))
    op.create_foreign_key('fk_engagement_reports_approved_from', 'engagement_reports', 'engagement_reports',
                          ['approved_from_id'], ['id'], ondelete='SET NULL')
    op.get_bind().execute(BACKFILL)

    op.create_table(
        'report_reviews',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('report_id', sa.String(), nullable=False),
        sa.Column('reviewer_id', sa.String(), nullable=True),
        sa.Column('status', sa.String(length=24), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['report_id'], ['engagement_reports.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('report_id', 'reviewer_id', name='uq_report_review_reviewer'),
    )
    op.create_index(op.f('ix_report_reviews_report_id'), 'report_reviews', ['report_id'], unique=False)
    op.create_index(op.f('ix_report_reviews_reviewer_id'), 'report_reviews', ['reviewer_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_report_reviews_reviewer_id'), table_name='report_reviews')
    op.drop_index(op.f('ix_report_reviews_report_id'), table_name='report_reviews')
    op.drop_table('report_reviews')
    op.drop_constraint('fk_engagement_reports_approved_from', 'engagement_reports', type_='foreignkey')
    op.drop_column('engagement_reports', 'approvals')
    op.drop_column('engagement_reports', 'approved_from_id')
    op.drop_column('engagement_reports', 'issue_status')
