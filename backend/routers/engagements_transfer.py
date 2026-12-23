"""
Engagement Export / Import
--------------------------
GET  /engagements/{id}/export  →  ZIP download
POST /engagements/import       →  ZIP upload → new engagement
"""
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Header, UploadFile, File, Form, status
from auth.rbac import permission_denied
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from database import get_db
from auth.dependencies import get_current_user
from auth.permissions import has_global_permission, has_global_permission_or_auditor
from models.permission import Permission
from models.user import User
from utils.storage import storage_service
from utils.automation_secrets import has_webhook_secrets
from utils.uploads import read_upload_capped, content_disposition_attachment, safe_content_type, sanitize_original_filename, IMPORT_MAX_ARCHIVE_BYTES
# Note: vault secret columns are encrypted at rest via the EncryptedText
# column type — reads come back as plaintext, writes encrypt on bind.
# Export and import paths therefore pass plain str values; no per-call
# encrypt_field / decrypt_field wrapping required.

import hashlib
import io
import json
import logging
import os
import uuid
import zipfile
from datetime import datetime
from typing import Optional

import pyzipper

logger = logging.getLogger(__name__)

from schemas.engagement_transfer import ExportPreview, ImportPreview, ImportResult
from utils.reports.blocks import sections as block_sections

router = APIRouter(prefix="/engagements", tags=["engagements"])


# GHSA-f826-6226-4rfw: bound the receive side and reject zip bombs by
# compression ratio. The archive byte cap protects memory/network budget
# on ingest; the ratio cap is the actual bomb detector (legitimate JSON
# exports rarely top 30:1, zip bombs hit 1000:1+). Both are env-tunable;
# the byte cap is declared in utils/uploads with the other upload caps.
IMPORT_MAX_COMPRESSION_RATIO = int(
    os.getenv("ENGAGEMENT_IMPORT_MAX_COMPRESSION_RATIO", "100")
)

# Optional AES-encrypted-archive support (GHSA-3r7j-7h5r-gxgx follow-up).
# When the operator supplies a passphrase via the X-Export-Passphrase
# header on export — or X-Import-Passphrase on import / import preview —
# the archive is wrapped in pyzipper's AES-256 (WinZip AES extension).
# Server never persists the passphrase; it is a one-shot wrap.
MIN_EXPORT_PASSPHRASE_LEN = 16

# GHSA-vwgf-r8qp-8gwr (CWE-353): manifest content-hash bound to every
# archive member. Version 1.2 exports carry a SHA-256 per file plus a
# root digest over the sorted map; import verifies every entry and
# rejects any mismatch. Legacy 1.0/1.1 archives have no digest — imports
# refuse them by default so a forged v1.1-labelled archive can't
# downgrade past the check. Operators with pre-1.2 archives that
# genuinely need re-importing can set the env var below to False for
# one-shot use.
# 1.3: every model column is exported (field lists derived from the models),
# plus engagement tags/phases/skills, ATT&CK links, vault-asset and chain
# links, and finding reviews. Older archives still import.
MANIFEST_VERSION = "1.3"
IMPORT_REQUIRE_DIGEST = os.getenv(
    "ENGAGEMENT_IMPORT_REQUIRE_DIGEST", "true"
).lower() not in ("false", "0", "no")


def _validate_passphrase(passphrase: Optional[str], *, kind: str) -> Optional[str]:
    """Length-validate a passphrase coming off an export/import header.

    Returns the passphrase verbatim when non-empty, ``None`` when absent.
    Refuses too-short input up front rather than producing an archive
    that nobody can decrypt later, or accepting one with weak protection.
    """
    if not passphrase:
        return None
    if len(passphrase) < MIN_EXPORT_PASSPHRASE_LEN:
        raise HTTPException(
            status_code=400,
            detail=(
                f"{kind.capitalize()} passphrase must be at least "
                f"{MIN_EXPORT_PASSPHRASE_LEN} characters."
            ),
        )
    return passphrase


def _zip_is_aes_encrypted(zf: zipfile.ZipFile) -> bool:
    """True when any central-directory entry has the encrypted flag set.

    We only ever produce all-or-nothing archives (every entry encrypted
    or none), but scanning the whole central directory keeps us honest
    against hand-crafted hybrid archives an attacker might upload — any
    hint of encryption demands the passphrase path.
    """
    for info in zf.infolist():
        if info.flag_bits & 0x1:
            return True
    return False


def _open_engagement_archive(content: bytes, passphrase: Optional[str]) -> zipfile.ZipFile:
    """Return a read-ready ZipFile (or pyzipper AESZipFile) for the
    uploaded engagement archive bytes. Caller uses the result
    transparently — both expose ``namelist`` / ``read`` / ``infolist``.

    Raises HTTPException(400) on:
      - malformed ZIP container
      - encrypted archive with no passphrase supplied
      - encrypted archive with the wrong passphrase
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Invalid ZIP file")
    if not _zip_is_aes_encrypted(zf):
        return zf
    zf.close()
    if not passphrase:
        raise HTTPException(
            status_code=400,
            detail="Archive is encrypted — supply the import passphrase to decrypt.",
        )
    azf = pyzipper.AESZipFile(io.BytesIO(content))
    azf.setpassword(passphrase.encode("utf-8"))
    # Probe the smallest non-empty entry so a wrong passphrase fails
    # here with a clear 400 instead of mid-import.
    try:
        for info in azf.infolist():
            if info.file_size > 0:
                # Streamed read via the safe helper — a wrong passphrase
                # raises on the first inflater chunk (bytes needed for
                # decryption verification), same effect as read() but
                # bounded by the per-member cap. See _read_member_safely.
                _read_member_safely(azf, info.filename)
                break
    except RuntimeError as exc:
        azf.close()
        raise HTTPException(
            status_code=400,
            detail="Could not decrypt archive — check the import passphrase.",
        ) from exc
    return azf


def _read_member_safely(
    zf: zipfile.ZipFile, name: str, max_bytes: int = IMPORT_MAX_ARCHIVE_BYTES
) -> bytes:
    """Read a zip archive member with a hard per-member byte ceiling.

    GHSA-f826-6226-4rfw follow-up. The primary bomb guard
    (``_reject_zip_bomb``) computes ``file_size / compress_size`` from
    the central-directory metadata; a hand-crafted archive that
    under-declares ``file_size`` can slip past the ratio cap while
    still decompressing to gigabytes. This helper decompresses through
    ``zf.open(name)`` (streams from the inflater rather than trusting
    the declared size), tracks the running total, and raises 400 the
    moment we cross ``max_bytes``. Same behaviour for pyzipper's
    ``AESZipFile`` — its ``.open()`` returns a compatible stream.

    ``max_bytes`` defaults to ``IMPORT_MAX_ARCHIVE_BYTES`` — no single
    member can legitimately exceed the whole archive we agreed to
    accept.
    """
    buf = io.BytesIO()
    for chunk in _iter_member_safely(zf, name, max_bytes):
        buf.write(chunk)
    return buf.getvalue()


def _iter_member_safely(zf: zipfile.ZipFile, name: str, max_bytes: int = IMPORT_MAX_ARCHIVE_BYTES):
    """The chunks of ``_read_member_safely``, with the same cap, for callers
    that don't need the whole member in memory (the digest check)."""
    total = 0
    # 64 KiB chunks — inflater efficiency without unbounded RAM growth
    # for pathological input.
    with zf.open(name) as fp:
        while True:
            chunk = fp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                logger.warning(
                    "Engagement import: member %r exceeded per-member cap "
                    "(read %d bytes, cap %d) — refusing.",
                    name, total, max_bytes,
                )
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Archive member '{name}' exceeds the per-member "
                        f"size cap ({max_bytes} bytes). Refusing — possible "
                        f"zip bomb."
                    ),
                )
            yield chunk


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _compute_root_digest(digests: dict[str, str]) -> str:
    """SHA-256 over the sorted ``name\\thex\\n`` lines of the per-file
    digest map. Deterministic — sorting the map means two archives with
    the same content but different member-write order produce the same
    root digest. This is what the manifest's ``root_digest`` field
    carries and what the preview modal displays to the operator for
    out-of-band verification.
    """
    payload = "".join(f"{name}\t{digest}\n" for name, digest in sorted(digests.items()))
    return _sha256_hex(payload.encode("utf-8"))


def _verify_archive_digests(zf: zipfile.ZipFile, manifest: dict) -> None:
    """GHSA-vwgf-r8qp-8gwr: recompute the SHA-256 of every archive
    member listed in the manifest's ``digests`` map and refuse the
    import if any digest is missing, unexpected, or mismatches the
    stored value. Also refuses when the manifest has no ``digests``
    field at all (legacy pre-1.2 archive) unless the operator has
    opted into legacy behaviour via ``ENGAGEMENT_IMPORT_REQUIRE_DIGEST=false``.

    The check is bind-to-content, not bind-to-metadata: we read each
    member out of the ZIP and hash the bytes rather than trusting
    ``ZipInfo.CRC``. A hand-crafted archive that ships a valid digest
    map alongside tampered content still gets caught because the
    recomputed hash won't match.
    """
    digests = manifest.get("digests")
    # Strict shape validation: every key a non-empty str, every value a
    # 64-char lower-hex digest. An attacker who ships a valid-looking
    # manifest with bogus digest shapes (list values, uppercase hex,
    # truncated hashes) shouldn't drop through with a confusing
    # mismatch error; refuse the archive outright.
    if isinstance(digests, dict):
        for name, digest in digests.items():
            if not isinstance(name, str) or not name:
                raise HTTPException(
                    status_code=400,
                    detail="Archive manifest.digests contains a non-string key.",
                )
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or not all(c in "0123456789abcdef" for c in digest)
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Archive manifest.digests['{name}'] is not a valid "
                        "64-char lower-hex SHA-256 digest."
                    ),
                )
    if not isinstance(digests, dict) or not digests:
        if IMPORT_REQUIRE_DIGEST:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Archive is missing manifest.digests (pre-1.2 export). "
                    "Refusing import — set ENGAGEMENT_IMPORT_REQUIRE_DIGEST=false "
                    "on the backend to accept legacy archives, or re-export "
                    "the source engagement from a current RedWire instance."
                ),
            )
        logger.warning(
            "Engagement import: archive %s carries no digest map (version=%s). "
            "Integrity check skipped per ENGAGEMENT_IMPORT_REQUIRE_DIGEST=false.",
            manifest.get("engagement_name"), manifest.get("version"),
        )
        return

    # Every named member must exist. Extras are permitted (they're
    # ignored on import anyway) but every declared digest MUST resolve
    # to a present-and-matching file. This ordering is the important
    # one — a tampered archive that adds extras alongside a valid
    # digest map is caught by the size/ratio caps and by the fact
    # that the extras don't participate in the import.
    namelist = set(zf.namelist())
    for name, expected in digests.items():
        if name not in namelist:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Archive integrity check failed: manifest lists "
                    f"'{name}' but the file is missing from the archive."
                ),
            )
        # Hashed as it inflates: the import reads the member again when it
        # needs it, rather than holding every inflated member in memory.
        h = hashlib.sha256()
        for chunk in _iter_member_safely(zf, name):
            h.update(chunk)
        actual = h.hexdigest()
        if not isinstance(expected, str) or actual != expected:
            logger.warning(
                "Engagement import: digest mismatch on %r (expected=%s actual=%s)",
                name, expected, actual,
            )
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Archive integrity check failed: '{name}' does not "
                    f"match the digest recorded in the manifest. The archive "
                    f"has been tampered with, corrupted in transit, or is "
                    f"not a genuine RedWire export."
                ),
            )

    # Also verify the root digest — the digest map itself could have
    # been tampered with by an attacker who recomputed the per-file
    # entries. The root is a self-check that pins the map's shape,
    # not just the values.
    expected_root = manifest.get("root_digest")
    computed_root = _compute_root_digest(digests)
    if expected_root and expected_root != computed_root:
        raise HTTPException(
            status_code=400,
            detail=(
                "Archive integrity check failed: manifest root_digest does "
                "not match the recomputed digest of the digest map. Refusing."
            ),
        )


def _reject_zip_bomb(zf: zipfile.ZipFile) -> None:
    """Walk the archive's central directory and refuse members whose
    declared compression ratio looks like a zip bomb. Cheap — central
    directory only, no inflate runs here.
    """
    for info in zf.infolist():
        if info.compress_size == 0:
            # Directory entries or zero-byte members. Skip.
            continue
        ratio = info.file_size / info.compress_size
        if ratio > IMPORT_MAX_COMPRESSION_RATIO:
            logger.warning(
                "Refused engagement-import archive: member %r ratio %.0f:1 > %d:1 cap",
                info.filename, ratio, IMPORT_MAX_COMPRESSION_RATIO,
            )
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Archive member '{info.filename}' has a suspicious "
                    f"compression ratio of {ratio:.0f}:1 (limit "
                    f"{IMPORT_MAX_COMPRESSION_RATIO}:1). Refusing as a potential "
                    "zip bomb."
                ),
            )

# ── helpers ──────────────────────────────────────────────────────────────

def _dt(v):
    """Serialize datetime → ISO string or None."""
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _import_anchor(th: dict, resource_type: str) -> dict:
    """Thread anchor columns from an archive row, validated: kept only when the
    field is annotatable for the resource type and the quote is a string; the
    rest is clamped to the column sizes. Anything else imports as a plain
    (unanchored) thread rather than failing the whole archive."""
    from routers.discussions import _ANCHOR_FIELDS
    field, quote = th.get("anchor_field"), th.get("anchor_quote")
    if (not isinstance(field, str) or not isinstance(quote, str)
            or field not in _ANCHOR_FIELDS.get(resource_type, ())):
        return {}

    def _ctx(v):
        return v[:128] if isinstance(v, str) else None

    occ = th.get("anchor_occurrence")
    status = th.get("anchor_status")
    return {
        "anchor_field": field,
        "anchor_quote": quote[:2048],  # ThreadAnchor.quote max_length
        "anchor_prefix": _ctx(th.get("anchor_prefix")),
        "anchor_suffix": _ctx(th.get("anchor_suffix")),
        "anchor_occurrence": occ if isinstance(occ, int) and not isinstance(occ, bool) and 0 <= occ < 10000 else 0,
        "anchor_status": status if status in ("active", "orphaned") else "active",
    }


