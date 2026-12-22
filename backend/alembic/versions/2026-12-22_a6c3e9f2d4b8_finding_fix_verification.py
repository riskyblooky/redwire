"""findings: how to confirm the fix

Revision ID: a6c3e9f2d4b8
Revises: f3b9d6a1c8e2
Create Date: 2026-12-22

A finding (and a finding template, which pre-fills it) gets
``fix_verification``: markdown telling the client how to check that the
fix worked (a request that must now fail, a setting to read back).
Reports print it as "How to confirm the fix" in finding details. Text,
nullable: both tables are populated and an empty value prints nothing, so
no backfill.

Finding details blocks (layouts and layout templates) that list their
fields explicitly and print the recommendations get the new field right
after them, so it prints wherever the fix does once someone fills it in
(the field did not exist, so no layout chose to leave it out). Downgrade
takes it out of those lists again.
"""
import json

from alembic import op
import sqlalchemy as sa

revision = 'a6c3e9f2d4b8'
down_revision = 'f3b9d6a1c8e2'
branch_labels = None
depends_on = None

# (select, update) per table: literal statements, bound values only.
_STATEMENTS = (
    ("SELECT id, options FROM report_sections WHERE block_type = 'finding_details' AND options IS NOT NULL",
     "UPDATE report_sections SET options = CAST(:o AS json) WHERE id = :id"),
    ("SELECT id, options FROM report_layout_template_sections "
     "WHERE block_type = 'finding_details' AND options IS NOT NULL",
     "UPDATE report_layout_template_sections SET options = CAST(:o AS json) WHERE id = :id"),
)
_FIELD = 'fix_verification'


def _rewrite(fn) -> None:
    bind = op.get_bind()
    for select_sql, update_sql in _STATEMENTS:
        rows = bind.execute(sa.text(select_sql)).all()
        for row_id, options in rows:
            opts = options if isinstance(options, dict) else json.loads(options or 'null')
            if not isinstance(opts, dict):
                continue
            new = fn(dict(opts))
            if new is not None:
                bind.execute(sa.text(update_sql), {'o': json.dumps(new), 'id': row_id})


def _add(opts: dict):
    fields = opts.get('fields')
    if not isinstance(fields, list) or 'mitigations' not in fields or _FIELD in fields:
        return None
    at = fields.index('mitigations') + 1
    opts['fields'] = fields[:at] + [_FIELD] + fields[at:]
    return opts


def _remove(opts: dict):
    fields = opts.get('fields')
    labels = opts.get('field_labels')
    changed = False
    if isinstance(fields, list) and _FIELD in fields:
        opts['fields'] = [f for f in fields if f != _FIELD]
        changed = True
    if isinstance(labels, dict) and _FIELD in labels:
        opts['field_labels'] = {k: v for k, v in labels.items() if k != _FIELD}
        changed = True
    return opts if changed else None


def upgrade() -> None:
    op.add_column('findings', sa.Column('fix_verification', sa.Text(), nullable=True))
    op.add_column('finding_templates', sa.Column('fix_verification', sa.Text(), nullable=True))
    _rewrite(_add)


def downgrade() -> None:
    _rewrite(_remove)
    op.drop_column('finding_templates', 'fix_verification')
    op.drop_column('findings', 'fix_verification')
