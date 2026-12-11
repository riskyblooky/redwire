"""merge duplicate configurable types

Revision ID: 9e3b5d7f1a24
Revises: 7c1e4a9b2d58
Create Date: 2026-12-11

Older seeding left types in one category that are the same type twice:
- case or separator copies ("EXTERNAL_PENTEST" / "External Pentest",
  "Jumpbox" / "JUMPBOX", "Post Exploitation" / "Post-Exploitation");
- two names for one thing ("External Penetration Test" / "External
  Pentest", finding "Authentication" / "Authentication Failures").

Records match types case- and separator-insensitively, so each pair
claimed the same records and showed twice in every picker. Creating such a
pair is refused since c955fb4; this merges the ones already stored.

1. The named synonyms (SYNONYMS) fold into their winner. Every row whose
   key matches the loser's key goes, so "WEB_APPLICATION" folds along with
   "Web Application".
2. Rows that still share a key (upper case, letters and digits only)
   become one. The kept row is:
   - upper case for infra and intel, because the code writes and filters
     those values in upper case ("ARTICLE", "JUMPBOX");
   - otherwise the spelling with no underscores and not all upper case;
   - ties go to the system type, then the lowest sort order.
   The kept row becomes a system type if any merged row was one, and takes
   the lowest sort order. Clients pointing at a removed type (by id) move
   to the kept one.
3. Records whose value matches a type's key (or a folded synonym's key)
   are rewritten to that type's name, for engagements, findings, finding
   templates, test cases, test case templates, frozen runbook items,
   assets and runbooks. Vault and cleanup records keep their upper-case
   values (the UI compares against them), as do infra and intel (already
   upper case).

Data-only and not reversible: downgrade is a no-op.
"""
from __future__ import annotations

import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9e3b5d7f1a24"
down_revision: Union[str, None] = "7c1e4a9b2d58"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (category, loser, winner)
SYNONYMS = [
    ("engagement", "External Penetration Test", "External Pentest"),
    ("engagement", "Internal Penetration Test", "Internal Pentest"),
    ("engagement", "Mobile Application", "Mobile Application Test"),
    ("engagement", "Web Application", "Web Application Test"),
    ("finding", "Authentication", "Authentication Failures"),
    ("finding", "Authorization", "Broken Access Control"),
    ("finding", "Configuration", "Security Misconfiguration"),
    ("finding", "Cryptography", "Cryptographic Failures"),
    ("finding", "Network", "Network Security"),
    ("testcase", "Post Exploitation", "Post-Exploitation"),
    ("testcase", "Recon", "Reconnaissance"),
]

UPPER_CASE_CATEGORIES = {"infra", "intel"}

# category -> (table, column) pairs whose values are rewritten to type names.
RECORD_COLUMNS = {
    "engagement": [("engagements", "engagement_type")],
    "finding": [("findings", "category"), ("finding_templates", "category")],
    "testcase": [("testcases", "category"), ("testcase_templates", "category"),
                 ("runbook_items", "frozen_category")],
    "asset": [("assets", "asset_type")],
    "runbook": [("runbooks", "runbook_type")],
}


def _key(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", name or "").upper()


def _rows(conn, category):
    return [dict(r._mapping) for r in conn.execute(sa.text(
        "SELECT id, name, is_system, sort_order FROM configurable_types WHERE category = :c"
    ), {"c": category})]


def _fold(conn, keep, losers):
    """Remove ``losers`` into ``keep``: clients repointed, system flag and
    lowest sort order carried over."""
    if not losers:
        return
    is_system = keep["is_system"] or any(l["is_system"] for l in losers)
    sort_order = min([keep["sort_order"] or 0] + [l["sort_order"] or 0 for l in losers])
    for l in losers:
        conn.execute(sa.text("UPDATE clients SET client_type_id = :k WHERE client_type_id = :l"),
                     {"k": keep["id"], "l": l["id"]})
        conn.execute(sa.text("DELETE FROM configurable_types WHERE id = :l"), {"l": l["id"]})
    conn.execute(sa.text("UPDATE configurable_types SET is_system = :s, sort_order = :o WHERE id = :k"),
                 {"s": is_system, "o": sort_order, "k": keep["id"]})


def _preference(category):
    def rank(r):
        name = r["name"]
        if category in UPPER_CASE_CATEGORIES:
            shape = 0 if name == name.upper() else 1
        else:
            shape = 0 if (name != name.upper() and "_" not in name) else 1
        return (shape, 0 if r["is_system"] else 1, r["sort_order"] or 0, name)
    return rank


def upgrade() -> None:
    conn = op.get_bind()
    categories = [r[0] for r in conn.execute(sa.text("SELECT DISTINCT category FROM configurable_types"))]
    aliases: dict[str, dict[str, str]] = {}  # category -> {loser key: winner name}

    # 1. Named synonyms.
    for category, loser, winner in SYNONYMS:
        rows = _rows(conn, category)
        lk = _key(loser)
        losing = [r for r in rows if _key(r["name"]) == lk]
        if not losing:
            continue
        aliases.setdefault(category, {})[lk] = winner
        keep = next((r for r in rows if r["name"] == winner), None)
        if keep is None:
            # No winner row yet: the best loser becomes it.
            keep = sorted(losing, key=_preference(category))[0]
            conn.execute(sa.text("UPDATE configurable_types SET name = :n WHERE id = :i"),
                         {"n": winner, "i": keep["id"]})
        # The winner can share the loser's key ("Post-Exploitation" /
        # "Post Exploitation"): it is kept, never folded into itself.
        _fold(conn, keep, [r for r in losing if r["id"] != keep["id"]])

    # 2. Same key, different spelling.
    for category in categories:
        groups: dict[str, list] = {}
        for r in _rows(conn, category):
            groups.setdefault(_key(r["name"]), []).append(r)
        for rows in groups.values():
            if len(rows) > 1:
                ordered = sorted(rows, key=_preference(category))
                _fold(conn, ordered[0], ordered[1:])

    # 3. Records follow the type names.
    for category, columns in RECORD_COLUMNS.items():
        names = {_key(r["name"]): r["name"] for r in _rows(conn, category)}
        for k, winner in aliases.get(category, {}).items():
            names.setdefault(k, winner)
        for table, column in columns:
            t = sa.table(table, sa.column(column))
            col = t.c[column]
            values = [r[0] for r in conn.execute(sa.select(col).where(col.isnot(None)).distinct())]
            for old in values:
                new = names.get(_key(old))
                if new and new != old:
                    conn.execute(sa.update(t).where(col == old).values({column: new}))


def downgrade() -> None:
    # Merged rows and rewritten values can't be told apart afterwards.
    pass
