"""import provenance: which scanner import created each asset, port and finding

Revision ID: 87628505d91e
Revises: c4e8a1f05d37
Create Date: 2026-12-14

assets / asset_ports / findings get a nullable ``import_id`` (FK to
scan_imports, ON DELETE SET NULL, indexed); existing rows stay NULL (their
import is unknown). asset_ports also get nullable created_at / updated_at so
an undo can tell a port edited since its import from an untouched one; they
stay NULL on existing rows. scan_imports gets undone_at / undone_by (FK to
users, ON DELETE SET NULL) for POST /imports/scans/{id}/undo.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '87628505d91e'
down_revision: Union[str, None] = 'c4e8a1f05d37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STAMPED = ("assets", "asset_ports", "findings")


def upgrade() -> None:
    for table in _STAMPED:
        op.add_column(table, sa.Column('import_id', sa.String(), nullable=True))
        op.create_foreign_key(f'fk_{table}_import_id', table, 'scan_imports', ['import_id'], ['id'],
                              ondelete='SET NULL')
        op.create_index(op.f(f'ix_{table}_import_id'), table, ['import_id'], unique=False)
    op.add_column('asset_ports', sa.Column('created_at', sa.DateTime(), nullable=True))
    op.add_column('asset_ports', sa.Column('updated_at', sa.DateTime(), nullable=True))
    op.add_column('scan_imports', sa.Column('undone_at', sa.DateTime(), nullable=True))
    op.add_column('scan_imports', sa.Column('undone_by', sa.String(), nullable=True))
    op.create_foreign_key('fk_scan_imports_undone_by', 'scan_imports', 'users', ['undone_by'], ['id'],
                          ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_scan_imports_undone_by', 'scan_imports', type_='foreignkey')
    op.drop_column('scan_imports', 'undone_by')
    op.drop_column('scan_imports', 'undone_at')
    op.drop_column('asset_ports', 'updated_at')
    op.drop_column('asset_ports', 'created_at')
    for table in reversed(_STAMPED):
        op.drop_index(op.f(f'ix_{table}_import_id'), table_name=table)
        op.drop_constraint(f'fk_{table}_import_id', table, type_='foreignkey')
        op.drop_column(table, 'import_id')
