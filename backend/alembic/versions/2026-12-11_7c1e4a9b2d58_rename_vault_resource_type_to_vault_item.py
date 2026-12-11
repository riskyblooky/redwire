"""rename the vault resource type 'vault' -> 'vault_item'

Revision ID: 7c1e4a9b2d58
Revises: 6b7afb995a93
Create Date: 2026-12-11

Vault items were "vault" in activity_logs.resource_type and
threads.resource_type but "vault_item" in chain links, action names and the
attack graph. This makes "vault_item" the only stored name:

- activity_logs.resource_type (including deleted-engagement rows that only
  carry origin_engagement_id) and threads.resource_type: 'vault' -> 'vault_item'.
- The old ``resourcetype`` Postgres enum: renamed with the guarded
  ``ALTER TYPE ... RENAME VALUE`` pattern. It was dropped in d3da8ce61975
  (threads.resource_type is a varchar), so this is a no-op unless a database
  still carries it.
- automation_rules.conditions: a ``resource_type`` condition's value
  (single or comma-separated) 'vault' -> 'vault_item'.
- dashboard_widgets.config: a query filter on column ``resource_type``
  (activity_logs / threads tables), same value rewrite.
- attack_graph_layouts.positions: saved node ids 'vault-<id>' ->
  'vault_item-<id>' (graph nodes are now typed vault_item).

Notifications store only a link URL (``?tab=vault`` is a tab name, kept);
activity_pings and version_history never held vault rows.
"""
from __future__ import annotations

import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7c1e4a9b2d58'
down_revision: Union[str, None] = '6b7afb995a93'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD, NEW = "vault", "vault_item"
ENUM_NAME = "resourcetype"


def _enum_values(bind) -> set[str]:
    rows = bind.execute(
        sa.text("SELECT enumlabel FROM pg_enum JOIN pg_type ON pg_enum.enumtypid = pg_type.oid "
                "WHERE pg_type.typname = :name"),
        {"name": ENUM_NAME},
    )
    return {r[0] for r in rows}


def _rename_enum_value(bind, old: str, new: str) -> None:
    """Guarded rename: only when the type exists, holds ``old`` and not ``new``."""
    current = _enum_values(bind)
    if old in current and new not in current:
        # The type name is a fixed identifier; the labels are bound.
        bind.execute(sa.text("ALTER TYPE resourcetype RENAME VALUE :old TO :new"), {"old": old, "new": new})


def _map_csv(value, old: str, new: str):
    """Rewrite ``old`` tokens of a single or comma-separated filter value."""
    if not isinstance(value, str):
        return value
    return ",".join(new if tok.strip().lower() == old else tok for tok in value.split(","))


def _rewrite_filters(node, old: str, new: str) -> bool:
    """Walk a widget config; rewrite each {"column": "resource_type", "value": ...}
    filter in place. True when anything changed."""
    changed = False
    if isinstance(node, dict):
        if node.get("column") == "resource_type" and "value" in node:
            mapped = _map_csv(node["value"], old, new)
            if mapped != node["value"]:
                node["value"] = mapped
                changed = True
        for v in node.values():
            changed |= _rewrite_filters(v, old, new)
    elif isinstance(node, list):
        for v in node:
            changed |= _rewrite_filters(v, old, new)
    return changed


def _load(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return raw


# The JSON columns rewritten here, with their fixed SELECT / UPDATE statements.
_JSON_COLUMNS = {
    "automation_rules.conditions": (
        "SELECT id, conditions FROM automation_rules",
        "UPDATE automation_rules SET conditions = CAST(:val AS json) WHERE id = :id",
    ),
    "dashboard_widgets.config": (
        "SELECT id, config FROM dashboard_widgets",
        "UPDATE dashboard_widgets SET config = CAST(:val AS json) WHERE id = :id",
    ),
    "attack_graph_layouts.positions": (
        "SELECT id, positions FROM attack_graph_layouts",
        "UPDATE attack_graph_layouts SET positions = CAST(:val AS json) WHERE id = :id",
    ),
}


def _rewrite_json_column(bind, column: str, rewrite) -> None:
    """Apply ``rewrite(value) -> new value | None`` to every row of one of
    _JSON_COLUMNS; None leaves the row alone."""
    select_sql, update_sql = _JSON_COLUMNS[column]
    for row_id, raw in bind.execute(sa.text(select_sql)).all():
        value = _load(raw)
        if value is None:
            continue
        new_value = rewrite(value)
        if new_value is not None:
            bind.execute(sa.text(update_sql), {"val": json.dumps(new_value), "id": row_id})


def _conditions(old: str, new: str):
    def rewrite(conds):
        if not isinstance(conds, list):
            return None
        changed = False
        for c in conds:
            if isinstance(c, dict) and c.get("field") == "resource_type":
                mapped = _map_csv(c.get("value"), old, new)
                if mapped != c.get("value"):
                    c["value"] = mapped
                    changed = True
        return conds if changed else None
    return rewrite


def _widget_config(old: str, new: str):
    def rewrite(config):
        return config if _rewrite_filters(config, old, new) else None
    return rewrite


def _positions(old: str, new: str):
    old_prefix, new_prefix = f"{old}-", f"{new}-"

    def rewrite(positions):
        if not isinstance(positions, dict) or not any(
                isinstance(k, str) and k.startswith(old_prefix) for k in positions):
            return None
        return {
            (new_prefix + k[len(old_prefix):] if isinstance(k, str) and k.startswith(old_prefix) else k): v
            for k, v in positions.items()
        }
    return rewrite


def _migrate(old: str, new: str) -> None:
    bind = op.get_bind()
    params = {"old": old, "new": new}
    bind.execute(sa.text("UPDATE activity_logs SET resource_type = :new WHERE resource_type = :old"), params)
    bind.execute(sa.text("UPDATE threads SET resource_type = :new WHERE resource_type = :old"), params)
    _rename_enum_value(bind, old, new)
    _rewrite_json_column(bind, "automation_rules.conditions", _conditions(old, new))
    _rewrite_json_column(bind, "dashboard_widgets.config", _widget_config(old, new))
    _rewrite_json_column(bind, "attack_graph_layouts.positions", _positions(old, new))


def upgrade() -> None:
    _migrate(OLD, NEW)


def downgrade() -> None:
    # Rows written as vault_item after the upgrade go back too: the code
    # before this revision expects "vault" in all of these places.
    _migrate(NEW, OLD)