def _has_plaintext_secrets(vault_items, campaigns, spray_results, rules=()) -> bool:
    """Whether an export carries decrypted secrets (drives the warning
    banner, the manifest flag and the export dialog's acknowledgement)."""
    return (
        any(vi.username or vi.password or vi.note or vi.file_path for vi in vault_items)
        or any(c.password_used for c in campaigns)
        or bool(spray_results)  # usernames always, passwords usually
        or any(has_webhook_secrets(r.actions) for r in rules)  # webhook URLs
    )


def _too_big_detail(size: int, what: str) -> str:
    mb = lambda n: f"{n / (1024 * 1024):.0f} MB"  # noqa: E731
    return (
        f"This engagement's {what} ({mb(size)}) exceeds the {mb(IMPORT_MAX_ARCHIVE_BYTES)} import "
        "limit, so the export could not be imported back. Raise "
        "ENGAGEMENT_IMPORT_MAX_ARCHIVE_BYTES on both instances, or remove large evidence first."
    )


def _cols(model, *exclude: str) -> list[str]:
    """Every column of ``model`` except ``exclude``. Export lists are derived
    from the models so a new column travels by default; hand-kept lists
    drifted and silently dropped markings, scoring, custom fields etc."""
    return [c.key for c in model.__table__.columns if c.key not in exclude]


def _row_dict(obj, fields: list[str]) -> dict:
    """Extract selected columns from an ORM object."""
    d = {}
    for f in fields:
        v = getattr(obj, f, None)
        if isinstance(v, datetime):
            v = v.isoformat()
        elif hasattr(v, 'value'):  # Enum
            v = v.value
        d[f] = v
    return d

# Never taken from an archive row: identity, ownership and timestamps the
# import sets itself. Foreign-key columns are skipped too (see below).
_NEVER_FROM_ARCHIVE = frozenset({"id", "engagement_id", "created_by", "updated_by", "updated_at"})
# Attack-graph node id prefixes ("testcase-<uuid>") remapped on import.
_GRAPH_NODE_PREFIXES = frozenset({"testcase", "finding", "asset", "cleanup", "vault_item", "attacker"})
# Archives from before the vault_item rename carry "vault-<uuid>" node ids.
_LEGACY_GRAPH_PREFIXES = {"vault": "vault_item"}
_SKIP = object()


def _coerce_column(col, v, parse_dt):
    """An archive value checked against the column's type, or _SKIP (the
    column default applies). The archive is untrusted: a wrong type must not
    reach the database, where it would fail the whole import."""
    import sqlalchemy as sa
    from utils.encrypted_types import EncryptedJSON, EncryptedText
    if v is None:
        return None if col.nullable else _SKIP
    t = col.type
    if isinstance(t, sa.DateTime):
        d = parse_dt(v)
        return d if d is not None else (None if col.nullable else _SKIP)
    if isinstance(t, sa.Enum):  # before String: Enum subclasses it
        if isinstance(v, str):
            for cand in (v, v.upper()):
                if cand in t.enums:
                    return cand
        return _SKIP
    if isinstance(t, sa.Boolean):
        return v if isinstance(v, bool) else _SKIP
    if isinstance(t, sa.Integer):
        return v if isinstance(v, int) and not isinstance(v, bool) else _SKIP
    if isinstance(t, sa.Float):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else _SKIP
    if isinstance(t, sa.JSON):
        return v if isinstance(v, (dict, list)) else _SKIP
    if isinstance(t, EncryptedJSON):  # before EncryptedText: it subclasses it
        return v if isinstance(v, (dict, list)) else _SKIP
    if isinstance(t, (sa.String, EncryptedText)):
        if not isinstance(v, str):
            return _SKIP
        n = getattr(t, "length", None)
        return v[:n] if n else v
    return _SKIP


def _plain_fields(model, row, parse_dt, handled=()) -> dict:
    """The archive row's ordinary columns for ``model``: every column except
    _NEVER_FROM_ARCHIVE, foreign keys (remapped by the caller, never copied)
    and ``handled`` (set explicitly by the caller). Derived from the model so
    new columns round-trip without editing this file."""
    if not isinstance(row, dict):
        return {}
    out = {}
    for col in model.__table__.columns:
        k = col.key
        if k in _NEVER_FROM_ARCHIVE or k in handled or col.foreign_keys or k not in row:
            continue
        v = _coerce_column(col, row[k], parse_dt)
        if v is not _SKIP:
            out[k] = v
    return out


def _import_approvals(raw, mapped_user) -> Optional[list]:
    """A final's approvals snapshot from an archive: names kept, reviewer ids
    remapped to a mapped local user (else None)."""
    if not isinstance(raw, list):
        return None
    out = []
    for a in raw:
        if isinstance(a, dict):
            out.append({"reviewer_id": mapped_user(a.get("reviewer_id")),
                        "name": str(a.get("name") or "")[:255], "at": a.get("at") if isinstance(a.get("at"), str) else None})
    return out


def _import_layout_settings(raw) -> Optional[dict]:
    """A layout's settings from an archive, if they validate (else none)."""
    if not isinstance(raw, dict):
        return None
    from schemas.report_layout import LayoutSettings
    try:
        return LayoutSettings.model_validate(raw).model_dump()
    except ValueError:
        logger.warning("engagement-import: report layout settings dropped (invalid)")
        return None


async def _import_layout_sections(raw_sections, plain, local_id) -> list[dict]:
    """An archive layout's sections as blocks, ready to store
    (utils/reports/blocks/sections.py). An archive from before blocks has
    no block_type anywhere: it is expanded exactly as the migration expanded
    stored layouts. A block of a kind this version doesn't know is left out;
    options that don't validate are dropped (the block's defaults apply), so
    one bad value never refuses the archive. A library link is kept when the
    item exists here, otherwise the section prints the item's text copied
    into the archive."""
    from models.report_content_item import ReportContentItem
    from models.report_layout import ReportSection
    from utils.reports import blocks as report_blocks

    raw = []
    for sec in (raw_sections or []):
        if not isinstance(sec, dict):
            continue
        d = plain(ReportSection, sec, handled={"title", "block_type", "options"})
        d["id"] = sec.get("id") if isinstance(sec.get("id"), str) else None
        d["title"] = sec.get("title") if isinstance(sec.get("title"), str) else ""
        if not isinstance(d.get("sort_order"), int):
            d["sort_order"] = 0
        bt = sec.get("block_type")
        if bt is not None:
            if not isinstance(bt, str) or report_blocks.get(bt) is None:
                logger.warning("engagement-import: report section %r has unknown block_type=%r; left out",
                               d["id"], bt)
                continue
            d["block_type"] = bt
            opts = sec.get("options")
            try:
                report_blocks.validate_options(bt, opts)
                d["options"] = opts
            except report_blocks.BlockOptionsError as exc:
                logger.warning("engagement-import: report section %r options dropped: %s", d["id"], exc)
                d["options"] = None
        ref = sec.get("content_ref_id")
        if isinstance(ref, str) and ref and (bt or "text") == "text":
            if await local_id(ReportContentItem, ref):
                d["content_ref_id"] = ref
            else:
                snap = sec.get("content_ref") if isinstance(sec.get("content_ref"), dict) else {}
                if isinstance(snap.get("content"), str):
                    d["content"] = snap["content"]
        raw.append(d)
    try:
        return block_sections.normalise(raw)
    except report_blocks.BlockOptionsError as exc:       # not expected after the checks above
        logger.warning("engagement-import: report layout sections refused (%s); imported without options", exc)
        for d in raw:
            d["options"] = None
        return block_sections.normalise(raw)


# ═════════════════════════════════════════════════════════════════════════
#  EXPORT
# ═════════════════════════════════════════════════════════════════════════

async def _require_export(current_user: User, engagement_id: str, db: AsyncSession) -> None:
    """Exporting needs the global export_engagement permission (admins hold
    it; no default group does) and every view permission on the engagement,
    since the archive is all of it, vault plaintexts included: export must
    not be a way around vault_view or finding_view. Team leads pass the
    second half by role. export_engagement is a write, so read-only admins
    don't export (GHSA-3r7j-7h5r-gxgx follow-up: a freestanding offline
    copy with plaintexts is more than "read-only" implies)."""
    from models.permission import ENGAGEMENT_PERMISSIONS
    from auth.rbac import engagement_permissions, is_read_permission
    if not await has_global_permission(current_user, Permission.EXPORT_ENGAGEMENT, db):
        raise permission_denied(Permission.EXPORT_ENGAGEMENT, "export an engagement")
    held = await engagement_permissions(current_user, engagement_id, db)
    missing = sorted(p.value for p in ENGAGEMENT_PERMISSIONS if is_read_permission(p) and p.value not in held)
    if missing:
        raise HTTPException(status_code=403, detail=f"Exporting an engagement needs every view permission on it; missing: {', '.join(missing)}")


