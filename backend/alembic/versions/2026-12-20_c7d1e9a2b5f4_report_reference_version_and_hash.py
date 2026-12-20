"""report reference, version and file hash on the report

Revision ID: c7d1e9a2b5f4
Revises: a4c8e2f61b93
Create Date: 2026-12-20

The reference and version a report prints belong to the report, not the
theme (two clients sharing a theme shared a reference):

- ``engagement_reports`` gains ``reference`` and ``version`` (what the
  report printed / was issued as) and ``file_sha256`` (the saved file's
  hash, recorded at save or upload; older rows get it when issued).
- ``engagements`` gains ``report_reference``, the engagement's default
  reference for the generator.

All nullable, no backfill: the theme's report_reference / report_version
stay as the fallback for reports that set none.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7d1e9a2b5f4'
down_revision: Union[str, None] = 'a4c8e2f61b93'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('engagement_reports', sa.Column('reference', sa.String(length=120), nullable=True))
    op.add_column('engagement_reports', sa.Column('version', sa.String(length=40), nullable=True))
    op.add_column('engagement_reports', sa.Column('file_sha256', sa.String(length=64), nullable=True))
    op.add_column('engagements', sa.Column('report_reference', sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column('engagements', 'report_reference')
    op.drop_column('engagement_reports', 'file_sha256')
    op.drop_column('engagement_reports', 'version')
    op.drop_column('engagement_reports', 'reference')
