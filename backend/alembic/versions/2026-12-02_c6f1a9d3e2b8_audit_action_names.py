"""audit action names: <verb>_<resource> for the old outliers

Revision ID: c6f1a9d3e2b8
Revises: b5e2d8f1a4c7
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "c6f1a9d3e2b8"
down_revision = "b5e2d8f1a4c7"
branch_labels = None
depends_on = None

# (old action, resource_type or None for any, new action)
_RENAMES = [
    ("commented", None, "created_comment"),
    ("uploaded", "evidence", "uploaded_evidence"),
    ("asset_remediated", None, "remediated_asset"),
    ("asset_un-remediated", None, "unremediated_asset"),
    ("created", "stats_page", "created_stats_page"),
    ("updated", "stats_page", "updated_stats_page"),
    ("deleted", "stats_page", "deleted_stats_page"),
]


def _run(pairs):
    for old, rtype, new in pairs:
        sql = "UPDATE activity_logs SET action = :new WHERE action = :old"
        params = {"old": old, "new": new}
        if rtype:
            sql += " AND resource_type = :rtype"
            params["rtype"] = rtype
        op.get_bind().execute(sa.text(sql), params)


def upgrade():
    _run(_RENAMES)


def downgrade():
    _run([(new, rtype, old) for old, rtype, new in _RENAMES])
