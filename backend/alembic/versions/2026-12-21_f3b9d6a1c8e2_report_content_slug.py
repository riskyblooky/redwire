"""report content library: a slug for the seeded system items

Revision ID: f3b9d6a1c8e2
Revises: e8a4c2d9f1b7
Create Date: 2026-12-21

docs/report-engine-weasyprint.md section 9.5 (M8). The seeded system items
(severity definitions, methodology, limitations, confidentiality notice) are
found by ``slug`` when the seeder runs again, so renaming one does not make
the seeder add a second copy. String(60), unique, null (items a user makes
have none); ``report_content_items`` is new in e8a4c2d9f1b7 and empty until
this release seeds it, so the nullable column needs no backfill.
"""
from alembic import op
import sqlalchemy as sa

revision = 'f3b9d6a1c8e2'
down_revision = 'e8a4c2d9f1b7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('report_content_items', sa.Column('slug', sa.String(length=60), nullable=True))
    op.create_unique_constraint('uq_report_content_items_slug', 'report_content_items', ['slug'])


def downgrade() -> None:
    op.drop_constraint('uq_report_content_items_slug', 'report_content_items', type_='unique')
    op.drop_column('report_content_items', 'slug')
