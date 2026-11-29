"""Team lead access group: keep what the team-lead role used to grant.

The team-lead role used to bypass a handful of global checks by name: the
calendar (view, create, edit, delete, and anyone's out-of-office), other
users' skill profiles, the dashboard widgets' vault / notification tables,
and every infra vault item regardless of its access list. Those checks are
now group permissions. This migration creates one group holding exactly
those permissions and adds every current team lead to it, so nobody loses
access on upgrade and nobody else gains any. (Granting them to the groups
team leads already belong to would hand them to every other member.)

Team leads created after the upgrade get these only from a group.

Revision ID: a893854a9f5a
Revises: d3da8ce61975
Create Date: 2026-11-28
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "a893854a9f5a"
down_revision = "d3da8ce61975"
branch_labels = None
depends_on = None

GROUP_ID = "227f2d0a-9879-4308-a524-9e41ae47629a"
NAME = "Team lead access"
PERMISSIONS = [
    "calendar_view",
    "calendar_create",
    "calendar_edit",
    "calendar_delete",
    "calendar_manage_ooo",
    "view_all_skill_profiles",
    "view_sensitive_widget_data",
    "view_all_infra_vault",
    "manage_all_infra_vault",
]


def upgrade() -> None:
    conn = op.get_bind()
    leads = conn.execute(sa.text("SELECT id FROM users WHERE role = 'TEAM_LEAD'")).scalars().all()
    if not leads:
        return
    if conn.execute(sa.text("SELECT 1 FROM groups WHERE id = :id"), {"id": GROUP_ID}).first():
        return
    name = NAME
    if conn.execute(sa.text("SELECT 1 FROM groups WHERE name = :n"), {"n": name}).first():
        name = f"{NAME} ({revision})"
    conn.execute(
        sa.text("INSERT INTO groups (id, name, description, is_system, is_default) "
                "VALUES (:id, :name, :description, false, false)"),
        {"id": GROUP_ID, "name": name,
         "description": "What the team-lead role granted by name before 1.9.5. Created for the team leads of that upgrade."},
    )
    conn.execute(
        sa.text("INSERT INTO group_permissions (group_id, permissions) VALUES (:id, CAST(:perms AS JSON))"),
        {"id": GROUP_ID, "perms": json.dumps(PERMISSIONS)},
    )
    for uid in leads:
        conn.execute(
            sa.text("INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g) ON CONFLICT DO NOTHING"),
            {"u": uid, "g": GROUP_ID},
        )


def downgrade() -> None:
    # group_permissions and user_groups cascade.
    op.get_bind().execute(sa.text("DELETE FROM groups WHERE id = :id"), {"id": GROUP_ID})
