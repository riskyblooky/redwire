"""template ARCHIVED status; finding notify_reviewers role

- ``templatestatus`` (shared by finding_templates, testcase_templates and
  runbooks) gains ARCHIVED (docs/configurable-statuses.md §4).
- The built-in In Review finding status gains the ``notify_reviewers`` role
  (entering it notifies the engagement's reviewers), when it still exists.

Revision ID: a6d1f4b8c2e7
Revises: f5c9e3a7b2d1
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "a6d1f4b8c2e7"
down_revision = "f5c9e3a7b2d1"
branch_labels = None
depends_on = None

#: The status that gets the new role (frozen at this revision).
NOTIFY_STATUS = "IN_REVIEW"
NOTIFY_ROLE = "notify_reviewers"


def upgrade() -> None:
    # PG ≥ 12 runs ADD VALUE inside a transaction; the value isn't used here.
    op.execute("ALTER TYPE templatestatus ADD VALUE IF NOT EXISTS 'ARCHIVED'")
    op.execute(sa.text(
        "UPDATE finding_statuses SET roles = CAST(CAST(roles AS jsonb) || to_jsonb(CAST(:role AS text)) AS json) "
        "WHERE key = :key AND NOT (CAST(roles AS jsonb) ? :role)"
    ).bindparams(role=NOTIFY_ROLE, key=NOTIFY_STATUS))


def downgrade() -> None:
    # Postgres can't drop an enum value: archived rows go back to published
    # and ARCHIVED stays in the type, unused.
    op.execute("UPDATE finding_templates SET status = 'PUBLISHED' WHERE status = 'ARCHIVED'")
    op.execute("UPDATE testcase_templates SET status = 'PUBLISHED' WHERE status = 'ARCHIVED'")
    op.execute("UPDATE runbooks SET status = 'PUBLISHED' WHERE status = 'ARCHIVED'")
    op.execute(sa.text(
        "UPDATE finding_statuses SET roles = CAST(CAST(roles AS jsonb) - CAST(:role AS text) AS json)"
    ).bindparams(role=NOTIFY_ROLE))
