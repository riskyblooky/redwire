"""finding close times, template link, test case executed_at

Revision ID: ea1395a5e549
Revises: 3b6845729899
Create Date: 2026-12-12

Per-client analytics need real close times (MTTR used updated_at, i.e.
"last edited", as a stand-in):

- findings.status_changed_at: the last status transition;
- findings.closed_at: when the finding last entered a resolved status
  (cleared when it is reopened), indexed;
- findings.source_template_id: the finding template it was created from
  (FK finding_templates, ON DELETE SET NULL, indexed);
- testcases.executed_at: when a result was first recorded.

All nullable. Backfill (bound params, idempotent: only NULL values are
filled, so re-running is a no-op):

- closed_at, for findings whose status is currently resolved: the newest
  version_history row that moved the finding from a non-resolved status
  into a resolved one. version_history snapshots the state *before* an
  update, so the status a row moved *to* is the next row's snapshot status
  (or the finding's current status for the newest row). No such row: the
  finding's updated_at.
- status_changed_at: the newest version_history row whose changed_fields
  include status; else updated_at.
- executed_at: updated_at for test cases that are executed or have a
  detection verdict.
"""
from alembic import op
import sqlalchemy as sa


revision = "ea1395a5e549"
down_revision = "3b6845729899"
branch_labels = None
depends_on = None

# The built-in resolved statuses, for a database with no finding_statuses
# rows (the seeding migration always adds them; belt and braces).
_DEFAULT_RESOLVED = ["CLOSED", "RISK_ACCEPTED"]
_DEFAULT_DETECTION = "NOT_ASSESSED"


def _columns(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _resolved_keys(bind) -> list[str]:
    rows = bind.execute(sa.text("SELECT key, roles FROM finding_statuses")).fetchall()
    if not rows:
        return list(_DEFAULT_RESOLVED)
    keys = []
    for key, roles in rows:
        if isinstance(roles, str):
            import json
            try:
                roles = json.loads(roles)
            except ValueError:
                roles = []
        if "resolved" in (roles or []):
            keys.append(key)
    return keys


def backfill(bind) -> None:
    """Fill the new columns from history. Safe to re-run: only NULLs are
    written. Takes a sync connection (the tests call it directly)."""
    resolved = _resolved_keys(bind)

    bind.execute(sa.text("""
        UPDATE findings f
           SET status_changed_at = COALESCE((
                   SELECT MAX(vh.created_at)
                     FROM version_history vh
                    WHERE vh.entity_type = :entity_type
                      AND vh.entity_id = f.id
                      AND CAST(vh.changed_fields AS jsonb) @> CAST(:status_field AS jsonb)
               ), f.updated_at)
         WHERE f.status_changed_at IS NULL
    """), {"entity_type": "finding", "status_field": '["status"]'})

    if resolved:
        bind.execute(sa.text("""
            WITH hist AS (
                SELECT vh.entity_id AS finding_id,
                       vh.created_at,
                       CAST(vh.changed_fields AS jsonb) @> CAST(:status_field AS jsonb) AS status_changed,
                       vh.snapshot ->> 'status' AS before_status,
                       COALESCE(
                           LEAD(vh.snapshot ->> 'status')
                               OVER (PARTITION BY vh.entity_id ORDER BY vh.version),
                           f.status) AS after_status
                  FROM version_history vh
                  JOIN findings f ON f.id = vh.entity_id
                 WHERE vh.entity_type = :entity_type
            ), closes AS (
                SELECT finding_id, MAX(created_at) AS closed_at
                  FROM hist
                 WHERE status_changed
                   AND before_status IS NOT NULL
                   AND NOT (before_status = ANY(:resolved))
                   AND after_status = ANY(:resolved)
                 GROUP BY finding_id
            )
            UPDATE findings f
               SET closed_at = COALESCE(
                       (SELECT c.closed_at FROM closes c WHERE c.finding_id = f.id),
                       f.updated_at)
             WHERE f.closed_at IS NULL
               AND f.status = ANY(:resolved)
        """), {"entity_type": "finding", "status_field": '["status"]', "resolved": resolved})

    bind.execute(sa.text("""
        UPDATE testcases
           SET executed_at = updated_at
         WHERE executed_at IS NULL
           AND (is_executed IS TRUE OR detection_result <> :not_assessed)
    """), {"not_assessed": _DEFAULT_DETECTION})


def upgrade() -> None:
    bind = op.get_bind()
    finding_cols = _columns(bind, "findings")
    if "status_changed_at" not in finding_cols:
        op.add_column("findings", sa.Column("status_changed_at", sa.DateTime(), nullable=True))
    if "closed_at" not in finding_cols:
        op.add_column("findings", sa.Column("closed_at", sa.DateTime(), nullable=True))
        op.create_index("ix_findings_closed_at", "findings", ["closed_at"])
    if "source_template_id" not in finding_cols:
        op.add_column("findings", sa.Column("source_template_id", sa.String(), nullable=True))
        op.create_foreign_key(
            "fk_findings_source_template_id", "findings", "finding_templates",
            ["source_template_id"], ["id"], ondelete="SET NULL",
        )
        op.create_index("ix_findings_source_template_id", "findings", ["source_template_id"])
    if "executed_at" not in _columns(bind, "testcases"):
        op.add_column("testcases", sa.Column("executed_at", sa.DateTime(), nullable=True))

    backfill(bind)


def downgrade() -> None:
    op.drop_column("testcases", "executed_at")
    op.drop_index("ix_findings_source_template_id", table_name="findings")
    op.drop_constraint("fk_findings_source_template_id", "findings", type_="foreignkey")
    op.drop_column("findings", "source_template_id")
    op.drop_index("ix_findings_closed_at", table_name="findings")
    op.drop_column("findings", "closed_at")
    op.drop_column("findings", "status_changed_at")
