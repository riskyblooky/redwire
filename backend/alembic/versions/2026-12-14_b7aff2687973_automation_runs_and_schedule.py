"""automation run history + time-based triggers

Revision ID: b7aff2687973
Revises: aa9acd59714d
Create Date: 2026-12-14

- automation_runs: one row per rule firing (trigger, triggering resource,
  engagement, start / finish, overall status, per-action results JSON).
  rule_id ON DELETE CASCADE; engagement_id ON DELETE SET NULL. The engine
  keeps each rule's newest 200 rows.
- automation_schedule_fires: which (rule, engagement, trigger, occurrence)
  a time-based trigger already fired for, with the date / status it fired
  on (anchor). Both FKs cascade.
- automation_rules.trigger_config: nullable JSON (trigger parameters, e.g.
  {"days": 7} for engagement_ending). Existing rows stay NULL.

New tables and a nullable column only; nothing existing changes. Each step
is skipped when already present, so a partly-applied upgrade can be rerun.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7aff2687973'
down_revision: Union[str, None] = 'aa9acd59714d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    tables = _tables()
    if 'trigger_config' not in _columns('automation_rules'):
        op.add_column('automation_rules', sa.Column('trigger_config', sa.JSON(), nullable=True))

    if 'automation_runs' not in tables:
        op.create_table('automation_runs',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('rule_id', sa.String(), nullable=False),
        sa.Column('trigger_type', sa.String(length=64), nullable=False),
        sa.Column('resource_type', sa.String(length=64), nullable=True),
        sa.Column('resource_id', sa.String(), nullable=True),
        sa.Column('resource_name', sa.String(length=255), nullable=True),
        sa.Column('engagement_id', sa.String(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('action_results', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['engagement_id'], ['engagements.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['rule_id'], ['automation_rules.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_automation_runs_rule_started', 'automation_runs', ['rule_id', 'started_at'], unique=False)

    if 'automation_schedule_fires' not in tables:
        op.create_table('automation_schedule_fires',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('rule_id', sa.String(), nullable=False),
        sa.Column('engagement_id', sa.String(), nullable=False),
        sa.Column('trigger_type', sa.String(length=64), nullable=False),
        sa.Column('occurrence', sa.String(length=64), nullable=False),
        sa.Column('anchor', sa.String(length=64), nullable=False),
        sa.Column('fired_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['engagement_id'], ['engagements.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['rule_id'], ['automation_rules.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('rule_id', 'engagement_id', 'trigger_type', 'occurrence',
                            name='uq_automation_schedule_fire'),
        )
        op.create_index(op.f('ix_automation_schedule_fires_engagement_id'), 'automation_schedule_fires',
                        ['engagement_id'], unique=False)
        op.create_index(op.f('ix_automation_schedule_fires_rule_id'), 'automation_schedule_fires',
                        ['rule_id'], unique=False)


def downgrade() -> None:
    tables = _tables()
    if 'automation_schedule_fires' in tables:
        op.drop_index(op.f('ix_automation_schedule_fires_rule_id'), table_name='automation_schedule_fires')
        op.drop_index(op.f('ix_automation_schedule_fires_engagement_id'), table_name='automation_schedule_fires')
        op.drop_table('automation_schedule_fires')
    if 'automation_runs' in tables:
        op.drop_index('ix_automation_runs_rule_started', table_name='automation_runs')
        op.drop_table('automation_runs')
    if 'trigger_config' in _columns('automation_rules'):
        op.drop_column('automation_rules', 'trigger_config')
