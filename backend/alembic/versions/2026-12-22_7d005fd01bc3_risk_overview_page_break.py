"""reports: the risk overview follows its page break setting

Revision ID: 7d005fd01bc3
Revises: a6c3e9f2d4b8
Create Date: 2026-12-22

Until now the new PDF engine started every risk overview block on a new
page whatever the block's "Page break before" said. It now follows the
setting, so the executive brief's overview can flow on after its key facts
(two pages). To keep every existing layout and layout template printing as
it did, each risk overview block without a page break gets one, except in
the seeded executive brief template (slug ``executive-brief``), whose
overview is meant to flow. Layouts already made from that template keep
the page break they print with today.

Data only. Downgrade does nothing: the old engine ignores the setting, and
which blocks had it off before cannot be told apart afterwards.
"""
from alembic import op
import sqlalchemy as sa

revision = '7d005fd01bc3'
down_revision = 'a6c3e9f2d4b8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE report_sections SET page_break_before = true "
        "WHERE block_type = :kind AND page_break_before IS NOT TRUE"), {'kind': 'risk_overview'})
    bind.execute(sa.text(
        "UPDATE report_layout_template_sections SET page_break_before = true "
        "WHERE block_type = :kind AND page_break_before IS NOT TRUE "
        "AND template_id NOT IN (SELECT id FROM report_layout_templates WHERE slug = :brief)"),
        {'kind': 'risk_overview', 'brief': 'executive-brief'})


def downgrade() -> None:
    pass
