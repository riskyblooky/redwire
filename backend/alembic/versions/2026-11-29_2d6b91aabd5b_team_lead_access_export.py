"""Team lead access group: add export_engagement.

Exporting an engagement used to be gated on the admin / team-lead roles by
name. It now needs the export_engagement permission (plus every view
permission on the engagement, which team leads have by role). This adds the
permission to the "Team lead access" group that a893854a9f5a created for the
team leads of the upgrade. With no group there were no team leads to keep,
so it does nothing.

Revision ID: 2d6b91aabd5b
Revises: a893854a9f5a
Create Date: 2026-11-29
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "2d6b91aabd5b"
down_revision = "a893854a9f5a"
branch_labels = None
depends_on = None

GROUP_ID = "227f2d0a-9879-4308-a524-9e41ae47629a"  # a893854a9f5a's group
PERMISSION = "export_engagement"


def _permissions(conn):
    row = conn.execute(sa.text("SELECT permissions FROM group_permissions WHERE group_id = :id"),
                       {"id": GROUP_ID}).first()
    if row is None:
        return None
    perms = row[0]
    return json.loads(perms) if isinstance(perms, str) else list(perms or [])


def _store(conn, perms):
    conn.execute(sa.text("UPDATE group_permissions SET permissions = CAST(:p AS JSON) WHERE group_id = :id"),
                 {"p": json.dumps(perms), "id": GROUP_ID})


def upgrade() -> None:
    conn = op.get_bind()
    perms = _permissions(conn)
    if perms is None:
        return
    if PERMISSION not in perms:
        _store(conn, perms + [PERMISSION])


def downgrade() -> None:
    conn = op.get_bind()
    perms = _permissions(conn)
    if perms is not None and PERMISSION in perms:
        _store(conn, [p for p in perms if p != PERMISSION])
