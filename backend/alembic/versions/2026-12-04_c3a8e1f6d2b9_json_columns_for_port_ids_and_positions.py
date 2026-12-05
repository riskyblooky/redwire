"""port_ids and attack-graph positions: Text holding JSON -> JSON

Revision ID: c3a8e1f6d2b9
Revises: b9e2f7c4a1d6
Create Date: 2026-12-04
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "c3a8e1f6d2b9"
down_revision = "b9e2f7c4a1d6"
branch_labels = None
depends_on = None

# (table, key columns, column, value used for unparseable / wrong-shaped text)
_PORT_TABLES = (
    ("finding_assets", ("finding_id", "asset_id")),
    ("testcase_assets", ("testcase_id", "asset_id")),
)


def _clean(bind, table, keys, column, want, fallback):
    """Rewrite rows whose text isn't valid JSON of the expected shape, so the
    ``USING col::json`` cast can't fail."""
    cols = ", ".join(keys)
    rows = bind.execute(sa.text(f"SELECT {cols}, {column} FROM {table} WHERE {column} IS NOT NULL")).fetchall()
    for row in rows:
        try:
            ok = isinstance(json.loads(row[-1]), want)
        except (TypeError, ValueError):
            ok = False
        if not ok:
            where = " AND ".join(f"{k} = :{k}" for k in keys)
            bind.execute(sa.text(f"UPDATE {table} SET {column} = :v WHERE {where}"),
                         {"v": fallback, **{k: row[i] for i, k in enumerate(keys)}})


def upgrade():
    bind = op.get_bind()
    for table, keys in _PORT_TABLES:
        _clean(bind, table, keys, "port_ids", list, None)
        bind.execute(sa.text(f"UPDATE {table} SET port_ids = NULL WHERE port_ids IN ('[]', 'null', '')"))
        op.alter_column(table, "port_ids", type_=sa.JSON(), existing_type=sa.Text(),
                        postgresql_using="port_ids::json", existing_nullable=True)
    _clean(bind, "attack_graph_layouts", ("id",), "positions", dict, "{}")
    op.alter_column("attack_graph_layouts", "positions", type_=sa.JSON(), existing_type=sa.Text(),
                    postgresql_using="positions::json", existing_nullable=False)


def downgrade():
    op.alter_column("attack_graph_layouts", "positions", type_=sa.Text(), existing_type=sa.JSON(),
                    postgresql_using="positions::text", existing_nullable=False)
    for table, _keys in _PORT_TABLES:
        op.alter_column(table, "port_ids", type_=sa.Text(), existing_type=sa.JSON(),
                        postgresql_using="port_ids::text", existing_nullable=True)
