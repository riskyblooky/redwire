"""theme toggles for the risk overview and attack graph

Revision ID: a4c8e2f61b93
Revises: ff67f1cddf08
Create Date: 2026-12-20

``report_themes`` gains ``show_risk_overview`` and ``show_attack_graph``.
The report generators already read both (a missing value meant "on"), so
they default to true: existing themes keep printing both sections.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4c8e2f61b93'
down_revision: Union[str, None] = 'ff67f1cddf08'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('report_themes', sa.Column('show_risk_overview', sa.Boolean(), nullable=True,
                                             server_default=sa.text('true')))
    op.add_column('report_themes', sa.Column('show_attack_graph', sa.Boolean(), nullable=True,
                                             server_default=sa.text('true')))


def downgrade() -> None:
    op.drop_column('report_themes', 'show_attack_graph')
    op.drop_column('report_themes', 'show_risk_overview')
