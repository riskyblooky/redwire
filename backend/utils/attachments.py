"""Helpers for auto-saving import/upload source files as engagement records.

Scanner and asset imports parse a file and then discard it; these helpers let
those endpoints also retain the original file — scan/asset source files as an
engagement Evidence attachment, and credential-bearing spray logs as an
encrypted Vault file — so the raw input is preserved for the record.

All helpers are best-effort: they never raise into the caller (a retention
failure must not fail the import that already succeeded) and return the new
record id or None.
"""
import asyncio
import uuid
import logging
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from utils import storage_tx

logger = logging.getLogger(__name__)


async def save_bytes_as_evidence(
    db: AsyncSession,
    *,
    engagement_id: str,
    content: bytes,
    original_filename: str,
    user_id: str,
    description: Optional[str] = None,
    include_in_report: bool = False,
) -> Optional[str]:
    """Persist raw bytes as an engagement Evidence attachment. Returns the
    evidence id, or None on failure (never raises). Commits the caller's
    session (rolls it back on failure)."""
    from models.evidence import Evidence
    from utils.uploads import store_upload
    from utils.collaboration import create_activity_log
    try:
        stored = await store_upload(db, content, original_filename, fallback_name="import")
        ev = Evidence(
            engagement_id=engagement_id,
            filename=stored.key,
            original_filename=stored.original_filename,
            file_path=stored.key,
            file_size=stored.size,
            mime_type=stored.content_type,
            description=description,
            include_in_report=include_in_report,
            created_by=user_id,
        )
        db.add(ev)
        await db.commit()
        await db.refresh(ev)
        await create_activity_log(
            db, engagement_id=engagement_id, user_id=user_id,
            action="uploaded_evidence", resource_type="evidence", resource_id=ev.id,
            resource_name=ev.original_filename,
            details=f"Auto-saved import source file as attachment: {ev.original_filename}",
        )
        return ev.id
    except Exception as e:
        logger.warning("Failed to auto-save import file as evidence: %s", e)
        try:
            await db.rollback()
        except Exception:  # silent: rollback after a failure already being handled
            pass
        return None


async def save_bytes_as_vault_file(
    db: AsyncSession,
    *,
    engagement_id: str,
    content: bytes,
    name: str,
    original_filename: str,
    user_id: str,
    description: Optional[str] = None,
) -> Optional[str]:
    """Persist raw bytes as a Fernet-encrypted Vault FILE item (for
    credential-bearing sources like spray logs). Commits the caller's session
    (rolls it back on failure). Returns the vault item id, or
    None on failure (never raises)."""
    from models.vault import VaultItem
    from utils.vault_crypto import encrypt_bytes
    from utils.uploads import sanitize_original_filename
    from utils.collaboration import create_activity_log
    try:
        encrypted = await asyncio.to_thread(encrypt_bytes, content)  # Fernet on a whole file: off the event loop
        storage_key = f"vault/{uuid.uuid4()}.enc"
        await storage_tx.upload(db, encrypted, storage_key, content_type="application/octet-stream")
        item = VaultItem(
            engagement_id=engagement_id,
            name=name,
            item_type="FILE",
            filename=sanitize_original_filename(original_filename, fallback="spray.log"),
            file_path=storage_key,
            description=description,
            encryption_version=1,
            created_by=user_id,
        )
        db.add(item)
        await db.commit()
        await db.refresh(item)
        await create_activity_log(
            db, engagement_id=engagement_id, user_id=user_id,
            action="uploaded_vault_file", resource_type="vault_item", resource_id=item.id,
            resource_name=item.name,
            details=f"Auto-saved spray log to vault (encrypted): {item.filename}",
        )
        return item.id
    except Exception as e:
        logger.warning("Failed to auto-save spray log as vault file: %s", e)
        try:
            await db.rollback()
        except Exception:  # silent: rollback after a failure already being handled
            pass
        return None
