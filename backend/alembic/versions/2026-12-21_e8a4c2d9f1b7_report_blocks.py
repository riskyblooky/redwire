"""report blocks: layouts become ordered lists of blocks with options

Revision ID: e8a4c2d9f1b7
Revises: d5b2f8c1a7e3
Create Date: 2026-12-21

docs/report-engine-weasyprint.md section 9.1 (M7).

Schema:

- ``report_content_items`` (new; the reusable content library, AuditMixin).
- ``report_sections`` and ``report_layout_template_sections`` gain
  ``block_type`` (String(40), not null, server default 'text'; a registry
  kind, not a PostgreSQL enum, so a new kind needs no ALTER TYPE),
  ``options`` (JSON) and ``content_ref_id`` (FK to report_content_items,
  ON DELETE SET NULL). Template sections also gain ``classification_level``,
  ``classification_suffix`` and ``page_break_before`` (templates could not
  store marking or page breaks).
- ``section_type`` becomes nullable on both: it is still written for the
  blocks that are one of the four old kinds (the Classic PDF, Word and
  Markdown code read it until ReportLab is deleted) and null for the rest.
- ``report_layouts.settings`` and ``report_layout_templates.settings``
  (JSON); templates gain ``slug`` (String(60), unique, null), ``is_system``
  (boolean, default false) and ``engagement_types`` (JSON).

Data: every layout and every layout template is rewritten as blocks, with
today's fixed output order made explicit, so it renders the same content in
the same order:

=================== ============================================================
(implicit)          ``cover`` first, ``contents`` second (the cover still prints
                    only when the theme shows one, as before)
(implicit)          ``risk_overview`` and ``attack_narrative`` (mode graph) next,
                    when the layout has a findings section (each still subject
                    to the theme's toggle)
``text``            ``text``, content and marking kept
``findings``        ``findings_summary`` (the same row: id and review threads
                    kept) then a new ``finding_details`` row with the same title,
                    marking and page break, options LEGACY_DETAILS_OPTIONS
``testcases``       ``test_cases``
``cleanup_artifacts`` ``cleanup``
=================== ============================================================

The mapping is FROZEN here (a copy of ``utils/reports/blocks/legacy.py`` as
of this revision), not imported: a migration must give the same result
whenever it runs. ``tests/test_report_blocks_migration.py`` checks this copy
against the live one.

Downgrade: the parts made explicit and every block of a new kind are
deleted (they did not exist before; blocks of the new kinds added since are
lost), a ``finding_details`` row that follows a ``findings_summary`` is folded
back into it, then the columns and the table are dropped and section_type
is made not null again.
"""
import json
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e8a4c2d9f1b7'
down_revision: Union[str, None] = 'd5b2f8c1a7e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ── Frozen copy of utils/reports/blocks/legacy.py (2026-12-21) ──────────────

SINGLE = {'text': 'text', 'testcases': 'test_cases', 'cleanup_artifacts': 'cleanup'}
STRUCTURAL_TITLES = {'cover': 'Cover', 'contents': 'Contents', 'risk_overview': 'Risk Overview',
                     'attack_narrative': 'Attack Graph'}
LEGACY_DETAILS_OPTIONS = {
    'show_title': False,
    'fields': ['description', 'impact', 'steps_to_reproduce', 'technical_details', 'mitigations', 'references'],
    'compact_from': None,
    'attack_path': True,
}
OLD_KINDS = ('text', 'findings_summary', 'finding_details', 'test_cases', 'cleanup')


def blocks_for(row: dict) -> list:
    """One old section → [(block_type, options, keeps_row)]. ``keeps_row``:
    the existing row becomes this block (its id and threads survive)."""
    st = (row.get('section_type') or 'text').lower()
    if st == 'findings':
        return [('findings_summary', None, True), ('finding_details', dict(LEGACY_DETAILS_OPTIONS), False)]
    return [(SINGLE.get(st, 'text'), None, True)]


