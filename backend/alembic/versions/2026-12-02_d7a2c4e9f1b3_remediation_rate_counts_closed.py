"""built-in Remediation Rate widget counts fixed (CLOSED) findings

REMEDIATED now means "fix pending retest"; only CLOSED counts as fixed
(utils/status_roles.FINDING_FIXED). System widgets are seeded only when
missing, so existing installs need their stored filter updated.

Revision ID: d7a2c4e9f1b3
Revises: c6f1a9d3e2b8
Create Date: 2026-12-02
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "d7a2c4e9f1b3"
down_revision = "c6f1a9d3e2b8"
branch_labels = None
depends_on = None

_WIDGET_ID = "sys-remediation-rate"


def _swap(old: str, new: str) -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text("SELECT config FROM dashboard_widgets WHERE id = :id"), {"id": _WIDGET_ID}
    ).first()
    if row is None or row[0] is None:
        return
    config = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    changed = False
    for query in config.get("queries", []):
        for flt in query.get("filters", []):
            if flt.get("column") == "status" and flt.get("value") == old:
                flt["value"] = new
                changed = True
    if changed:
        conn.execute(
            sa.text("UPDATE dashboard_widgets SET config = CAST(:config AS JSON) WHERE id = :id"),
            {"config": json.dumps(config), "id": _WIDGET_ID},
        )


def upgrade() -> None:
    _swap("REMEDIATED", "CLOSED")


def downgrade() -> None:
    _swap("CLOSED", "REMEDIATED")
