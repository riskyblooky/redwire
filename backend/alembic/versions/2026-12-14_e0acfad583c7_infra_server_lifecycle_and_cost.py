"""infra server lifecycle and cost: expiry / burned on servers, cost on both

Revision ID: e0acfad583c7
Revises: 87628505d91e
Create Date: 2026-12-14

Servers (infra_items) get the lifecycle domains got in 3b6845729899:
- expires_on (renewal / expiry date, indexed for the daily job), auto_renew
  (NOT NULL, server_default false), burned_on, burned_reason, and
  last_expiry_notice_days (the smallest 30 / 14 / 3 / 0 threshold notified).
- The server status column is a String(20), not a Postgres enum: the new
  BURNED and EXPIRED values need no type change.

Servers and domains both get a cost: cost_amount NUMERIC(12,2) and
cost_period String(10) (MONTHLY / YEARLY / ONE_TIME, uppercase strings), in
the single org currency (auth_settings key infra_currency, default USD).

All new columns are nullable or have a server default; existing rows keep
working unchanged.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e0acfad583c7"
down_revision: Union[str, None] = "87628505d91e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_SERVER_COLUMNS = [
    sa.Column("expires_on", sa.Date(), nullable=True),
    sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    sa.Column("burned_on", sa.Date(), nullable=True),
    sa.Column("burned_reason", sa.Text(), nullable=True),
    sa.Column("last_expiry_notice_days", sa.Integer(), nullable=True),
]


def _cost_columns():
    return [
        sa.Column("cost_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("cost_period", sa.String(10), nullable=True),
    ]


def _existing_columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    have = _existing_columns("infra_items")
    for col in _SERVER_COLUMNS + _cost_columns():
        if col.name not in have:
            op.add_column("infra_items", col)
    indexes = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("infra_items")}
    if "ix_infra_items_expires_on" not in indexes:
        op.create_index("ix_infra_items_expires_on", "infra_items", ["expires_on"])

    have = _existing_columns("infra_domains")
    for col in _cost_columns():
        if col.name not in have:
            op.add_column("infra_domains", col)


def downgrade() -> None:
    for name in ("cost_period", "cost_amount"):
        op.drop_column("infra_domains", name)
    op.drop_index("ix_infra_items_expires_on", table_name="infra_items")
    for name in ("cost_period", "cost_amount", "last_expiry_notice_days", "burned_reason", "burned_on",
                 "auto_renew", "expires_on"):
        op.drop_column("infra_items", name)
    # Servers marked BURNED / EXPIRED fall back to DECOMMISSIONED (the
    # statuses the older code accepts).
    op.execute(sa.text(
        "UPDATE infra_items SET status = 'DECOMMISSIONED' WHERE status IN ('BURNED', 'EXPIRED')"
    ))
