"""Drop four permissions nothing ever checked.

delete_any_engagement, view_all_analytics, runbook_view and runbook_create
are gone from the Permission enum: no endpoint consulted them (engagement
delete is engagement_delete, stats scoping is view_all_engagements, runbooks
are open to every user like the template libraries). Saving a group or role
rejects unknown permission names, so they're removed from every stored group
and engagement role too.

The downgrade doesn't put them back: they granted nothing, and the code they
belong to no longer knows them.

Revision ID: 7c41e0b2d9f3
Revises: 2d6b91aabd5b
Create Date: 2026-11-29
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "7c41e0b2d9f3"
down_revision = "2d6b91aabd5b"
branch_labels = None
depends_on = None

REMOVED = {"delete_any_engagement", "view_all_analytics", "runbook_view", "runbook_create"}
TABLES = (("group_permissions", "group_id"), ("engagement_role_permissions", "role_id"))


def upgrade() -> None:
    conn = op.get_bind()
    for table, key in TABLES:
        # Table names come from the constant above, not from input.
        rows = conn.execute(sa.text(f"SELECT {key}, permissions FROM {table}")).fetchall()
        for row_id, perms in rows:
            perms = json.loads(perms) if isinstance(perms, str) else list(perms or [])
            kept = [p for p in perms if p not in REMOVED]
            if kept != perms:
                conn.execute(sa.text(f"UPDATE {table} SET permissions = CAST(:p AS JSON) WHERE {key} = :id"),
                             {"p": json.dumps(kept), "id": row_id})


def downgrade() -> None:
    pass
