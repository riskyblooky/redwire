"""One-shot data backfills that run at startup, under the cluster startup
lock (utils/cluster), before the app serves traffic.

Each encryption backfill re-encrypts rows written before a column became
encrypted at rest, so the fail-closed decrypt paths never meet legacy
plaintext. All are idempotent: once nothing is pending the count query is the
only cost. A failure is logged and skipped so a stuck object store or one bad table
can't keep the app from booting; the next boot retries.

Run by hand (same idempotency): ``python -m utils.startup_backfills``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Backfill:
    tag: str                 # log prefix
    what: str                # "legacy vault file(s)" etc. for the log line
    origin: str              # why it exists
    load: Callable[[], tuple[Callable, Callable]]  # -> (count(db), run(db))
    before: Optional[Callable[[], Callable]] = None  # optional pre-pass(db)


def _vault_blobs():
    from utils.vault_migration import backfill_legacy_vault_blobs, count_legacy_blobs
    return count_legacy_blobs, backfill_legacy_vault_blobs


def _vault_fields():
    from utils.vault_field_migration import backfill_legacy_vault_fields, count_legacy_field_rows
    return count_legacy_field_rows, backfill_legacy_vault_fields


def _vault_unwrap():
    # Undo double-Fernet wraps from an early dev transient (EncryptedText
    # landed while routers still called encrypt_field) before re-encrypting.
    from utils.vault_field_migration import unwrap_double_encrypted_fields
    return unwrap_double_encrypted_fields


def _totp():
    from utils.totp_field_migration import backfill_legacy_totp_secrets, count_legacy_totp_rows
    return count_legacy_totp_rows, backfill_legacy_totp_secrets


def _auth_settings():
    from utils.auth_settings_field_migration import (
        backfill_legacy_auth_settings, count_legacy_auth_settings_rows)
    return count_legacy_auth_settings_rows, backfill_legacy_auth_settings


def _plugin_settings():
    from utils.plugin_settings_field_migration import (
        backfill_legacy_plugin_settings, count_legacy_plugin_settings_rows)
    return count_legacy_plugin_settings_rows, backfill_legacy_plugin_settings



def _automation_actions():
    from utils.automation_actions_field_migration import (
        backfill_legacy_automation_actions, count_legacy_automation_actions_rows)
    return count_legacy_automation_actions_rows, backfill_legacy_automation_actions


ENCRYPTION_BACKFILLS: tuple[Backfill, ...] = (
    Backfill("vault-encryption", "legacy vault file(s)",
             "GHSA-3r7j-7h5r-gxgx: vault files uploaded before RDW-057 sit plaintext in object storage",
             _vault_blobs),
    Backfill("vault-fields", "row(s) with unencrypted secret columns",
             "GHSA-3r7j-7h5r-gxgx: vault / infra vault / spray secret columns from an early write-path bug",
             _vault_fields, before=_vault_unwrap),
    Backfill("totp-secrets", "user(s) with unencrypted totp_secret",
             "GHSA-rp23-74j3-mqmq: 2FA enrolled before d7e8f9a0b1c2 stored plaintext base32",
             _totp),
    Backfill("auth-settings", "row(s) with unencrypted value",
             "AuthSetting.value -> EncryptedText: LDAP/SMTP passwords and SAML certs were plaintext",
             _auth_settings),
    Backfill("plugin-settings", "row(s) with unencrypted value",
             "PluginSetting.value -> EncryptedText: plugin API keys / passwords were plaintext",
             _plugin_settings),
    Backfill("automation-actions", "rule(s) with unencrypted actions",
             "AutomationRule.actions -> EncryptedJSON: webhook URLs (the receiver's credential) were plaintext",
             _automation_actions),
)


async def run_encryption_backfills(session_factory, steps=ENCRYPTION_BACKFILLS) -> dict[str, object]:
    """Run each pending backfill; returns {tag: stats | None (nothing pending) | "failed"}."""
    results: dict[str, object] = {}
    for step in steps:
        try:
            async with session_factory() as db:
                if step.before is not None:
                    pre = await step.before()(db)
                    if pre.get("unwrapped"):
                        logger.info(f"[{step.tag}] unwrapped {pre['unwrapped']} double-encrypted field(s) "
                                    f"across {pre['rows_checked']} row(s).")
                count, run = step.load()
                pending = await count(db)
                if not pending:
                    results[step.tag] = None
                    continue
                logger.info(f"[{step.tag}] backfilling {pending} {step.what}...")
                stats = await run(db)
                logger.info(f"[{step.tag}] done: " + " ".join(f"{k}={v}" for k, v in stats.items()))
                results[step.tag] = stats
        except Exception as e:
            logger.warning(f"[{step.tag}] WARN: backfill failed: {e}")
            results[step.tag] = "failed"
    return results


def start_background_backfills() -> None:
    """Long, resumable backfills that must not hold up startup."""
    from routers.wordlist import backfill_missing_ntlm_sync
    from utils.tasks import spawn_thread
    # NTLM hashes OpenSSL 3 left empty on older wordlist imports (no-op once
    # done; resumable; one worker runs it via an advisory lock).
    spawn_thread(backfill_missing_ntlm_sync, name="ntlm-backfill")


if __name__ == "__main__":  # pragma: no cover - manual use
    import asyncio

    from database import AsyncSessionLocal

    logging.basicConfig(level=logging.INFO)
    logger.info("results: %s", asyncio.run(run_encryption_backfills(AsyncSessionLocal)))