def plan(rows: list) -> list:
    """An old layout's rows (in order) → its blocks in order: dicts with
    block_type, options and either ``row`` (the existing row it reuses) or
    ``copy_of`` (a new row copying that row's title / marking / page break)
    or ``structural`` (a new row for a part that used to be implicit)."""
    out = [{'block_type': 'cover', 'structural': True}, {'block_type': 'contents', 'structural': True}]
    if any((r.get('section_type') or '').lower() == 'findings' for r in rows):
        out += [{'block_type': 'risk_overview', 'structural': True},
                {'block_type': 'attack_narrative', 'structural': True, 'options': {'mode': 'graph'}}]
    for r in rows:
        for block_type, options, keeps in blocks_for(r):
            out.append({'block_type': block_type, 'options': options,
                        **({'row': r} if keeps else {'copy_of': r})})
    return out


SECTION_TYPE_OF = {'text': 'text', 'findings_summary': 'findings', 'finding_details': 'findings',
                   'test_cases': 'testcases', 'cleanup': 'cleanup_artifacts'}


def _add_block_columns(table: str) -> None:
    op.add_column(table, sa.Column('block_type', sa.String(length=40), nullable=False, server_default='text'))
    op.add_column(table, sa.Column('options', sa.JSON(), nullable=True))
    op.add_column(table, sa.Column('content_ref_id', sa.String(), nullable=True))
    op.create_foreign_key(f'fk_{table}_content_ref_id', table, 'report_content_items',
                          ['content_ref_id'], ['id'], ondelete='SET NULL')
    op.create_index(f'ix_{table}_content_ref_id', table, ['content_ref_id'], unique=False)
    op.alter_column(table, 'section_type', existing_type=sa.Enum(name='sectiontype'), nullable=True)


def _migrate(bind, table: str, parent_col: str, has_marking: bool) -> None:
    cols = 'id, {p}, section_type, title, sort_order'.format(p=parent_col)
    if has_marking:
        cols += ', classification_level, classification_suffix, page_break_before'
    rows = bind.execute(sa.text(f'SELECT {cols} FROM {table} ORDER BY {parent_col}, sort_order, id')).mappings().all()
    parents = bind.execute(sa.text(
        'SELECT id FROM report_layouts' if table == 'report_sections' else 'SELECT id FROM report_layout_templates'
    )).scalars().all()
    by_parent: dict = {p: [] for p in parents}
    for r in rows:
        by_parent.setdefault(r[parent_col], []).append(dict(r))
    update = sa.text(f'UPDATE {table} SET block_type = :bt, options = CAST(:opts AS JSON), sort_order = :so '
                     f'WHERE id = :id')
    insert_cols = f'id, {parent_col}, block_type, options, section_type, title, content, sort_order'
    insert_vals = f':id, :parent, :bt, CAST(:opts AS JSON), CAST(:st AS sectiontype), :title, \'\', :so'
    if has_marking:
        insert_cols += ', classification_level, classification_suffix, page_break_before'
        insert_vals += ', :cl, :cs, :pb'
    insert = sa.text(f'INSERT INTO {table} ({insert_cols}) VALUES ({insert_vals})')
    for parent, prow in by_parent.items():
        for i, b in enumerate(plan(prow)):
            opts = json.dumps(b['options']) if b.get('options') else None
            if 'row' in b:
                bind.execute(update, {'bt': b['block_type'], 'opts': opts, 'so': i, 'id': b['row']['id']})
                continue
            src = b.get('copy_of') or {}
            params = {'id': str(uuid.uuid4()), 'parent': parent, 'bt': b['block_type'], 'opts': opts,
                      'st': SECTION_TYPE_OF.get(b['block_type']), 'so': i,
                      'title': src.get('title') if src else STRUCTURAL_TITLES[b['block_type']]}
            if has_marking:
                params.update(cl=src.get('classification_level'), cs=src.get('classification_suffix'),
                              pb=src.get('page_break_before') if src else False)
            bind.execute(insert, params)


