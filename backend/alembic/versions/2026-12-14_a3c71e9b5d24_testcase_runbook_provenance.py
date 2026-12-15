"""testcase runbook provenance: which runbook (and runbook item) made a test case

Revision ID: a3c71e9b5d24
Revises: e01b39fd5c2d
Create Date: 2026-12-14

testcases get nullable ``source_runbook_id`` (FK to runbooks) and
``source_runbook_item_id`` (FK to runbook_items), both ON DELETE SET NULL
and indexed. Stamped by POST /runbooks/{id}/apply/{engagement_id}; existing
rows stay NULL (their runbook is unknown). Editing a runbook's items
replaces the item rows, so the item link of earlier applies goes NULL then
while the runbook link stays.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c71e9b5d24'
down_revision: Union[str, None] = 'e01b39fd5c2d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLS = (
    ("source_runbook_id", "runbooks"),
    ("source_runbook_item_id", "runbook_items"),
)


def upgrade() -> None:
    for col, target in _COLS:
        op.add_column('testcases', sa.Column(col, sa.String(), nullable=True))
        op.create_foreign_key(f'fk_testcases_{col}', 'testcases', target, [col], ['id'],
                              ondelete='SET NULL')
        op.create_index(op.f(f'ix_testcases_{col}'), 'testcases', [col], unique=False)


def downgrade() -> None:
    for col, _target in reversed(_COLS):
        op.drop_index(op.f(f'ix_testcases_{col}'), table_name='testcases')
        op.drop_constraint(f'fk_testcases_{col}', 'testcases', type_='foreignkey')
        op.drop_column('testcases', col)
