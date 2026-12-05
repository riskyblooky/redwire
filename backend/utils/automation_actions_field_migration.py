"""One-shot backfill for plaintext ``automation_rules.actions`` rows.

Companion to switching ``AutomationRule.actions`` from ``JSON`` to
``EncryptedJSON`` (migration b9e2f7c4a1d6 turns the column into text with
the JSON still readable). Each row still holding plaintext JSON is
Fernet-wrapped once at boot, so the fail-closed decrypt doesn't blank a
rule's actions on first upgrade.

Same rules as ``plugin_settings_field_migration``: raw SQL (bypasses the
column type), values that already decrypt are left alone, and values that
look like Fernet but don't decrypt are skipped rather than double-wrapped.
"""

from __future__ import annotations

import logging

from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from utils.auth_settings_field_migration import _FERNET_PREFIX, _is_decryptable
from utils.vault_crypto import _get_fernet

logger = logging.getLogger(__name__)


async def backfill_legacy_automation_actions(db: AsyncSession) -> dict:
    """Re-encrypt legacy plaintext rows. Commits the caller's session when it re-encrypted anything."""
    stats = {"rows_checked": 0, "already_encrypted": 0, "re_encrypted": 0, "skipped": 0}
    f = _get_fernet()

    result = await db.execute(sa_text("SELECT id, actions FROM automation_rules"))
    for row_id, value in result.fetchall():
        stats["rows_checked"] += 1
        if not value or not isinstance(value, str):
            continue
        if _is_decryptable(f, value):
            stats["already_encrypted"] += 1
            continue
        if value.startswith(_FERNET_PREFIX):
            logger.warning(
                "automation-actions backfill: SKIPPING rule %s — value looks like Fernet but "
                "failed to decrypt (wrong key / restored backup / corruption).", row_id,
            )
            stats["skipped"] += 1
            continue
        await db.execute(
            sa_text("UPDATE automation_rules SET actions = :val WHERE id = :id"),
            {"val": f.encrypt(value.encode("utf-8")).decode("utf-8"), "id": row_id},
        )
        stats["re_encrypted"] += 1

    if stats["re_encrypted"]:
        await db.commit()
    return stats


async def count_legacy_automation_actions_rows(db: AsyncSession) -> int:
    """Rules whose actions don't decrypt under the current key."""
    f = _get_fernet()
    bad = 0
    for (v,) in (await db.execute(sa_text("SELECT actions FROM automation_rules"))).fetchall():
        if v and isinstance(v, str) and not _is_decryptable(f, v):
            bad += 1
    return bad