@router.get("/{engagement_id}/export/preview", response_model=ExportPreview)
async def export_engagement_preview(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cheap probe used by the export modal to decide whether to surface
    the plaintext-secret warning + acknowledgement before triggering the
    real export. Returns the same flag the manifest will carry so the UI
    and the archive can't disagree.

    Gated by _require_export (export_engagement plus every view
    permission on the engagement).
    """
    await _require_export(current_user, engagement_id, db)

    from models.engagement import Engagement
    from models.vault import VaultItem

    eng_res = await db.execute(select(Engagement.id).where(Engagement.id == engagement_id))
    if eng_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Engagement not found")

    from models.spray import SprayCampaign, SprayResult
    vi_res = await db.execute(
        select(VaultItem).where(VaultItem.engagement_id == engagement_id)
    )
    vault_items = vi_res.scalars().all()
    campaigns = (await db.execute(select(SprayCampaign).where(
        SprayCampaign.engagement_id == engagement_id))).scalars().all()
    spray_results = (await db.execute(select(SprayResult).where(
        SprayResult.campaign_id.in_([c.id for c in campaigns])))).scalars().all() if campaigns else []
    from models.automation import AutomationRule
    rules = (await db.execute(select(AutomationRule).where(
        AutomationRule.engagement_id == engagement_id))).scalars().all()
    contains = _has_plaintext_secrets(vault_items, campaigns, spray_results, rules)
    return {
        "vault_item_count": len(vault_items),
        "webhook_rule_count": sum(1 for r in rules if has_webhook_secrets(r.actions)),
        "contains_plaintext_secrets": contains,
    }


@router.get("/{engagement_id}/export", response_class=StreamingResponse,
            responses={200: {"content": {"application/zip": {}}, "description": "The engagement archive"}})
async def export_engagement(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_export_passphrase: Optional[str] = Header(default=None, alias="X-Export-Passphrase"),
):
    """Export an engagement as a ZIP archive with all data and attachments.

    When ``X-Export-Passphrase`` is supplied the resulting archive is
    AES-256 encrypted via pyzipper (WinZip AES extension). The server
    never persists the passphrase; the operator hands it off out-of-band.
    Filename gains a ``.enc.zip`` suffix as a UX cue and so the import
    flow has a hint to prompt for a passphrase before upload.

    Gated by _require_export, as the preview is.
    """
    await _require_export(current_user, engagement_id, db)

    passphrase = _validate_passphrase(x_export_passphrase, kind="export")

    # ── load engagement ──────────────────────────────────────────────
    from models.engagement import Engagement
    result = await db.execute(select(Engagement).where(Engagement.id == engagement_id))
    eng = result.scalar_one_or_none()
    if not eng:
        raise HTTPException(status_code=404, detail="Engagement not found")

    data: dict = {"engagement": _row_dict(eng, _cols(Engagement))}

    # ── Collect user IDs for username resolution ─────────────────────
    user_ids_set: set[str] = set()
    def _collect_user_ids(obj, *fields):
        for f in fields:
            uid = getattr(obj, f, None)
            if uid:
                user_ids_set.add(uid)

    # ── findings ─────────────────────────────────────────────────────
    from models.finding import Finding, Tag
    res = await db.execute(
        select(Finding)
        .options(selectinload(Finding.tags), selectinload(Finding.assets), selectinload(Finding.testcases))
        .where(Finding.engagement_id == engagement_id)
    )
    findings = res.scalars().all()
    data["findings"] = [_row_dict(f, _cols(Finding)) for f in findings]
    for f in findings:
        _collect_user_ids(f, "created_by", "updated_by")

    # Finding → Asset M2M (with remediation data)
    from models.associations import FindingAsset
    fa_res = await db.execute(
        select(FindingAsset).where(
            FindingAsset.finding_id.in_([f.id for f in findings]) if findings else False
        )
    )
    fa_rows = fa_res.scalars().all() if findings else []
    data["finding_assets"] = [_row_dict(r, _cols(FindingAsset)) for r in fa_rows]
    for r in fa_rows:
        _collect_user_ids(r, "remediated_by")

    # Finding → TestCase M2M
    from models.associations import FindingTestCase
    ft_res = await db.execute(
        select(FindingTestCase).where(
            FindingTestCase.finding_id.in_([f.id for f in findings]) if findings else False
        )
    )
    ft_rows = ft_res.scalars().all() if findings else []
    data["finding_testcases"] = [
        _row_dict(r, ["finding_id", "testcase_id"]) for r in ft_rows
    ]

    # ── tags (only those used by this engagement's entities) ─────────
    tag_ids_set: set[str] = set()
    for f in findings:
        for t in f.tags:
            tag_ids_set.add(t.id)

    # Also collect from testcases later — we'll gather during testcase export
    # For now, collect finding tags
    from models.associations import FindingTag
    ft_tag_res = await db.execute(
        select(FindingTag).where(
            FindingTag.finding_id.in_([f.id for f in findings]) if findings else False
        )
    )
    data["finding_tags"] = [
        _row_dict(r, ["finding_id", "tag_id"]) for r in (ft_tag_res.scalars().all() if findings else [])
    ]

    # ── assets ───────────────────────────────────────────────────────
    from models.asset import Asset
    from models.asset_port import AssetPort
    a_res = await db.execute(select(Asset).where(Asset.engagement_id == engagement_id))
    assets = a_res.scalars().all()
    data["assets"] = [_row_dict(a, _cols(Asset)) for a in assets]
    for a in assets:
        _collect_user_ids(a, "created_by", "updated_by")

    # Ports
    p_res = await db.execute(
        select(AssetPort).where(
            AssetPort.asset_id.in_([a.id for a in assets]) if assets else False
        )
    )
    ports = p_res.scalars().all() if assets else []
    data["asset_ports"] = [_row_dict(p, _cols(AssetPort)) for p in ports]

    # ── testcases ────────────────────────────────────────────────────
    from models.testcase import TestCase
    tc_res = await db.execute(
        select(TestCase).options(selectinload(TestCase.tags))
        .where(TestCase.engagement_id == engagement_id)
    )
    testcases = tc_res.scalars().all()
    data["testcases"] = [_row_dict(tc, _cols(TestCase)) for tc in testcases]
    for tc in testcases:
        _collect_user_ids(tc, "created_by", "updated_by")

    # Testcase tags
    for tc in testcases:
        for t in tc.tags:
            tag_ids_set.add(t.id)

    from models.associations import TestCaseTag
    tct_res = await db.execute(
        select(TestCaseTag).where(
            TestCaseTag.testcase_id.in_([tc.id for tc in testcases]) if testcases else False
        )
    )
    data["testcase_tags"] = [
        _row_dict(r, ["testcase_id", "tag_id"]) for r in (tct_res.scalars().all() if testcases else [])
    ]

    # Testcase → Asset M2M
    from models.associations import TestCaseAsset
    tca_res = await db.execute(
        select(TestCaseAsset).where(
            TestCaseAsset.testcase_id.in_([tc.id for tc in testcases]) if testcases else False
        )
    )
    data["testcase_assets"] = [
        _row_dict(r, _cols(TestCaseAsset)) for r in (tca_res.scalars().all() if testcases else [])
    ]

    # ATT&CK technique links (technique ids are global MITRE ids).
    from models.associations import FindingAttackTechnique, TestCaseAttackTechnique
    data["finding_attack_techniques"] = [
        _row_dict(r, _cols(FindingAttackTechnique)) for r in ((await db.execute(
            select(FindingAttackTechnique).where(FindingAttackTechnique.finding_id.in_([f.id for f in findings]))
        )).scalars().all() if findings else [])
    ]
    data["testcase_attack_techniques"] = [
        _row_dict(r, _cols(TestCaseAttackTechnique)) for r in ((await db.execute(
            select(TestCaseAttackTechnique).where(TestCaseAttackTechnique.testcase_id.in_([tc.id for tc in testcases]))
        )).scalars().all() if testcases else [])
    ]

    # Engagement tags, phases, required skills.
    from models.associations import EngagementTag
    from models.engagement_phase import EngagementPhase
    from models.skill import EngagementSkill
    eng_tag_rows = (await db.execute(
        select(EngagementTag).where(EngagementTag.engagement_id == engagement_id))).scalars().all()
    data["engagement_tags"] = [_row_dict(r, _cols(EngagementTag)) for r in eng_tag_rows]
    tag_ids_set.update(r.tag_id for r in eng_tag_rows)
    data["engagement_phases"] = [_row_dict(r, _cols(EngagementPhase)) for r in (await db.execute(
        select(EngagementPhase).where(EngagementPhase.engagement_id == engagement_id))).scalars().all()]
    data["engagement_skills"] = [_row_dict(r, _cols(EngagementSkill)) for r in (await db.execute(
        select(EngagementSkill).where(EngagementSkill.engagement_id == engagement_id))).scalars().all()]

    # ── tags (fetch actual tag objects) ──────────────────────────────
    if tag_ids_set:
        tags_res = await db.execute(select(Tag).where(Tag.id.in_(tag_ids_set)))
        tags = tags_res.scalars().all()
    else:
        tags = []
    data["tags"] = [_row_dict(t, _cols(Tag)) for t in tags]

    # ── evidence ─────────────────────────────────────────────────────
    from models.evidence import Evidence
    ev_res = await db.execute(select(Evidence).where(
        (Evidence.engagement_id == engagement_id) |
        (Evidence.finding_id.in_([f.id for f in findings]) if findings else False) |
        (Evidence.testcase_id.in_([tc.id for tc in testcases]) if testcases else False)
    ))
    evidence_list = ev_res.scalars().all()
    data["evidence"] = [_row_dict(e, _cols(Evidence)) for e in evidence_list]
    for e in evidence_list:
        _collect_user_ids(e, "created_by", "updated_by")

    # ── reports (the record behind a report file; rides with its evidence) ──
    from models.engagement_report import EngagementReport
    er_res = await db.execute(select(EngagementReport).where(EngagementReport.engagement_id == engagement_id))
    engagement_reports = er_res.scalars().all()
    data["engagement_reports"] = [_row_dict(r, _cols(EngagementReport)) for r in engagement_reports]
    for r in engagement_reports:
        _collect_user_ids(r, "created_by", "updated_by", "issued_by")
        for a in r.approvals if isinstance(r.approvals, list) else []:
            if isinstance(a, dict) and isinstance(a.get("reviewer_id"), str):
                user_ids_set.add(a["reviewer_id"])
    # Reviews of issued drafts (utils/report_review.py).
    from models.report_review import ReportReview
    report_reviews = (await db.execute(select(ReportReview).where(
        ReportReview.report_id.in_([r.id for r in engagement_reports])))).scalars().all() if engagement_reports else []
    data["report_reviews"] = [_row_dict(r, _cols(ReportReview)) for r in report_reviews]
    for r in report_reviews:
        _collect_user_ids(r, "reviewer_id")

    # ── threads & comments ───────────────────────────────────────────
    from models.discussion import Thread, Comment
    th_res = await db.execute(
        select(Thread).options(selectinload(Thread.comments))
        .where(Thread.engagement_id == engagement_id)
    )
    threads = th_res.scalars().all()
    data["threads"] = [_row_dict(t, _cols(Thread)) for t in threads]
    for t in threads:
        _collect_user_ids(t, "created_by")
    all_comments = []
    for t in threads:
        for c in t.comments:
            all_comments.append(_row_dict(c, _cols(Comment)))
            _collect_user_ids(c, "created_by", "resolved_by")
    data["comments"] = all_comments

    # ── activity logs ────────────────────────────────────────────────
    from models.discussion import ActivityLog
    al_res = await db.execute(select(ActivityLog).where(ActivityLog.engagement_id == engagement_id))
    activity_logs = al_res.scalars().all()
    data["activity_logs"] = [
        _row_dict(a, _cols(ActivityLog, "origin_engagement_id")) for a in activity_logs
    ]
    for a in activity_logs:
        _collect_user_ids(a, "user_id")

    # ── vault items ──────────────────────────────────────────────────
    from models.vault import VaultItem
    vi_res = await db.execute(
        select(VaultItem).options(selectinload(VaultItem.findings), selectinload(VaultItem.testcases))
        .where(VaultItem.engagement_id == engagement_id)
    )
    vault_items = vi_res.scalars().all()
    vi_fields = _cols(VaultItem, "encryption_version")
    # GHSA-3r7j-7h5r-gxgx: decrypt the Fernet-protected vault columns
    # before serialising so the archive carries plaintext that the
    # destination instance can re-encrypt under ITS key on import.
    # Shipping this-instance ciphertext would be useless on any other
    # instance (different VAULT_ENCRYPTION_KEY). The archive is loudly
    # flagged as containing plaintext secrets via SECURITY_WARNING.txt
    # and the manifest below.
    # EncryptedText decrypts on ORM read, so _row_dict already pulls
    # plaintext for username / password / note. No per-export decrypt
    # wrap needed.
    data["vault_items"] = [_row_dict(v, vi_fields) for v in vault_items]
    for v in vault_items:
        _collect_user_ids(v, "created_by", "updated_by")

    # Vault M2M
    from models.associations import VaultItemFinding, VaultItemTestCase
    vif_res = await db.execute(
        select(VaultItemFinding).where(
            VaultItemFinding.vault_item_id.in_([v.id for v in vault_items]) if vault_items else False
        )
    )
    data["vault_item_findings"] = [
        _row_dict(r, ["vault_item_id", "finding_id"]) for r in (vif_res.scalars().all() if vault_items else [])
    ]
    vitc_res = await db.execute(
        select(VaultItemTestCase).where(
            VaultItemTestCase.vault_item_id.in_([v.id for v in vault_items]) if vault_items else False
        )
    )
    data["vault_item_testcases"] = [
        _row_dict(r, ["vault_item_id", "testcase_id"]) for r in (vitc_res.scalars().all() if vault_items else [])
    ]
    from models.associations import VaultItemAsset
    data["vault_item_assets"] = [
        _row_dict(r, _cols(VaultItemAsset)) for r in ((await db.execute(
            select(VaultItemAsset).where(VaultItemAsset.vault_item_id.in_([v.id for v in vault_items]))
        )).scalars().all() if vault_items else [])
    ]

    # ── cleanup artifacts ────────────────────────────────────────────
    from models.cleanup_artifact import CleanupArtifact
    ca_res = await db.execute(
        select(CleanupArtifact)
        .options(
            selectinload(CleanupArtifact.findings),
            selectinload(CleanupArtifact.testcases),
            selectinload(CleanupArtifact.assets),
        )
        .where(CleanupArtifact.engagement_id == engagement_id)
    )
    cleanup_artifacts = ca_res.scalars().all()
    data["cleanup_artifacts"] = [_row_dict(ca, _cols(CleanupArtifact)) for ca in cleanup_artifacts]
    for ca in cleanup_artifacts:
        _collect_user_ids(ca, "created_by", "updated_by", "cleaned_by")

    # Cleanup M2M
    from models.associations import CleanupArtifactFinding, CleanupArtifactTestCase, CleanupArtifactAsset
    caf_res = await db.execute(
        select(CleanupArtifactFinding).where(
            CleanupArtifactFinding.cleanup_artifact_id.in_([ca.id for ca in cleanup_artifacts]) if cleanup_artifacts else False
        )
    )
    data["cleanup_artifact_findings"] = [
        _row_dict(r, ["cleanup_artifact_id", "finding_id"]) for r in (caf_res.scalars().all() if cleanup_artifacts else [])
    ]
    catc_res = await db.execute(
        select(CleanupArtifactTestCase).where(
            CleanupArtifactTestCase.cleanup_artifact_id.in_([ca.id for ca in cleanup_artifacts]) if cleanup_artifacts else False
        )
    )
    data["cleanup_artifact_testcases"] = [
        _row_dict(r, ["cleanup_artifact_id", "testcase_id"]) for r in (catc_res.scalars().all() if cleanup_artifacts else [])
    ]
    caas_res = await db.execute(
        select(CleanupArtifactAsset).where(
            CleanupArtifactAsset.cleanup_artifact_id.in_([ca.id for ca in cleanup_artifacts]) if cleanup_artifacts else False
        )
    )
    data["cleanup_artifact_assets"] = [
        _row_dict(r, ["cleanup_artifact_id", "asset_id"]) for r in (caas_res.scalars().all() if cleanup_artifacts else [])
    ]

    # ── notes ────────────────────────────────────────────────────────
    from models.note import Note
    note_res = await db.execute(select(Note).where(Note.engagement_id == engagement_id))
    notes = note_res.scalars().all()
    data["notes"] = [
        _row_dict(n, _cols(Note)) for n in notes
    ]
    for n in notes:
        _collect_user_ids(n, "created_by", "updated_by")

    # Note M2M
    from models.associations import NoteAsset, NoteTestCase, NoteFinding, NoteVaultItem, NoteCleanupArtifact
    for assoc_cls, key, fk_col in [
        (NoteFinding, "note_findings", "note_id"),
        (NoteTestCase, "note_testcases", "note_id"),
        (NoteAsset, "note_assets", "note_id"),
        (NoteVaultItem, "note_vault_items", "note_id"),
        (NoteCleanupArtifact, "note_cleanup_artifacts", "note_id"),
    ]:
        cols = [c.key for c in assoc_cls.__table__.columns]
        assoc_res = await db.execute(
            select(assoc_cls).where(
                getattr(assoc_cls, fk_col).in_([n.id for n in notes]) if notes else False
            )
        )
        data[key] = [_row_dict(r, cols) for r in (assoc_res.scalars().all() if notes else [])]

    # ── attacker nodes & edges ───────────────────────────────────────
    from models.attacker_node import AttackerNode, AttackerNodeEdge
    an_res = await db.execute(select(AttackerNode).where(AttackerNode.engagement_id == engagement_id))
    attacker_nodes = an_res.scalars().all()
    data["attacker_nodes"] = [
        _row_dict(an, _cols(AttackerNode)) for an in attacker_nodes
    ]
    ane_res = await db.execute(
        select(AttackerNodeEdge).where(
            AttackerNodeEdge.attacker_node_id.in_([an.id for an in attacker_nodes]) if attacker_nodes else False
        )
    )
    data["attacker_node_edges"] = [
        _row_dict(r, _cols(AttackerNodeEdge)) for r in (ane_res.scalars().all() if attacker_nodes else [])
    ]

    # ── attack graph layouts ─────────────────────────────────────────
    # 1:N — `is_active` flags the currently-selected layout, but an
    # engagement can carry multiple named layouts. Export them all so the
    # destination instance reconstructs the full picker, not just the
    # active one. Old export archives carry `attack_graph_layout` as a
    # single object; import handles both shapes for backward-compat.
    from models.attack_graph_layout import AttackGraphLayout
    agl_res = await db.execute(
        select(AttackGraphLayout).where(AttackGraphLayout.engagement_id == engagement_id)
    )
    data["attack_graph_layouts"] = [
        _row_dict(agl, _cols(AttackGraphLayout, "pinned_by")) for agl in agl_res.scalars().all()
    ]

    # ── report layouts ───────────────────────────────────────────────
    from models.report_layout import ReportLayout, ReportSection
    rl_res = await db.execute(
        select(ReportLayout).options(selectinload(ReportLayout.sections))
        .where(ReportLayout.engagement_id == engagement_id)
    )
    report_layouts = rl_res.scalars().all()
    # A text block linked to a content library item carries a copy of the
    # item (name, text): the library is instance-wide, not part of the
    # archive, so an import elsewhere prints the copy instead.
    from models.report_content_item import ReportContentItem
    lib_ids = {s.content_ref_id for rl in report_layouts for s in rl.sections if s.content_ref_id}
    lib = {r.id: {"name": r.name, "content": r.content or ""} for r in (await db.execute(
        select(ReportContentItem).where(ReportContentItem.id.in_(lib_ids)))).scalars().all()} if lib_ids else {}
    data["report_layouts"] = []
    for rl in report_layouts:
        rl_dict = _row_dict(rl, _cols(ReportLayout))
        rl_dict["sections"] = []
        for sec in rl.sections:
            sd = _row_dict(sec, _cols(ReportSection))
            if sec.content_ref_id in lib:
                sd["content_ref"] = lib[sec.content_ref_id]
            rl_dict["sections"].append(sd)
        data["report_layouts"].append(rl_dict)
    for rl in report_layouts:
        _collect_user_ids(rl, "created_by", "updated_by")
    _collect_user_ids(eng, "created_by", "updated_by")

    # ── chain links (testcase / finding / vault item → each other) ───
    from models.chain_link import ChainLink
    chain_links = (await db.execute(
        select(ChainLink).where(ChainLink.engagement_id == engagement_id))).scalars().all()
    data["chain_links"] = [_row_dict(cl, _cols(ChainLink)) for cl in chain_links]
    for cl in chain_links:
        _collect_user_ids(cl, "created_by", "updated_by")

    # ── finding peer reviews ─────────────────────────────────────────
    from models.finding_review import FindingReview
    reviews = (await db.execute(select(FindingReview).where(
        FindingReview.finding_id.in_([f.id for f in findings])))).scalars().all() if findings else []
    data["finding_reviews"] = [_row_dict(r, _cols(FindingReview)) for r in reviews]
    for r in reviews:
        _collect_user_ids(r, "reviewer_id")

    # ── finding history: links of this engagement's findings to earlier
    # findings, and the verifications recorded here, each with the older
    # finding's snapshot (it may not exist where this is imported) ──────
    from models.finding_history import FindingLink, FindingVerification
    hist_links = (await db.execute(select(FindingLink).where(
        FindingLink.finding_id.in_([f.id for f in findings])))).scalars().all() if findings else []
    data["finding_links"] = [_row_dict(r, _cols(FindingLink)) for r in hist_links]
    hist_verifs = (await db.execute(select(FindingVerification).where(
        FindingVerification.engagement_id == engagement_id))).scalars().all()
    data["finding_verifications"] = [_row_dict(r, _cols(FindingVerification)) for r in hist_verifs]
    for r in (*hist_links, *hist_verifs):
        _collect_user_ids(r, "created_by", "updated_by")

    # ── markdown images pasted into this engagement's editors ────────
    # (Library-scope images are shared across the instance, not exported.)
    from models.markdown_image import MarkdownImage
    md_images = (await db.execute(select(MarkdownImage).where(
        MarkdownImage.engagement_id == engagement_id, MarkdownImage.scope == "engagement",
    ))).scalars().all()
    data["markdown_images"] = [_row_dict(m, _cols(MarkdownImage)) for m in md_images]

    # ── password spray campaigns and results ─────────────────────────
    # EncryptedText decrypts on read: the archive carries plaintext, like
    # the vault (see SECURITY_WARNING.txt).
    from models.spray import SprayCampaign, SprayResult
    campaigns = (await db.execute(select(SprayCampaign).where(
        SprayCampaign.engagement_id == engagement_id))).scalars().all()
    spray_results = (await db.execute(select(SprayResult).where(
        SprayResult.campaign_id.in_([c.id for c in campaigns])))).scalars().all() if campaigns else []
    data["spray_campaigns"] = [_row_dict(c, _cols(SprayCampaign)) for c in campaigns]
    data["spray_results"] = [_row_dict(r, _cols(SprayResult)) for r in spray_results]
    for c in campaigns:
        _collect_user_ids(c, "created_by", "updated_by")

    # ── scan import history ──────────────────────────────────────────
    from models.scan_import import ScanImport
    scan_imports = (await db.execute(select(ScanImport).where(
        ScanImport.engagement_id == engagement_id))).scalars().all()
    data["scan_imports"] = [_row_dict(si, _cols(ScanImport)) for si in scan_imports]
    for si in scan_imports:
        _collect_user_ids(si, "created_by", "updated_by")

    # ── engagement-scoped automation rules ───────────────────────────
    from models.automation import AutomationRule
    rules = (await db.execute(select(AutomationRule).where(
        AutomationRule.engagement_id == engagement_id))).scalars().all()
    data["automation_rules"] = [_row_dict(r, _cols(AutomationRule)) for r in rules]
    for r in rules:
        _collect_user_ids(r, "created_by", "owner_user_id")

    # ── size guard ───────────────────────────────────────────────────
    # An archive over the import limit can't be imported back, and the
    # whole archive is built in memory: refuse before downloading files.
    # Attachments (evidence, images) are mostly incompressible, so their
    # stored size is a fair floor for the archive's.
    attachment_bytes = sum(e.file_size or 0 for e in evidence_list) + sum(m.size_bytes or 0 for m in md_images)
    if attachment_bytes > IMPORT_MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail=_too_big_detail(attachment_bytes, "attachments"))

    # ── resolve user IDs → usernames ─────────────────────────────────
    user_ids_set.discard(None)
    user_lookup: dict[str, dict] = {}
    if user_ids_set:
        users_res = await db.execute(select(User).where(User.id.in_(user_ids_set)))
        for u in users_res.scalars().all():
            user_lookup[u.id] = {
                "username": u.username,
                "full_name": u.full_name or u.username,
                "email": u.email,
            }
    data["users"] = user_lookup

    # ═══════════════════════════════════════════════════════════════════
    # Build ZIP in memory
    # ═══════════════════════════════════════════════════════════════════
    zip_buf = io.BytesIO()
    if passphrase:
        zf_ctx = pyzipper.AESZipFile(
            zip_buf, 'w', compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES,
        )
        zf_ctx.setpassword(passphrase.encode("utf-8"))
    else:
        zf_ctx = zipfile.ZipFile(zip_buf, 'w', zipfile.ZIP_DEFLATED)
    with zf_ctx as zf:
        # GHSA-vwgf-r8qp-8gwr: build every member's bytes in memory
        # first so we can compute a SHA-256 for each before writing the
        # manifest. The manifest carries the digest map and a root
        # digest over the sorted map; on import, verification catches
        # any tampering-in-transit or storage corruption. Fabricated
        # archives are handled by the manifest-content hardening
        # follow-up (users[] auto-map, evidence path prefix-check,
        # decompression caps) — the digest layer here is specifically
        # bind-content-to-manifest.
        _has_vault_secrets = _has_plaintext_secrets(vault_items, campaigns, spray_results, rules)

        members: dict[str, bytes] = {}

        # GHSA-3r7j-7h5r-gxgx: human-readable banner so anyone who
        # touches this archive (curl, scp, backup, share-drive viewer)
        # sees the plaintext warning even without opening manifest.json.
        if _has_vault_secrets:
            members["SECURITY_WARNING.txt"] = (
                "================================================================\n"
                "  REDWIRE EXPORT — CONTAINS PLAINTEXT SECRETS\n"
                "================================================================\n"
                "\n"
                "This archive contains plaintext credentials and/or vault file\n"
                "attachments from an engagement (vault item username/password/\n"
                "note columns and any uploaded FILE-type vault attachments)\n"
                "and/or password-spray usernames and passwords, and/or\n"
                "automation-rule webhook URLs (the receiver's credential).\n"
                "\n"
                "Vault encryption-at-rest is intentionally stripped on export so\n"
                "the destination RedWire instance can re-encrypt under its own\n"
                "key on import. Until that import completes, treat this archive\n"
                "like a password file:\n"
                "\n"
                "  - do NOT email, post to Slack/Teams, or upload to cloud\n"
                "    storage that is not under RedWire's control;\n"
                "  - hand off via encrypted channel (signed PGP, encrypted\n"
                "    USB, S3 SSE bucket with restricted IAM, etc.);\n"
                "  - delete the local copy immediately after the destination\n"
                "    instance has imported it.\n"
                "\n"
                "manifest.json -> contains_plaintext_secrets: true\n"
                "================================================================\n"
            ).encode("utf-8")

        # engagement.json — deterministic serialization so the same
        # export produces the same bytes (matters for the digest).
        members["engagement.json"] = json.dumps(
            data, indent=2, default=str, sort_keys=True
        ).encode("utf-8")

        # Files that couldn't be read from storage. Recorded in the manifest
        # and reported to the exporter (header + activity log) — they used
        # to be skipped silently, so an archive could quietly lack evidence.
        missing_files: list[dict] = []

        def _missing(kind: str, oid, name, err=None) -> None:
            logger.warning("engagement-export: %s %s file missing from storage: %s", kind, oid, err)
            missing_files.append({"kind": kind, "id": oid, "name": name})

        # attachments — evidence files
        for ev in evidence_list:
            if ev.file_path:
                try:
                    file_bytes = await storage_service.download_file(ev.file_path)
                except Exception as e:
                    file_bytes, err = None, e
                else:
                    err = None
                if file_bytes is None:
                    _missing("evidence", ev.id, ev.original_filename or ev.filename, err)
                    continue
                members[f"attachments/{ev.file_path}"] = file_bytes

        # attachments — markdown images
        for m in md_images:
            try:
                file_bytes = await storage_service.download_file(m.storage_key)
            except Exception as e:
                file_bytes, err = None, e
            else:
                err = None
            if file_bytes is None:
                _missing("markdown_image", m.id, m.original_filename, err)
                continue
            members[f"attachments/{m.storage_key}"] = file_bytes

        # attachments — vault files
        # GHSA-3r7j-7h5r-gxgx Issue 3 follow-up: stored blob may be
        # Fernet ciphertext (vault items uploaded post-RDW-057) or
        # legacy plaintext. Always run through decrypt_bytes — it
        # passes plaintext through untouched and decrypts ciphertext.
        # The export ZIP must carry plaintext to match the existing
        # "exports ship plaintext with a banner" semantics for the
        # vault secret fields (username / password / note); shipping
        # ciphertext would force the importing instance to share our
        # VAULT_ENCRYPTION_KEY, which is the opposite of the design.
        from utils.vault_crypto import decrypt_bytes as _decrypt_vault_bytes
        for vi in vault_items:
            if vi.file_path:
                try:
                    file_bytes = await storage_service.download_file(vi.file_path)
                    if file_bytes is None:
                        _missing("vault_item", vi.id, vi.name, None)
                        continue
                    file_bytes = await asyncio.to_thread(_decrypt_vault_bytes, file_bytes)
                    members[f"attachments/{vi.file_path}"] = file_bytes
                except Exception as e:
                    _missing("vault_item", vi.id, vi.name, e)

        # Digests + manifest. Sort names so the map is
        # ordering-independent (JSON serialisation preserves insertion
        # order, which would otherwise let two identical exports differ
        # on disk).
        # Hashing and DEFLATE are CPU-bound on up to the archive cap: off the loop.
        digests = await asyncio.to_thread(lambda: {name: _sha256_hex(members[name]) for name in sorted(members)})
        root_digest = _compute_root_digest(digests)

        manifest = {
            "version": MANIFEST_VERSION,
            "exported_at": datetime.utcnow().isoformat(),
            "engagement_name": eng.name,
            "source": "redwire",
            "contains_plaintext_secrets": _has_vault_secrets,
            "digests": digests,
            "root_digest": root_digest,
            "missing_files": missing_files,
        }

        def _write_members() -> None:
            zf.writestr(
                "manifest.json",
                json.dumps(manifest, indent=2, sort_keys=True),
            )
            for name in sorted(members):
                zf.writestr(name, members[name])
        await asyncio.to_thread(_write_members)

    if zip_buf.tell() > IMPORT_MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail=_too_big_detail(zip_buf.tell(), "archive"))
    zip_buf.seek(0)
    safe_name = eng.name.replace(" ", "_").replace("/", "-")[:50]
    _suffix = "enc.zip" if passphrase else "zip"
    filename = f"redwire_export_{safe_name}_{datetime.utcnow().strftime('%Y%m%d')}.{_suffix}"

    # GHSA-3r7j-7h5r-gxgx: audit-log every export, flagging when it
    # carries plaintext vault material so the engagement's activity
    # feed records who pulled secrets and when.
    from utils.collaboration import create_activity_log
    _action = "exported_engagement_with_secrets" if _has_vault_secrets else "exported_engagement"
    _enc_note = " (AES-encrypted)" if passphrase else ""
    _details = (
        f"Exported engagement archive{_enc_note} (contains plaintext vault secrets): {filename}"
        if _has_vault_secrets
        else f"Exported engagement archive{_enc_note}: {filename}"
    )
    if missing_files:
        _details += f" — {len(missing_files)} file(s) could not be read from storage and are not in the archive"
    await create_activity_log(
        db=db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action=_action,
        resource_type="engagement",
        resource_id=engagement_id,
        resource_name=eng.name,
        details=_details,
    )

    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": content_disposition_attachment(filename),
            # GHSA-vwgf-r8qp-8gwr: surface the archive's root SHA-256
            # to the export UI so the operator can send it out-of-band
            # to whoever will import the archive.
            "X-Archive-Root-Digest": root_digest,
            "X-Export-Missing-Files": str(len(missing_files)),
        },
    )

# ═════════════════════════════════════════════════════════════════════════
#  IMPORT PREVIEW — identify unmatched users before importing
# ═════════════════════════════════════════════════════════════════════════

@router.post("/import/preview", response_model=ImportPreview)
async def preview_import(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_import_passphrase: Optional[str] = Header(default=None, alias="X-Import-Passphrase"),
):
    """Preview a ZIP archive: return matched & unmatched users so the admin can map them."""
    # Import creates a new engagement + all its child rows, so gate it on the
    # assignable CREATE_ENGAGEMENT (ADMIN bypasses; the Team Leads group grants
    # it). READ_ONLY_ADMIN never passes — it is a write path.
    if not await has_global_permission(current_user, Permission.CREATE_ENGAGEMENT, db):
        raise permission_denied(Permission.CREATE_ENGAGEMENT, "import an engagement")

    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="File must be a .zip archive")

    passphrase = _validate_passphrase(x_import_passphrase, kind="import")
    content = await read_upload_capped(
        file, IMPORT_MAX_ARCHIVE_BYTES,
        detail=f"Engagement-import archive exceeds the {IMPORT_MAX_ARCHIVE_BYTES}-byte size limit.",
    )
    zf = _open_engagement_archive(content, passphrase)
    _reject_zip_bomb(zf)

    if "manifest.json" not in zf.namelist():
        raise HTTPException(status_code=400, detail="Missing manifest.json in archive")
    manifest = json.loads(_read_member_safely(zf, "manifest.json"))
    if manifest.get("source") != "redwire":
        raise HTTPException(status_code=400, detail="Archive is not a RedWire export")

    # GHSA-vwgf-r8qp-8gwr: verify every archive member against its
    # manifest-recorded SHA-256 BEFORE any further parsing so a
    # tampered engagement.json never reaches the ORM layer.
    _verify_archive_digests(zf, manifest)

    if "engagement.json" not in zf.namelist():
        raise HTTPException(status_code=400, detail="Missing engagement.json in archive")
    data = json.loads(_read_member_safely(zf, "engagement.json"))
    zf.close()

    exported_users: dict = data.get("users", {})
    engagement_payload = data.get("engagement", {}) or {}
    engagement_name = engagement_payload.get("name", "Unknown")

    # Suggest a local user for each archive user: the same id (same-instance
    # copy or restore), else the same username. These are only suggestions:
    # the import credits records solely through the mapping the admin
    # submits, since archive ids and usernames are attacker-controllable.
    # The dialog pre-fills them, so "matched" means what it shows.
    active_users = (await db.execute(select(User).where(User.is_active == True))).scalars().all()
    by_id = {u.id: u for u in active_users}
    by_username = {(u.username or "").lower(): u for u in active_users}
    matched = []
    unmatched = []
    for uid, info in (exported_users.items() if isinstance(exported_users, dict) else []):
        info = info if isinstance(info, dict) else {}
        entry = {
            "id": uid,
            "username": info.get("username", "unknown"),
            "full_name": info.get("full_name", ""),
            "email": info.get("email", ""),
        }
        lu, how = by_id.get(uid), "id"
        if lu is None and isinstance(info.get("username"), str):
            lu, how = by_username.get(info["username"].lower()), "username"
        if lu is not None:
            entry.update(suggested_id=lu.id, match=how,
                         local_username=lu.username, local_full_name=lu.full_name or lu.username)
            matched.append(entry)
        else:
            unmatched.append(entry)

    local_users = [
        {"id": u.id, "username": u.username, "full_name": u.full_name or u.username}
        for u in active_users
    ]

    # Surface a content summary to the operator BEFORE the import fires —
    # the archive may have been built weeks ago, renamed, or handed over
    # blind. Counts come straight off the bundled lists so they reflect
    # exactly what the import endpoint will create, including any 1:N
    # tables (findings, evidence, etc.).
    def _len(key: str) -> int:
        v = data.get(key)
        return len(v) if isinstance(v, list) else 0

    counts = {
        "findings": _len("findings"),
        "assets": _len("assets"),
        "testcases": _len("testcases"),
        "evidence": _len("evidence"),
        "vault_items": _len("vault_items"),
        "notes": _len("notes"),
        "cleanup_artifacts": _len("cleanup_artifacts"),
        "threads": _len("threads"),
        "attacker_nodes": _len("attacker_nodes"),
        "report_layouts": _len("report_layouts"),
        "spray_campaigns": _len("spray_campaigns"),
        "scan_imports": _len("scan_imports"),
        "automation_rules": _len("automation_rules"),
        "markdown_images": _len("markdown_images"),
    }

    return {
        "engagement_name": engagement_name,
        "engagement": {
            "name": engagement_name,
            "client_name": engagement_payload.get("client_name"),
            "engagement_type": engagement_payload.get("engagement_type"),
            "status": engagement_payload.get("status"),
            "start_date": engagement_payload.get("start_date"),
            "end_date": engagement_payload.get("end_date"),
            "description": engagement_payload.get("description"),
        },
        "archive": {
            "exported_at": manifest.get("exported_at"),
            "source_version": manifest.get("version"),
            "contains_plaintext_secrets": bool(manifest.get("contains_plaintext_secrets")),
            "root_digest": manifest.get("root_digest"),
        },
        "counts": counts,
        "matched_users": matched,
        "unmatched_users": unmatched,
        "local_users": local_users,
    }

# ═════════════════════════════════════════════════════════════════════════
#  IMPORT
# ═════════════════════════════════════════════════════════════════════════


async def _free_engagement_name(db: AsyncSession, wanted: str) -> str:
    """``wanted``, or ``wanted (2)``, ``(3)``… — the first name no engagement
    has (names are unique ignoring case). Importing the same archive twice
    used to create two engagements with one name."""
    from models.engagement import Engagement
    taken = set((await db.execute(
        select(func.lower(Engagement.name)).where(
            func.lower(Engagement.name).startswith(wanted.lower(), autoescape=True))
    )).scalars().all())
    name, n = wanted, 2
    while name.lower() in taken:
        name, n = f"{wanted} ({n})", n + 1
    return name

@router.post("/import", status_code=status.HTTP_201_CREATED, response_model=ImportResult)
async def import_engagement(
    file: UploadFile = File(...),
    user_mapping: str = Form(default="{}"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_import_passphrase: Optional[str] = Header(default=None, alias="X-Import-Passphrase"),
):
    """Import an engagement from a ZIP archive. Accepts optional user_mapping JSON."""
    # Import creates an engagement — gate on CREATE_ENGAGEMENT (see preview_import).
    if not await has_global_permission(current_user, Permission.CREATE_ENGAGEMENT, db):
        raise permission_denied(Permission.CREATE_ENGAGEMENT, "import an engagement")

    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="File must be a .zip archive")

    passphrase = _validate_passphrase(x_import_passphrase, kind="import")
    content = await read_upload_capped(
        file, IMPORT_MAX_ARCHIVE_BYTES,
        detail=f"Engagement-import archive exceeds the {IMPORT_MAX_ARCHIVE_BYTES}-byte size limit.",
    )
    zf = _open_engagement_archive(content, passphrase)
    _reject_zip_bomb(zf)
    # Looked up for every evidence, vault and image row: namelist() builds a
    # new list each call and `in` scans it.
    members = frozenset(zf.namelist())

    # Read manifest
    if "manifest.json" not in members:
        raise HTTPException(status_code=400, detail="Missing manifest.json in archive")
    manifest = json.loads(_read_member_safely(zf, "manifest.json"))
    if manifest.get("source") != "redwire":
        raise HTTPException(status_code=400, detail="Archive is not a RedWire export")

    # GHSA-vwgf-r8qp-8gwr: verify every archive member against its
    # manifest-recorded SHA-256 BEFORE any further parsing so a
    # tampered engagement.json never reaches the ORM layer.
    _verify_archive_digests(zf, manifest)

    # Read data
    if "engagement.json" not in members:
        raise HTTPException(status_code=400, detail="Missing engagement.json in archive")
    data = json.loads(_read_member_safely(zf, "engagement.json"))

    # ── Resolve users: match exported user IDs to local users ────────
    # Parse manual user mapping from form data
    try:
        manual_mapping: dict[str, str] = json.loads(user_mapping) if user_mapping else {}
    except json.JSONDecodeError:
        manual_mapping = {}

    # Also validate that manual mapping targets exist
    if manual_mapping:
        mapping_targets = list(manual_mapping.values())
        valid_targets_res = await db.execute(
            select(User.id).where(User.id.in_(mapping_targets))
        )
        valid_targets = {row[0] for row in valid_targets_res.all()}
    else:
        valid_targets = set()

    def resolve_user(original_user_id: str | None) -> str:
        """Return mapped user, auto-matched user, or fallback to importer."""
        if not original_user_id:
            return current_user.id
        # 1. Check manual mapping first
        if original_user_id in manual_mapping:
            mapped = manual_mapping[original_user_id]
            if mapped in valid_targets:
                return mapped
        # 2. Fallback. Do NOT auto-trust user IDs from the archive
        #    even if they exist locally — they are attacker-controlled
        #    and would let the importer attribute records to anyone.
        return current_user.id

    # ── ID mapping: old_id → new_id ──────────────────────────────────
    id_map: dict[str, str] = {}

    def new_id(old_id: str | None) -> str | None:
        if not old_id:
            return None
        if old_id not in id_map:
            id_map[old_id] = str(uuid.uuid4())
        return id_map[old_id]

    def remap(old_id: str | None) -> str | None:
        if not old_id:
            return None
        # Only return IDs created in this import. An old_id never
        # registered via new_id() points outside this bundle; falling
        # through to the raw value allowed cross-engagement FK injection.
        return id_map.get(old_id)

    def parse_dt(v):
        if not v:
            return None
        if isinstance(v, datetime):
            return v
        try:
            return datetime.fromisoformat(v)
        except (ValueError, TypeError):
            return None

    def mapped_user(original_user_id) -> str | None:
        """A manually mapped local user, else None. For attributions that must
        not silently become the importer (a peer approval, a remediation)."""
        mapped = manual_mapping.get(original_user_id) if isinstance(original_user_id, str) else None
        return mapped if mapped in valid_targets else None

    def plain(model, row, handled=()) -> dict:
        return _plain_fields(model, row, parse_dt, handled)

    def rows(key) -> list[dict]:
        v = data.get(key)
        return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []

    def remap_graph_id(gid) -> str | None:
        """Attack-graph node ids are "<type>-<uuid>"; id_map holds bare ids.
        Infra items are global (not part of the archive) and keep their id."""
        if not isinstance(gid, str):
            return None
        prefix, sep, rest = gid.partition("-")
        if not sep:
            return None
        if prefix == "infra":
            return gid
        prefix = _LEGACY_GRAPH_PREFIXES.get(prefix, prefix)
        if prefix in _GRAPH_NODE_PREFIXES:
            nid = remap(rest)
            return f"{prefix}-{nid}" if nid else None
        return None

    def remap_port_ids(raw) -> list[str] | None:
        """port_ids is a JSON list of AssetPort ids; they were copied verbatim
        and pointed at the source instance's ports. Older archives carry
        the list as a JSON string."""
        try:
            ids = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            return None
        if not isinstance(ids, list):
            return None
        out = [nid for nid in (remap(x) for x in ids if isinstance(x, str)) if nid]
        return out or None

    async def local_id(model, oid) -> str | None:
        """Keep a reference to an instance-level record (client, marking
        profile, skill) only when it exists here — true for a same-instance
        copy or restore, usually not across instances."""
        if not isinstance(oid, str) or not oid:
            return None
        return (await db.execute(select(model.id).where(model.id == oid))).scalar_one_or_none()

    async def visible_library_ids(model, ids, review_perm) -> set[str]:
        """Of these template / runbook ids, the ones that exist here and the
        importer can see (the library's own visibility: published, archived,
        their own drafts, submissions they review). Provenance links to them
        are kept on a same-instance restore; any other id is dropped."""
        from models.template_status import TemplateStatus
        from utils.template_workflow import visible_statuses_clause
        ids = {i for i in ids if isinstance(i, str) and i}
        if not ids:
            return set()
        can_review = await has_global_permission_or_auditor(current_user, review_perm, db)
        clause = visible_statuses_clause(model, current_user.id, can_review, TemplateStatus.ARCHIVED)
        return set((await db.execute(select(model.id).where(model.id.in_(ids), clause))).scalars().all())

    async def insert_parents_first(items: list[dict], build) -> None:
        """Self-referencing rows (test case / note hierarchy): pre-register
        ids, then insert level by level so each parent exists first. A
        parent outside the archive, or a cycle, imports as top-level."""
        for it in items:
            new_id(it.get("id"))
        known = {it.get("id") for it in items}
        done: set = set()
        pending = list(items)
        while pending:
            ready = [it for it in pending
                     if not it.get("parent_id") or it["parent_id"] in done or it["parent_id"] not in known]
            if not ready:
                for it in pending:
                    it["parent_id"] = None
                ready = pending
            for it in ready:
                db.add(build(it))
                done.add(it.get("id"))
            await db.flush()
            pending = [it for it in pending if it.get("id") not in done]

    uploaded_keys: list[str] = []
    # Archive rows imported without their file (or skipped for lack of it),
    # returned to the importer — previously only logged.
    skipped_files: list[dict] = []

    try:
        # ── 0. Markdown images: new ids, references rewritten ────────
        # Editors embed them as /api/markdown-images/<id> inside any text
        # field, so the new ids are substituted throughout the archive data
        # before anything is built from it. Only images whose bytes are in
        # the archive and whose type the upload endpoint would accept.
        from routers.markdown_images import _ALLOWED_TYPES as _MD_TYPES
        from utils.uploads import MAX_MARKDOWN_IMAGE_BYTES as _MD_MAX
        md_new: dict[str, tuple[str, dict, bytes]] = {}
        for m in rows("markdown_images"):
            key, ctype = m.get("storage_key"), (m.get("content_type") or "").lower()
            member = f"attachments/{key}" if isinstance(key, str) else None
            if not m.get("id") or ctype not in _MD_TYPES:
                continue
            if member not in members:
                skipped_files.append({"kind": "markdown_image", "name": m.get("original_filename")})
                continue
            body = _read_member_safely(zf, member)
            if 0 < len(body) <= _MD_MAX:
                md_new[m["id"]] = (str(uuid.uuid4()), m, body)
        if md_new:
            def _rewrite(v):
                if isinstance(v, str) and "/markdown-images/" in v:
                    for old, (nid, _m, _b) in md_new.items():
                        v = v.replace(f"/markdown-images/{old}", f"/markdown-images/{nid}")
                    return v
                if isinstance(v, list):
                    return [_rewrite(x) for x in v]
                if isinstance(v, dict):
                    return {k: _rewrite(x) for k, x in v.items()}
                return v
            data = {k: (v if k == "markdown_images" else _rewrite(v)) for k, v in data.items()}

        # Finding and figure mentions in text (``[F03](rw:finding/<id>)``,
        # ``rw:figure/<evidence id>``, utils/reports/xrefs.py) point at the
        # new ids: the findings' and evidence's ids are registered now (the
        # rows below take the same ids) and substituted throughout. A
        # mention of something outside the archive is left as it is and
        # prints "[finding not in this report]".
        _mention_ids = {x.get("id") for key in ("findings", "evidence") for x in rows(key)
                        if isinstance(x, dict) and isinstance(x.get("id"), str)}
        if _mention_ids:
            import re as _re
            from utils.reports.xrefs import UUID as _UUID
            _mention = _re.compile(r"rw:(finding|figure)/(" + _UUID + r")")
            for _oid in _mention_ids:
                new_id(_oid)
            _known = {k.lower(): v for k, v in id_map.items() if k in _mention_ids}

            def _remention(v):
                if isinstance(v, str):
                    if "rw:" not in v:
                        return v
                    return _mention.sub(lambda m: f"rw:{m.group(1)}/{_known.get(m.group(2).lower(), m.group(2))}", v)
                if isinstance(v, list):
                    return [_remention(x) for x in v]
                if isinstance(v, dict):
                    return {k: _remention(x) for k, x in v.items()}
                return v
            data = {k: (v if k == "markdown_images" else _remention(v)) for k, v in data.items()}

        # ── 1. Engagement ────────────────────────────────────────────
        from models.engagement import Engagement
        from models.client import Client
        from models.marking_profile import MarkingProfile
        eng_data = data["engagement"]
        eng_new_id = new_id(eng_data["id"])

        client_id = await local_id(Client, eng_data.get("client_id"))
        client_name = eng_data.get("client_name") if isinstance(eng_data.get("client_name"), str) else ""
        if client_id:
            client_name = (await db.execute(select(Client.name).where(Client.id == client_id))).scalar_one()
        new_eng = Engagement(
            id=eng_new_id,
            **plain(Engagement, eng_data, handled={"name", "client_name", "engagement_type"}),
            name=await _free_engagement_name(db, f"{str(eng_data['name']).strip()[:230]} (imported)"),
            client_name=client_name or "",
            engagement_type=eng_data.get("engagement_type") if isinstance(eng_data.get("engagement_type"), str) else "Other",
            client_id=client_id,
            marking_profile_id=await local_id(MarkingProfile, eng_data.get("marking_profile_id")),
            created_by=resolve_user(eng_data.get("created_by")),
            updated_by=resolve_user(eng_data.get("updated_by")),
        )
        db.add(new_eng)
        await db.flush()

        # ── 1b. Importer joins the team ──────────────────────────────
        # Without a membership an importer who isn't admin / view-all could
        # create the engagement and then not open it. They get the engagement
        # role that can manage members (the broadest such, by permission
        # count; roles are renameable, so never by name) to staff it.
        from models.associations import EngagementAssignment
        from models.permission import EngagementRolePermissions
        role_rows = (await db.execute(select(EngagementRolePermissions))).scalars().all()
        managers = [r for r in role_rows if Permission.ENGAGEMENT_MANAGE_MEMBERS.value in (r.permissions or [])]
        if managers:
            lead = max(managers, key=lambda r: len(r.permissions or []))
            db.add(EngagementAssignment(user_id=current_user.id, engagement_id=eng_new_id, role_id=lead.role_id))

        from models.markdown_image import MarkdownImage
        for old_id, (nid, m, body) in md_new.items():
            ctype = m["content_type"].lower()
            ext = os.path.splitext(m["storage_key"])[1][:10]
            storage_key = f"markdown/{eng_new_id}/{nid}{ext}"
            try:
                await storage_service.upload_file(body, storage_key, ctype)
            except Exception:
                logger.warning("engagement-import: could not store markdown image %s", old_id)
                skipped_files.append({"kind": "markdown_image", "name": m.get("original_filename")})
                continue
            uploaded_keys.append(storage_key)
            db.add(MarkdownImage(
                id=nid, storage_key=storage_key, scope="engagement", engagement_id=eng_new_id,
                created_by=resolve_user(m.get("created_by")), content_type=ctype, size_bytes=len(body),
                original_filename=sanitize_original_filename(m.get("original_filename")),
                created_at=parse_dt(m.get("created_at")) or datetime.utcnow(),
            ))
        await db.flush()

        # ── 2. Tags — matched by (name, entity_type) ─────────────────
        # Names are unique per entity type, so a name-only lookup raised
        # MultipleResultsFound once a name existed under two types. Archives
        # before 1.3 carry no entity_type: infer it from where the tag is used.
        from models.finding import Tag
        usage: dict = {}
        for key, et in (("finding_tags", "finding"), ("testcase_tags", "testcase"), ("engagement_tags", "engagement")):
            for r in rows(key):
                usage.setdefault(r.get("tag_id"), et)
        for tag_data in rows("tags"):
            name = tag_data.get("name")
            if not isinstance(name, str) or not name.strip() or not tag_data.get("id"):
                continue
            et = tag_data.get("entity_type")
            if not isinstance(et, str) or not et:
                et = usage.get(tag_data["id"], "finding")
            et = et[:20]
            existing_tag = (await db.execute(
                select(Tag).where(Tag.name == name, Tag.entity_type == et).limit(1)
            )).scalars().first()
            if existing_tag:
                id_map[tag_data["id"]] = existing_tag.id
            else:
                db.add(Tag(id=new_id(tag_data["id"]), name=name, entity_type=et,
                           **plain(Tag, tag_data, handled={"name", "entity_type"})))
                await db.flush()

        # ── 2b. Scan import history ──────────────────────────────────
        # Before the records, so the assets, ports and findings an import
        # created keep pointing at this engagement's copy of it.
        from models.scan_import import ScanImport
        scan_import_map: dict[str, str] = {}
        for si in rows("scan_imports"):
            if not isinstance(si.get("source_tool"), str):
                continue
            si_id = str(uuid.uuid4())
            if isinstance(si.get("id"), str) and si["id"] and si["id"] not in scan_import_map:
                scan_import_map[si["id"]] = si_id
            db.add(ScanImport(id=si_id, engagement_id=eng_new_id, **plain(ScanImport, si),
                              created_by=resolve_user(si.get("created_by")),
                              updated_by=resolve_user(si.get("updated_by"))))
        await db.flush()

        def import_link(row) -> str | None:
            """The row's scan import, as this engagement's copy (else none)."""
            v = row.get("import_id")
            return scan_import_map.get(v) if isinstance(v, str) else None

        # Template / runbook provenance: kept when the template or runbook
        # exists here and the importer can see it (a restore on the same
        # instance), dropped otherwise (another instance's ids).
        from models.finding_template import FindingTemplate
        from models.testcase_template import TestCaseTemplate
        from models.runbook import Runbook, RunbookItem
        finding_template_ids = await visible_library_ids(
            FindingTemplate, (f.get("source_template_id") for f in rows("findings")),
            Permission.MANAGE_FINDING_TEMPLATES)
        testcase_template_ids = await visible_library_ids(
            TestCaseTemplate, (t.get("source_template_id") for t in rows("testcases")),
            Permission.MANAGE_TESTCASE_TEMPLATES)
        runbook_ids = await visible_library_ids(
            Runbook, (t.get("source_runbook_id") for t in rows("testcases")), Permission.RUNBOOK_EDIT)
        _item_ids = {t.get("source_runbook_item_id") for t in rows("testcases")
                     if isinstance(t.get("source_runbook_item_id"), str)}
        runbook_item_of: dict[str, str] = dict((await db.execute(
            select(RunbookItem.id, RunbookItem.runbook_id).where(RunbookItem.id.in_(_item_ids))
        )).all()) if _item_ids and runbook_ids else {}

        def kept(v, allowed) -> str | None:
            return v if isinstance(v, str) and v in allowed else None

        # ── 3. Assets + ports ────────────────────────────────────────
        from models.asset import Asset
        from models.asset_port import AssetPort
        from utils.asset_types import resolve_asset_type
        from utils.asset_identity import identifier_key, normalize_identifier
        # One asset per identifier (the unique index): a bundle with two rows
        # for the same host — exported before the index existed — folds the
        # later one into the first, so its links and ports follow it.
        asset_by_key: dict[str, str] = {}
        for a in rows("assets"):
            ident = normalize_identifier(a.get("identifier") if isinstance(a.get("identifier"), str) else "") \
                or normalize_identifier(a.get("name") if isinstance(a.get("name"), str) else "")
            if not ident:
                continue  # nothing to identify it by; its links are dropped with it
            key = identifier_key(ident)
            if key in asset_by_key:
                if a.get("id"):
                    id_map[a["id"]] = asset_by_key[key]
                continue
            asset_by_key[key] = new_id(a["id"])
            db.add(Asset(
                id=asset_by_key[key],
                engagement_id=eng_new_id,
                **plain(Asset, a, handled={"asset_type", "identifier"}),
                # Same resolution as a direct create: legacy spellings map onto
                # the configured types; with none configured the value is kept.
                asset_type=await resolve_asset_type(
                    a.get("asset_type") if isinstance(a.get("asset_type"), str) else None, db, fallback="Other",
                ) or "Other",
                identifier=ident,
                import_id=import_link(a),
                created_by=resolve_user(a.get("created_by")),
                updated_by=resolve_user(a.get("updated_by")),
            ))
        await db.flush()
        port_by_key: dict[tuple, str] = {}
        for p in rows("asset_ports"):
            asset_id = remap(p.get("asset_id"))
            if asset_id is None:
                continue
            # Merged assets can bring the same port twice (unique per
            # asset/port/protocol): the duplicate's id maps to the kept port.
            pkey = (asset_id, p.get("port_number"), p.get("protocol"))
            if pkey in port_by_key:
                if p.get("id"):
                    id_map[p["id"]] = port_by_key[pkey]
                continue
            port_by_key[pkey] = new_id(p["id"])
            db.add(AssetPort(id=port_by_key[pkey], asset_id=asset_id, import_id=import_link(p), **plain(AssetPort, p)))
        await db.flush()

        # ── 4. Findings ──────────────────────────────────────────────
        from models.finding import Finding
        from utils.status_roles import finding_statuses
        statuses = await finding_statuses(db)

        def _status(v):
            # A configured key (archives from before 1.9.9 held the enum's
            # value, which is the same key); anything else starts over.
            if isinstance(v, str):
                for cand in (v, v.upper()):
                    if cand in statuses:
                        return cand
            return statuses.initial

        from utils.record_lifecycle import fill_missing_close_times, stamp_testcase_execution
        finding_author: dict[str, str] = {}
        report_numbers_taken: set[int] = set()
        for f in rows("findings"):
            fid = new_id(f["id"])
            finding_author[fid] = resolve_user(f.get("created_by"))
            finding = Finding(
                id=fid,
                engagement_id=eng_new_id,
                status=_status(f.get("status")),
                **plain(Finding, f, handled={"description"}),
                description=f.get("description") if isinstance(f.get("description"), str) else "",
                import_id=import_link(f),
                source_template_id=kept(f.get("source_template_id"), finding_template_ids),
                created_by=finding_author[fid],
                updated_by=resolve_user(f.get("updated_by")),
            )
            # The archive's close times round-trip; an older archive (or a
            # status that didn't map) gets them from the status.
            fill_missing_close_times(finding, statuses)
            # Permanent report numbers round-trip (the engagement is new, so
            # nothing clashes) as long as the archive's are sound: positive
            # and unique; any other is dropped rather than failing the import.
            n = finding.report_number
            if n is not None and (n <= 0 or n in report_numbers_taken):
                finding.report_number = finding.report_number_frozen_at = finding.report_number_frozen_in = None
            elif n is not None:
                report_numbers_taken.add(n)
            db.add(finding)
        # Never below a number the findings hold, so none is handed out twice.
        if report_numbers_taken:
            new_eng.last_report_number = max([new_eng.last_report_number or 0, *report_numbers_taken])
        elif new_eng.last_report_number is not None and new_eng.last_report_number <= 0:
            new_eng.last_report_number = None
        await db.flush()

        # ── 5. TestCases (parent hierarchy) ──────────────────────────
        from models.testcase import TestCase
        from utils.status_roles import DETECTION_DEFAULT_KEY, detection_results
        detection = await detection_results(db)

        def _detection(v):
            # A configured key, else "not assessed" (older archives have none).
            return v if isinstance(v, str) and v in detection else DETECTION_DEFAULT_KEY

        def _testcase(tc):
            runbook_id = kept(tc.get("source_runbook_id"), runbook_ids)
            item_id = tc.get("source_runbook_item_id") if isinstance(tc.get("source_runbook_item_id"), str) else None
            t = TestCase(
                id=remap(tc["id"]),
                engagement_id=eng_new_id,
                parent_id=remap(tc.get("parent_id")),
                **plain(TestCase, tc, handled={"category", "description"}),
                category=tc.get("category") if isinstance(tc.get("category"), str) and tc.get("category") else "Other",
                description=tc.get("description") if isinstance(tc.get("description"), str) else "",
                detection_result=_detection(tc.get("detection_result")),
                source_template_id=kept(tc.get("source_template_id"), testcase_template_ids),
                source_runbook_id=runbook_id,
                # The item only with its own runbook.
                source_runbook_item_id=item_id if item_id and runbook_item_of.get(item_id) == runbook_id else None,
                created_by=resolve_user(tc.get("created_by")),
                updated_by=resolve_user(tc.get("updated_by")),
            )
            stamp_testcase_execution(t, now=t.created_at)
            return t

        await insert_parents_first(rows("testcases"), _testcase)

        # ── 6. Links between findings, test cases, assets, tags ──────
        # A row is kept only when every end was created by this import
        # (a missing end used to insert NULL and fail the whole import).
        from models.associations import (
            FindingAsset, FindingTestCase, FindingTag, TestCaseTag, TestCaseAsset, EngagementTag,
            FindingAttackTechnique, TestCaseAttackTechnique,
            VaultItemFinding, VaultItemTestCase, VaultItemAsset,
            CleanupArtifactFinding, CleanupArtifactTestCase, CleanupArtifactAsset,
            NoteAsset, NoteTestCase, NoteFinding, NoteVaultItem, NoteCleanupArtifact,
        )

        def add_links(key, model, fks: tuple, extra=None):
            seen = set()
            for r in rows(key):
                ends = tuple(remap(r.get(fk)) for fk in fks)
                if None in ends or ends in seen:
                    continue
                seen.add(ends)
                db.add(model(**dict(zip(fks, ends)), **(extra(r) if extra else {})))

        add_links("finding_assets", FindingAsset, ("finding_id", "asset_id"), lambda r: {
            **plain(FindingAsset, r, handled={"port_ids"}),
            "port_ids": remap_port_ids(r.get("port_ids")),
            "remediated_by": mapped_user(r.get("remediated_by")),
        })
        add_links("finding_testcases", FindingTestCase, ("finding_id", "testcase_id"))
        add_links("finding_tags", FindingTag, ("finding_id", "tag_id"))
        add_links("testcase_tags", TestCaseTag, ("testcase_id", "tag_id"))
        add_links("testcase_assets", TestCaseAsset, ("testcase_id", "asset_id"),
                  lambda r: {"port_ids": remap_port_ids(r.get("port_ids"))})
        id_map.setdefault(eng_data["id"], eng_new_id)
        add_links("engagement_tags", EngagementTag, ("engagement_id", "tag_id"))

        # ATT&CK technique ids are global MITRE ids, not remapped.
        for key, model, fk in (("finding_attack_techniques", FindingAttackTechnique, "finding_id"),
                               ("testcase_attack_techniques", TestCaseAttackTechnique, "testcase_id")):
            seen_t = set()
            for r in rows(key):
                owner, tech = remap(r.get(fk)), r.get("technique_id")
                if owner is None or not isinstance(tech, str) or not tech or (owner, tech) in seen_t:
                    continue
                seen_t.add((owner, tech))
                db.add(model(**{fk: owner}, **plain(model, r)))
        await db.flush()

        # ── 6b. Phases, required skills ──────────────────────────────
        from models.engagement_phase import EngagementPhase
        from models.skill import EngagementSkill, Skill
        for ph in rows("engagement_phases"):
            db.add(EngagementPhase(id=new_id(ph.get("id")) or str(uuid.uuid4()), engagement_id=eng_new_id,
                                   **plain(EngagementPhase, ph)))
        for sk in rows("engagement_skills"):
            skill_id = await local_id(Skill, sk.get("skill_id"))
            if skill_id:
                db.add(EngagementSkill(id=str(uuid.uuid4()), engagement_id=eng_new_id, skill_id=skill_id,
                                       **plain(EngagementSkill, sk)))
        await db.flush()

        # ── 7. Evidence (+ upload files) ─────────────────────────────
        from models.evidence import Evidence
        for ev in rows("evidence"):
            old_path = ev.get("file_path") if isinstance(ev.get("file_path"), str) else ""
            zip_path = f"attachments/{old_path}"
            # A row without its file in the archive would point at nothing.
            if not old_path or zip_path not in members:
                logger.warning("engagement-import: evidence %r has no file in the archive; skipped", ev.get("id"))
                skipped_files.append({"kind": "evidence", "name": ev.get("original_filename")})
                continue
            ext = os.path.splitext(old_path)[1]
            new_storage_name = f"{uuid.uuid4()}{ext}"
            # The bundle's mime_type is attacker-supplied (text/html on a
            # .png would render inline): derive it from the extension, as a
            # direct upload does.
            ev_mime = safe_content_type(new_storage_name)
            file_bytes = _read_member_safely(zf, zip_path)
            try:
                await storage_service.upload_file(file_bytes, new_storage_name, content_type=ev_mime)
            except Exception:
                logger.warning("engagement import: evidence upload failed, row skipped", exc_info=True)
                # GHSA-rcjp-27mp-v69m: never fall back to the bundle-supplied
                # path — that would persist an attacker-controlled storage
                # key pointing at another engagement's object. Skip the row.
                skipped_files.append({"kind": "evidence", "name": ev.get("original_filename")})
                continue
            uploaded_keys.append(new_storage_name)

            db.add(Evidence(
                id=new_id(ev["id"]),
                finding_id=remap(ev.get("finding_id")),
                testcase_id=remap(ev.get("testcase_id")),
                engagement_id=eng_new_id,
                **plain(Evidence, ev, handled={"filename", "original_filename", "file_path", "file_size", "mime_type"}),
                filename=new_storage_name,
                original_filename=sanitize_original_filename(ev.get("original_filename"), "unknown"),
                file_path=new_storage_name,
                file_size=len(file_bytes),
                mime_type=ev_mime,
                created_by=resolve_user(ev.get("created_by")),
                updated_by=resolve_user(ev.get("updated_by")),
            ))
        await db.flush()

        # ── 8. Vault Items (+ upload files) ──────────────────────────
        from models.vault import VaultItem
        for vi in rows("vault_items"):
            old_path = vi.get("file_path") if isinstance(vi.get("file_path"), str) else ""
            new_vault_path = None
            if old_path:
                ext = os.path.splitext(old_path)[1]
                # GHSA-3r7j-7h5r-gxgx Issue 3 follow-up: force the .enc
                # suffix so the new blob has the same on-disk shape as
                # native uploads (routers/vault.py::upload_vault_file).
                if not ext.endswith(".enc"):
                    ext = (ext or "") + ".enc"
                new_vault_path = f"vault/{uuid.uuid4()}{ext}"
                zip_path = f"attachments/{old_path}"
                if zip_path in members:
                    file_bytes = _read_member_safely(zf, zip_path)
                    try:
                        # GHSA-3r7j-7h5r-gxgx Issue 3 follow-up: the archive
                        # carries plaintext; encrypt under THIS instance's
                        # VAULT_ENCRYPTION_KEY before persisting to the object store.
                        from utils.vault_crypto import encrypt_bytes as _encrypt_vault_bytes
                        await storage_service.upload_file(
                            _encrypt_vault_bytes(file_bytes), new_vault_path,
                            content_type="application/octet-stream",
                        )
                        uploaded_keys.append(new_vault_path)
                    except Exception:
                        logger.warning("engagement import: vault file upload failed, file skipped", exc_info=True)
                        # GHSA-rcjp-27mp-v69m: drop the file reference rather
                        # than persisting the attacker-supplied path.
                        new_vault_path = None
                else:
                    new_vault_path = None
                if new_vault_path is None:
                    skipped_files.append({"kind": "vault_item", "name": vi.get("name")})

            # GHSA-3r7j-7h5r-gxgx: the EncryptedText columns encrypt the
            # archive's plaintext under this instance's key on bind.
            db.add(VaultItem(
                id=new_id(vi["id"]),
                engagement_id=eng_new_id,
                **plain(VaultItem, vi, handled={"file_path", "encryption_version", "item_type"}),
                item_type=vi.get("item_type") if isinstance(vi.get("item_type"), str) and vi.get("item_type") else "Note",
                file_path=new_vault_path,
                # New row's blob (if any) was just encrypted: current scheme.
                encryption_version=1,
                created_by=resolve_user(vi.get("created_by")),
                updated_by=resolve_user(vi.get("updated_by")),
            ))
        await db.flush()
        add_links("vault_item_findings", VaultItemFinding, ("vault_item_id", "finding_id"))
        add_links("vault_item_testcases", VaultItemTestCase, ("vault_item_id", "testcase_id"))
        add_links("vault_item_assets", VaultItemAsset, ("vault_item_id", "asset_id"))
        await db.flush()

        # ── 9. Cleanup Artifacts ─────────────────────────────────────
        from models.cleanup_artifact import CleanupArtifact
        for ca in rows("cleanup_artifacts"):
            db.add(CleanupArtifact(
                id=new_id(ca["id"]),
                engagement_id=eng_new_id,
                **plain(CleanupArtifact, ca, handled={"artifact_type"}),
                artifact_type=ca.get("artifact_type") if isinstance(ca.get("artifact_type"), str) and ca.get("artifact_type") else "Other",
                cleaned_by=resolve_user(ca.get("cleaned_by")) if ca.get("cleaned_by") else None,
                created_by=resolve_user(ca.get("created_by")),
                updated_by=resolve_user(ca.get("updated_by")),
            ))
        await db.flush()
        add_links("cleanup_artifact_findings", CleanupArtifactFinding, ("cleanup_artifact_id", "finding_id"))
        add_links("cleanup_artifact_testcases", CleanupArtifactTestCase, ("cleanup_artifact_id", "testcase_id"))
        add_links("cleanup_artifact_assets", CleanupArtifactAsset, ("cleanup_artifact_id", "asset_id"))
        await db.flush()

        # ── 10. Notes (parent hierarchy) ─────────────────────────────
        from models.note import Note
        await insert_parents_first(rows("notes"), lambda n: Note(
            id=remap(n["id"]),
            engagement_id=eng_new_id,
            parent_id=remap(n.get("parent_id")),
            **plain(Note, n),
            created_by=resolve_user(n.get("created_by")),
            updated_by=resolve_user(n.get("updated_by")),
        ))
        add_links("note_findings", NoteFinding, ("note_id", "finding_id"))
        add_links("note_testcases", NoteTestCase, ("note_id", "testcase_id"))
        add_links("note_assets", NoteAsset, ("note_id", "asset_id"))
        add_links("note_vault_items", NoteVaultItem, ("note_id", "vault_item_id"))
        add_links("note_cleanup_artifacts", NoteCleanupArtifact, ("note_id", "cleanup_artifact_id"))
        await db.flush()

        # ── 10b. Chain links ─────────────────────────────────────────
        from models.chain_link import ChainLink, CHAIN_NODE_TYPES
        for cl in rows("chain_links"):
            src, dst = remap(cl.get("source_id")), remap(cl.get("target_id"))
            if (src is None or dst is None or cl.get("source_type") not in CHAIN_NODE_TYPES
                    or cl.get("target_type") not in CHAIN_NODE_TYPES):
                continue
            db.add(ChainLink(
                id=new_id(cl.get("id")) or str(uuid.uuid4()),
                engagement_id=eng_new_id,
                **plain(ChainLink, cl, handled={"source_id", "target_id"}),
                source_id=src, target_id=dst,
                created_by=resolve_user(cl.get("created_by")),
                updated_by=resolve_user(cl.get("updated_by")),
            ))
        await db.flush()

        # ── 10c. Finding peer reviews ────────────────────────────────
        # Only reviewers mapped to a local user: defaulting them to the
        # importer would forge approvals (possibly on the importer's own
        # findings, defeating the two-person rule).
        from models.finding_review import FindingReview
        seen_reviews = set()
        for rv in rows("finding_reviews"):
            fid, reviewer = remap(rv.get("finding_id")), mapped_user(rv.get("reviewer_id"))
            if (fid is None or reviewer is None or reviewer == finding_author.get(fid)
                    or (fid, reviewer) in seen_reviews or rv.get("status") not in ("APPROVED", "CHANGES_REQUESTED")):
                continue
            seen_reviews.add((fid, reviewer))
            db.add(FindingReview(id=str(uuid.uuid4()), finding_id=fid, reviewer_id=reviewer,
                                 **plain(FindingReview, rv)))
        await db.flush()

        # ── 10c'. Finding history ────────────────────────────────────
        # The older finding is kept when it is on this server (same id) and
        # the rules hold for the imported engagement (same client, started
        # earlier); else the row is snapshot-only: it still prints in
        # reports from its snapshot, but can't be opened.
        from models.finding_history import FindingLink, FindingVerification
        from utils import finding_history as _hist
        hist_rows = rows("finding_links") + rows("finding_verifications")
        wanted = {r.get("previous_finding_id") for r in hist_rows if isinstance(r.get("previous_finding_id"), str)}
        older_ok: set = set()
        if wanted:
            eng_now = await db.get(Engagement, eng_new_id)
            for of, oe in (await db.execute(select(Finding, Engagement).join(Engagement, Engagement.id == Finding.engagement_id)
                                            .where(Finding.id.in_(list(wanted))))).all():
                try:
                    await _hist.check_pair(db, eng_now, oe)
                except _hist.HistoryRuleError:
                    continue
                older_ok.add(of.id)
        seen_links = set()
        for r in rows("finding_links"):
            fid = remap(r.get("finding_id"))
            prev = r.get("previous_finding_id") if r.get("previous_finding_id") in older_ok else None
            if fid is None or (prev and (fid, prev) in seen_links):
                continue
            seen_links.add((fid, prev))
            link = FindingLink(id=str(uuid.uuid4()), finding_id=fid, previous_finding_id=prev,
                               **plain(FindingLink, r, handled={"finding_id", "previous_finding_id"}),
                               created_by=resolve_user(r.get("created_by")),
                               updated_by=resolve_user(r.get("updated_by")))
            if link.relation is None:
                continue
            db.add(link)
        seen_verifs = set()
        for r in rows("finding_verifications"):
            prev = r.get("previous_finding_id") if r.get("previous_finding_id") in older_ok else None
            if prev and prev in seen_verifs:
                continue
            seen_verifs.add(prev)
            ver = FindingVerification(id=str(uuid.uuid4()), engagement_id=eng_new_id, previous_finding_id=prev,
                                      **plain(FindingVerification, r, handled={"previous_finding_id"}),
                                      created_by=resolve_user(r.get("created_by")),
                                      updated_by=resolve_user(r.get("updated_by")))
            if ver.outcome is None:
                continue
            db.add(ver)
        await db.flush()

        # ── 10d. Password spray campaigns + results ──────────────────
        from models.spray import SprayCampaign, SprayResult
        for c in rows("spray_campaigns"):
            db.add(SprayCampaign(id=new_id(c["id"]), engagement_id=eng_new_id, **plain(SprayCampaign, c),
                                 created_by=resolve_user(c.get("created_by")),
                                 updated_by=resolve_user(c.get("updated_by"))))
        await db.flush()
        for r in rows("spray_results"):
            campaign_id = remap(r.get("campaign_id"))
            if campaign_id is None or not isinstance(r.get("username"), str):
                continue
            db.add(SprayResult(id=str(uuid.uuid4()), campaign_id=campaign_id, **plain(SprayResult, r),
                               vault_item_id=remap(r.get("vault_item_id")), asset_id=remap(r.get("asset_id"))))
        await db.flush()

        # ── 10e. Scan import history: imported before the assets (2b) ──

        # ── 10f. Automation rules — imported DISABLED ────────────────
        # Rules send webhooks and e-mail. Enabled on import, an archive could
        # plant rules that post the engagement's data to an outside URL on
        # the next change; an admin reviews and enables them. A personal
        # rule keeps its owner only when that user was mapped.
        from models.automation import AutomationRule
        for rule in rows("automation_rules"):
            owner = None
            if rule.get("owner_user_id"):
                owner = mapped_user(rule["owner_user_id"])
                if owner is None:
                    continue
            db.add(AutomationRule(
                id=str(uuid.uuid4()), engagement_id=eng_new_id,
                **plain(AutomationRule, rule, handled={"is_enabled", "last_triggered_at", "trigger_count"}),
                is_enabled=False, owner_user_id=owner,
                created_by=resolve_user(rule.get("created_by")),
            ))
        await db.flush()

        # ── 11. Threads & Comments ───────────────────────────────────
        from models.discussion import Thread, Comment, ResourceType, canonical_resource_type
        # GHSA-7x2f-ff7r-h388 #8 (CWE-20): Thread.resource_type is a plain
        # String(50) with no DB-level enum guard; coerce unknown values to
        # ENGAGEMENT (+ log) rather than refusing the whole archive.
        _valid_resource_types = {v.value for v in ResourceType}
        # Report sections are created in step 15; register their new ids now
        # so report-section threads remap instead of losing their resource.
        for rl in rows("report_layouts"):
            for sec in (rl.get("sections") or []):
                if isinstance(sec, dict):
                    new_id(sec.get("id"))
        for th in rows("threads"):
            resource_id = remap(th.get("resource_id"))
            raw_rt = canonical_resource_type(th.get("resource_type", "engagement"))
            if raw_rt not in _valid_resource_types:
                logger.warning(
                    "engagement-import: thread %r has unknown resource_type=%r; "
                    "coercing to 'engagement'", th.get("id"), raw_rt,
                )
                raw_rt = ResourceType.ENGAGEMENT.value
            db.add(Thread(
                id=new_id(th["id"]),
                engagement_id=eng_new_id,
                resource_type=raw_rt,
                resource_id=resource_id,
                title=th.get("title") if isinstance(th.get("title"), str) else "",
                is_resolved=th.get("is_resolved") is True,
                created_by=resolve_user(th.get("created_by")),
                created_at=parse_dt(th.get("created_at")) or datetime.utcnow(),
                **_import_anchor(th, raw_rt),
            ))
        await db.flush()

        for c in rows("comments"):
            thread_id = remap(c.get("thread_id"))
            if thread_id is None:
                continue
            db.add(Comment(
                id=new_id(c["id"]),
                thread_id=thread_id,
                **plain(Comment, c, handled={"content"}),
                content=c.get("content") if isinstance(c.get("content"), str) else "",
                resolved_by=resolve_user(c.get("resolved_by")) if c.get("resolved_by") else None,
                created_by=resolve_user(c.get("created_by")),
            ))
        await db.flush()

        # ── 12. Activity Logs ────────────────────────────────────────
        from models.discussion import ActivityLog
        for al in rows("activity_logs"):
            raw_rt = canonical_resource_type(al.get("resource_type", "engagement"))
            if raw_rt not in _valid_resource_types:
                logger.warning(
                    "engagement-import: activity_log %r has unknown resource_type=%r; "
                    "coercing to 'engagement'", al.get("id"), raw_rt,
                )
                raw_rt = ResourceType.ENGAGEMENT.value
            db.add(ActivityLog(
                id=new_id(al["id"]),
                engagement_id=eng_new_id,
                user_id=resolve_user(al.get("user_id")),
                action=al.get("action") if isinstance(al.get("action"), str) else "imported",
                resource_type=raw_rt,
                resource_id=remap(al.get("resource_id")) or eng_new_id,
                resource_name=al.get("resource_name") if isinstance(al.get("resource_name"), str) else None,
                details=al.get("details") if isinstance(al.get("details"), str) else None,
                created_at=parse_dt(al.get("created_at")) or datetime.utcnow(),
            ))
        await db.flush()

        # ── 13. Attacker Nodes & Edges ───────────────────────────────
        from models.attacker_node import AttackerNode, AttackerNodeEdge
        for an in rows("attacker_nodes"):
            db.add(AttackerNode(id=new_id(an["id"]), engagement_id=eng_new_id, **plain(AttackerNode, an)))
        await db.flush()

        for edge in rows("attacker_node_edges"):
            attacker_node_id = remap(edge.get("attacker_node_id"))
            ttype = edge.get("target_node_type") if isinstance(edge.get("target_node_type"), str) else ""
            raw_target = edge.get("target_node_id")
            # Stored as the graph id ("testcase-<uuid>"); very old rows may be bare.
            target = remap_graph_id(raw_target)
            if target is None and remap(raw_target) and ttype in _GRAPH_NODE_PREFIXES:
                target = f"{ttype}-{remap(raw_target)}"
            if attacker_node_id is None or target is None:
                continue
            db.add(AttackerNodeEdge(
                id=new_id(edge.get("id")) or str(uuid.uuid4()),
                attacker_node_id=attacker_node_id,
                target_node_id=target,
                target_node_type=ttype,
            ))
        await db.flush()

        # ── 14. Attack Graph Layouts ─────────────────────────────────
        # New archives ship a list (`attack_graph_layouts`); old archives
        # ship a single object (`attack_graph_layout`).
        agl_list = data.get("attack_graph_layouts")
        if agl_list is None:
            single = data.get("attack_graph_layout")
            agl_list = [single] if single else []
        from models.attack_graph_layout import AttackGraphLayout
        for agl_data in agl_list if isinstance(agl_list, list) else []:
            if not isinstance(agl_data, dict):
                continue
            positions_raw = agl_data.get("positions", "{}")
            try:
                positions = json.loads(positions_raw) if isinstance(positions_raw, str) else positions_raw
            except (TypeError, ValueError):
                positions = {}
            # Keys are graph node ids; those not in this archive are dropped.
            remapped_pos = {}
            for key, value in (positions.items() if isinstance(positions, dict) else []):
                nk = remap_graph_id(key)
                if nk:
                    remapped_pos[nk] = value
            db.add(AttackGraphLayout(
                id=new_id(agl_data.get("id")) or str(uuid.uuid4()),
                engagement_id=eng_new_id,
                **plain(AttackGraphLayout, agl_data, handled={"positions", "name"}),
                name=agl_data.get("name")[:255] if isinstance(agl_data.get("name"), str) and agl_data.get("name") else "Default",
                positions=remapped_pos,
                pinned_by=current_user.id,
            ))
        await db.flush()

        # ── 15. Report Layouts ───────────────────────────────────────
        from models.report_layout import ReportLayout, ReportSection
        for rl in rows("report_layouts"):
            rl_new_id = new_id(rl["id"])
            db.add(ReportLayout(
                id=rl_new_id,
                engagement_id=eng_new_id,
                **plain(ReportLayout, rl, handled={"name", "settings"}),
                name=rl.get("name") if isinstance(rl.get("name"), str) and rl.get("name") else "Default",
                settings=_import_layout_settings(rl.get("settings")),
                created_by=resolve_user(rl.get("created_by")),
                updated_by=resolve_user(rl.get("updated_by")),
            ))
            await db.flush()
            for d in await _import_layout_sections(rl.get("sections"), plain, local_id):
                sec = block_sections.apply(ReportSection(), d)
                sec.id = (new_id(d["id"]) if d["id"] else None) or str(uuid.uuid4())
                sec.report_layout_id = rl_new_id
                db.add(sec)
            await db.flush()

        # ── 16. Engagement reports (after evidence and report layouts) ──
        from models.engagement_report import ISSUE_FINAL, ISSUE_STATUSES, EngagementReport, ReportSource
        from models.report_theme import ReportTheme
        from models.report_docx_template import ReportDocxTemplate
        from models.marking_profile import MarkingProfile
        pinned_taken = False
        for er in rows("engagement_reports"):
            evidence_id = remap(er.get("evidence_id"))
            if not evidence_id:  # its file wasn't imported (skipped above)
                continue
            try:
                source = ReportSource(er.get("source"))
            except ValueError:
                source = ReportSource.UPLOADED
            # Layouts came with the archive (remapped); themes and Word
            # templates are instance-level: kept only when they exist here.
            theme_id = await local_id(ReportTheme, er.get("theme_id"))
            docx_id = await local_id(ReportDocxTemplate, er.get("docx_template_id"))
            settings = er.get("settings") if isinstance(er.get("settings"), dict) else None
            if settings is not None:
                settings = dict(settings)
                settings["layout_id"] = remap(settings.get("layout_id"))
                settings["theme_id"] = await local_id(ReportTheme, settings.get("theme_id"))
                settings["docx_template_id"] = await local_id(ReportDocxTemplate, settings.get("docx_template_id"))
                settings["marking_profile_id"] = await local_id(MarkingProfile, settings.get("marking_profile_id"))
                for key in ("finding_ids", "testcase_ids", "cleanup_ids"):
                    ids = settings.get(key)
                    if isinstance(ids, list):
                        settings[key] = [n for n in (remap(x) for x in ids if isinstance(x, str)) if n]
                    elif ids is not None:
                        settings[key] = None
            # The numbers it printed, keyed by finding: remapped, and only
            # findings this import made.
            numbers = er.get("finding_numbers")
            if isinstance(numbers, dict):
                numbers = {remap(k): v for k, v in numbers.items()
                           if isinstance(k, str) and remap(k)
                           and isinstance(v, int) and not isinstance(v, bool) and v > 0}
            else:
                numbers = None
            # One pinned per engagement, whatever the archive says.
            pinned = bool(er.get("is_pinned")) and not pinned_taken
            pinned_taken = pinned_taken or pinned
            db.add(EngagementReport(
                id=new_id(er.get("id")) or str(uuid.uuid4()),
                engagement_id=eng_new_id,
                evidence_id=evidence_id,
                **plain(EngagementReport, er, handled={
                    "source", "format", "layout_id", "theme_id", "docx_template_id", "settings", "is_pinned",
                    "finding_numbers", "issue_status", "approvals"}),
                source=source,
                format=(er.get("format") if isinstance(er.get("format"), str) and er.get("format") else "other")[:20],
                layout_id=remap(er.get("layout_id")),
                theme_id=theme_id,
                docx_template_id=docx_id,
                settings=settings,
                is_pinned=pinned,
                finding_numbers=numbers,
                issued_by=resolve_user(er.get("issued_by")) if er.get("issued_at") else None,
                # An archive from before drafts and finals: what the
                # migration made of issued reports (FINAL).
                issue_status=(er.get("issue_status") if er.get("issue_status") in ISSUE_STATUSES
                              else ISSUE_FINAL) if er.get("issued_at") else None,
                approvals=_import_approvals(er.get("approvals"), mapped_user),
                created_by=resolve_user(er.get("created_by")),
                updated_by=resolve_user(er.get("updated_by")),
            ))
        await db.flush()
        # Reviews of issued drafts: only reviewers mapped to a local user
        # (as finding reviews), one per reviewer, never the draft's authors.
        from models.report_review import ReportReview
        imported_reports = {r.id: r for r in (await db.execute(select(EngagementReport).where(
            EngagementReport.engagement_id == eng_new_id))).scalars().all()}
        seen_report_reviews = set()
        for rv in rows("report_reviews"):
            rep, reviewer = imported_reports.get(remap(rv.get("report_id"))), mapped_user(rv.get("reviewer_id"))
            if (rep is None or reviewer is None or reviewer in {rep.created_by, rep.issued_by}
                    or (rep.id, reviewer) in seen_report_reviews
                    or rv.get("status") not in ("APPROVED", "CHANGES_REQUESTED")):
                continue
            seen_report_reviews.add((rep.id, reviewer))
            db.add(ReportReview(id=str(uuid.uuid4()), report_id=rep.id, reviewer_id=reviewer,
                                **plain(ReportReview, rv)))
        # A final's draft: the imported copy of it.
        for er in rows("engagement_reports"):
            rep = imported_reports.get(remap(er.get("id")) or "")
            if rep is not None and er.get("approved_from_id"):
                rep.approved_from_id = remap(er.get("approved_from_id")) if remap(er.get("approved_from_id")) in imported_reports else None
        await db.flush()

        # ── Log import activity ──────────────────────────────────────
        # GHSA-vwgf-r8qp-8gwr: include the archive's manifest root
        # digest so forensic queries can tie an imported engagement
        # back to a specific archive.
        _archive_fp = (manifest.get("root_digest") or "unknown")[:16]
        db.add(ActivityLog(
            id=str(uuid.uuid4()),
            engagement_id=eng_new_id,
            user_id=current_user.id,
            action="imported_engagement",
            resource_type="engagement",
            resource_id=eng_new_id,
            resource_name=new_eng.name,
            details=(
                f"Imported from archive: {file.filename} "
                f"(fingerprint {_archive_fp}…)"
            ),
            created_at=datetime.utcnow(),
        ))

        await db.commit()
        zf.close()

        return {
            "id": eng_new_id,
            "name": new_eng.name,
            "message": "Engagement imported successfully",
            "skipped_files": skipped_files,
        }

    except Exception as e:
        await db.rollback()
        # The rows are gone; so must be the objects uploaded for them.
        for key in uploaded_keys:
            try:
                await storage_service.delete_file(key)
            except Exception:
                logger.warning("engagement-import: could not remove orphaned object %s", key)
        if isinstance(e, HTTPException):
            raise
        logger.exception("engagement-import failed")
        raise HTTPException(
            status_code=500,
            detail="Import failed; the server log has the details.",
        )
