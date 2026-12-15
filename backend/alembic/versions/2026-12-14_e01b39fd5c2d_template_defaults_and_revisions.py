"""template defaults, revision history and record provenance

Revision ID: e01b39fd5c2d
Revises: e0acfad583c7
Create Date: 2026-12-14

- finding_templates: picker defaults, all nullable (unset keeps the finding
  form's own MEDIUM / 5.0): default_severity (the existing ``severity``
  enum, not recreated), default_cvss_score, default_cvss_vector,
  default_score_model, default_score_inputs (JSON), and default_tag_ids
  (JSON, NOT NULL server_default '[]').
- findings: source_template_revision (nullable int).
- testcases: source_template_id (FK testcase_templates ON DELETE SET NULL,
  indexed) and source_template_revision (nullable int). Existing rows stay
  NULL: which template made them was never recorded.
- template_revisions: published versions of finding / test case templates
  and runbooks (template_type, template_id, revision, event, snapshot JSON,
  changed_fields JSON, AuditMixin columns), unique per (type, id, revision).
- Backfill: every PUBLISHED or ARCHIVED template and runbook gets revision 1
  (event "baseline"), a snapshot of its current content dated at its last
  update, so findings made before it count as "template changed since" when
  the template was edited after they were made, and the first edit after
  the upgrade diffs against something.
"""
import json
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e01b39fd5c2d"
down_revision: Union[str, None] = "e0acfad583c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _list(v):
    if v is None:
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return []
    return list(v) if isinstance(v, list) else []


def _outline(rows):
    """Runbook items as utils.template_revisions._runbook_outline renders them."""
    ids = {r["id"] for r in rows}
    by_parent = {}
    for r in rows:
        by_parent.setdefault(r["parent_id"] if r["parent_id"] in ids else None, []).append(r)
    lines = []

    def walk(parent, depth):
        for r in sorted(by_parent.get(parent, []), key=lambda x: (x["sort_order"], x["id"])):
            lines.append("  " * depth + "- " + (r["frozen_title"] or r["title"] or "(deleted template)"))
            if depth < 50:
                walk(r["id"], depth + 1)
    walk(None, 0)
    return "\n".join(lines)


def _backfill(bind, revisions):
    when = "COALESCE(updated_at, published_at, created_at)"
    who = "COALESCE(published_by, updated_by, created_by)"
    # Compared as text: in a fresh database the ARCHIVED value is added
    # earlier in this same transaction, and an uncommitted enum value can't
    # be used as an enum literal.
    published = "status::text IN ('PUBLISHED', 'ARCHIVED')"

    def add(kind, row, snap):
        changed = [k for k, v in snap.items() if v not in (None, "", [], {})]
        bind.execute(revisions.insert().values(
            id=str(uuid.uuid4()), template_type=kind, template_id=row["id"], revision=1, event="baseline",
            snapshot=snap, changed_fields=changed, created_at=row["at"], updated_at=row["at"],
            created_by=row["who"], updated_by=row["who"],
        ))

    for row in bind.execute(sa.text(
        f"SELECT id, title, category, description, impact, mitigations, \"references\", attack_technique_ids, "
        f"{when} AS at, {who} AS who FROM finding_templates WHERE {published}"
    )).mappings():
        add("finding", row, {
            "title": row["title"], "category": row["category"], "description": row["description"],
            "impact": row["impact"], "mitigations": row["mitigations"], "references": row["references"],
            "attack_technique_ids": _list(row["attack_technique_ids"]),
            "default_severity": None, "default_cvss_score": None, "default_cvss_vector": None,
            "default_score_model": None, "default_score_inputs": None, "default_tags": [],
        })
    for row in bind.execute(sa.text(
        f"SELECT id, title, category, description, steps, expected_result, attack_technique_ids, "
        f"{when} AS at, {who} AS who FROM testcase_templates WHERE {published}"
    )).mappings():
        add("testcase", row, {
            "title": row["title"], "category": row["category"], "description": row["description"],
            "steps": row["steps"], "expected_result": row["expected_result"],
            "attack_technique_ids": _list(row["attack_technique_ids"]),
        })
    items = {}
    for r in bind.execute(sa.text(
        "SELECT ri.id, ri.runbook_id, ri.parent_id, ri.sort_order, ri.frozen_title, t.title "
        "FROM runbook_items ri LEFT JOIN testcase_templates t ON t.id = ri.template_id"
    )).mappings():
        items.setdefault(r["runbook_id"], []).append(dict(r))
    for row in bind.execute(sa.text(
        f"SELECT id, name, description, runbook_type, {when} AS at, {who} AS who FROM runbooks WHERE {published}"
    )).mappings():
        add("runbook", row, {
            "name": row["name"], "description": row["description"], "runbook_type": row["runbook_type"],
            "items": _outline(items.get(row["id"], [])),
        })


def upgrade() -> None:
    # The severity enum already exists (findings.severity): reuse it.
    severity = sa.Enum("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO", name="severity", create_type=False)
    op.add_column("finding_templates", sa.Column("default_severity", severity, nullable=True))
    op.add_column("finding_templates", sa.Column("default_cvss_score", sa.Float(), nullable=True))
    op.add_column("finding_templates", sa.Column("default_cvss_vector", sa.String(length=100), nullable=True))
    op.add_column("finding_templates", sa.Column("default_score_model", sa.String(length=64), nullable=True))
    op.add_column("finding_templates", sa.Column("default_score_inputs", sa.JSON(), nullable=True))
    op.add_column("finding_templates", sa.Column("default_tag_ids", sa.JSON(), nullable=False, server_default="[]"))

    op.add_column("findings", sa.Column("source_template_revision", sa.Integer(), nullable=True))

    op.add_column("testcases", sa.Column("source_template_id", sa.String(), nullable=True))
    op.create_foreign_key("fk_testcases_source_template_id", "testcases", "testcase_templates",
                          ["source_template_id"], ["id"], ondelete="SET NULL")
    op.create_index(op.f("ix_testcases_source_template_id"), "testcases", ["source_template_id"], unique=False)
    op.add_column("testcases", sa.Column("source_template_revision", sa.Integer(), nullable=True))

    revisions = op.create_table(
        "template_revisions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("template_type", sa.String(length=20), nullable=False),
        sa.Column("template_id", sa.String(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("event", sa.String(length=20), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("changed_fields", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("updated_by", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("template_type", "template_id", "revision", name="uq_template_revisions_revision"),
    )
    op.create_index("ix_template_revisions_template", "template_revisions", ["template_type", "template_id"],
                    unique=False)

    _backfill(op.get_bind(), revisions)


def downgrade() -> None:
    op.drop_index("ix_template_revisions_template", table_name="template_revisions")
    op.drop_table("template_revisions")
    op.drop_column("testcases", "source_template_revision")
    op.drop_index(op.f("ix_testcases_source_template_id"), table_name="testcases")
    op.drop_constraint("fk_testcases_source_template_id", "testcases", type_="foreignkey")
    op.drop_column("testcases", "source_template_id")
    op.drop_column("findings", "source_template_revision")
    for col in ("default_tag_ids", "default_score_inputs", "default_score_model", "default_cvss_vector",
                "default_cvss_score", "default_severity"):
        op.drop_column("finding_templates", col)