def upgrade() -> None:
    op.create_table(
        'report_content_items',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('content', sa.Text(), nullable=False, server_default=''),
        sa.Column('tags', sa.JSON(), nullable=True),
        sa.Column('is_system', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('created_by', sa.String(), nullable=True),
        sa.Column('updated_by', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_report_content_items_name', 'report_content_items', ['name'], unique=False)

    _add_block_columns('report_sections')
    _add_block_columns('report_layout_template_sections')
    op.add_column('report_layout_template_sections',
                  sa.Column('classification_level', sa.String(length=20), nullable=True))
    op.add_column('report_layout_template_sections',
                  sa.Column('classification_suffix', sa.String(length=120), nullable=True))
    op.add_column('report_layout_template_sections', sa.Column('page_break_before', sa.Boolean(), nullable=True))

    op.add_column('report_layouts', sa.Column('settings', sa.JSON(), nullable=True))
    op.add_column('report_layout_templates', sa.Column('settings', sa.JSON(), nullable=True))
    op.add_column('report_layout_templates', sa.Column('slug', sa.String(length=60), nullable=True))
    op.create_unique_constraint('uq_report_layout_templates_slug', 'report_layout_templates', ['slug'])
    op.add_column('report_layout_templates',
                  sa.Column('is_system', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('report_layout_templates', sa.Column('engagement_types', sa.JSON(), nullable=True))

    bind = op.get_bind()
    _migrate(bind, 'report_sections', 'report_layout_id', has_marking=True)
    _migrate(bind, 'report_layout_template_sections', 'template_id', has_marking=True)


def _fold_back(bind, table: str, parent_col: str) -> None:
    """Undo the data migration as far as the old model can hold it."""
    rows = bind.execute(sa.text(
        f'SELECT id, {parent_col} AS parent, block_type FROM {table} ORDER BY {parent_col}, sort_order, id'
    )).mappings().all()
    drop: list = []
    prev = {}
    for r in rows:
        if r['block_type'] not in OLD_KINDS:
            drop.append(r['id'])
            continue
        last = prev.get(r['parent'])
        if r['block_type'] == 'finding_details' and last == 'findings_summary':
            drop.append(r['id'])          # its summary row is the old findings section
        prev[r['parent']] = r['block_type']
    for i in range(0, len(drop), 500):
        bind.execute(sa.text(f'DELETE FROM {table} WHERE id IN :ids')
                     .bindparams(sa.bindparam('ids', expanding=True)), {'ids': drop[i:i + 500]})
    # Whatever is left is one of the four old kinds: make section_type say so.
    for bt, st in SECTION_TYPE_OF.items():
        bind.execute(sa.text(f'UPDATE {table} SET section_type = CAST(:st AS sectiontype) '
                             f'WHERE block_type = :bt AND section_type IS NULL'), {'st': st, 'bt': bt})
    bind.execute(sa.text(f'DELETE FROM {table} WHERE section_type IS NULL'))
    # Contiguous sort order again, in the order they were in.
    left = bind.execute(sa.text(
        f'SELECT id, {parent_col} AS parent FROM {table} ORDER BY {parent_col}, sort_order, id')).mappings().all()
    n: dict = {}
    for r in left:
        i = n.get(r['parent'], 0)
        n[r['parent']] = i + 1
        bind.execute(sa.text(f'UPDATE {table} SET sort_order = :so WHERE id = :id'), {'so': i, 'id': r['id']})


def _drop_block_columns(table: str) -> None:
    op.alter_column(table, 'section_type', existing_type=sa.Enum(name='sectiontype'), nullable=False)
    op.drop_index(f'ix_{table}_content_ref_id', table_name=table)
    op.drop_constraint(f'fk_{table}_content_ref_id', table, type_='foreignkey')
    op.drop_column(table, 'content_ref_id')
    op.drop_column(table, 'options')
    op.drop_column(table, 'block_type')


def downgrade() -> None:
    bind = op.get_bind()
    _fold_back(bind, 'report_sections', 'report_layout_id')
    _fold_back(bind, 'report_layout_template_sections', 'template_id')

    op.drop_column('report_layout_templates', 'engagement_types')
    op.drop_column('report_layout_templates', 'is_system')
    op.drop_constraint('uq_report_layout_templates_slug', 'report_layout_templates', type_='unique')
    op.drop_column('report_layout_templates', 'slug')
    op.drop_column('report_layout_templates', 'settings')
    op.drop_column('report_layouts', 'settings')

    op.drop_column('report_layout_template_sections', 'page_break_before')
    op.drop_column('report_layout_template_sections', 'classification_suffix')
    op.drop_column('report_layout_template_sections', 'classification_level')
    _drop_block_columns('report_layout_template_sections')
    _drop_block_columns('report_sections')

    op.drop_index('ix_report_content_items_name', table_name='report_content_items')
    op.drop_table('report_content_items')
