"""issued reports and permanent finding numbers

Revision ID: ff67f1cddf08
Revises: eebb5a4922a7
Create Date: 2026-12-19

``engagement_reports`` gains ``issued_at`` / ``issued_by`` (users, ON DELETE
SET NULL) and ``finding_numbers`` (JSON {finding_id: number}: what a saved
generated report printed). ``findings`` gains ``report_number`` (unique per
engagement where set: partial unique index) with ``report_number_frozen_at``
/ ``report_number_frozen_in``; ``engagements`` gains ``last_report_number``
(the high-water mark, so a deleted finding's number is never reused).
All nullable and null to start: nothing is issued yet, so every report
numbers its findings by position exactly as before.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ff67f1cddf08'
down_revision: Union[str, None] = 'eebb5a4922a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('engagement_reports', sa.Column('finding_numbers', sa.JSON(), nullable=True))
    op.add_column('engagement_reports', sa.Column('issued_at', sa.DateTime(), nullable=True))
    op.add_column('engagement_reports', sa.Column('issued_by', sa.String(), nullable=True))
    op.create_foreign_key('engagement_reports_issued_by_fkey', 'engagement_reports', 'users', ['issued_by'], ['id'], ondelete='SET NULL')
    op.add_column('engagements', sa.Column('last_report_number', sa.Integer(), nullable=True))
    op.add_column('findings', sa.Column('report_number', sa.Integer(), nullable=True))
    op.add_column('findings', sa.Column('report_number_frozen_at', sa.DateTime(), nullable=True))
    op.add_column('findings', sa.Column('report_number_frozen_in', sa.String(length=255), nullable=True))
    op.create_index('uq_findings_engagement_report_number', 'findings', ['engagement_id', 'report_number'], unique=True, postgresql_where=sa.text('report_number IS NOT NULL'))


def downgrade() -> None:
    op.drop_index('uq_findings_engagement_report_number', table_name='findings', postgresql_where=sa.text('report_number IS NOT NULL'))
    op.drop_column('findings', 'report_number_frozen_in')
    op.drop_column('findings', 'report_number_frozen_at')
    op.drop_column('findings', 'report_number')
    op.drop_column('engagements', 'last_report_number')
    op.drop_constraint('engagement_reports_issued_by_fkey', 'engagement_reports', type_='foreignkey')
    op.drop_column('engagement_reports', 'issued_by')
    op.drop_column('engagement_reports', 'issued_at')
    op.drop_column('engagement_reports', 'finding_numbers')
