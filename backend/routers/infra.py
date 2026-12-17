import asyncio
from utils.link_visibility import can_view_record
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, Query, Form, File, UploadFile
from utils import listing
from schemas.page import Page
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from typing import Literal, List, Optional
from datetime import date, datetime
import uuid
import io

from database import get_db
from auth.dependencies import get_current_user
from auth.permissions import has_global_permission, is_auditor, require_global_permission
from utils.collaboration import broadcast_live
import logging

logger = logging.getLogger(__name__)


async def _notify_infra_change():
    """Push a live 'infra changed' nudge so open Infrastructure pages refresh.
    Infra is global (no engagement), so this goes to dashboard/global with no
    engagement_id (delivered to every subscriber; best-effort)."""
    await broadcast_live("dashboard", "global", "infra_updated")
from models.user import User
from models.permission import Permission
from models.infra_item import InfraItem, InfraStatus
from models.infra_vault_item import InfraVaultItem
from models.associations import InfraItemFinding, InfraItemTestCase, InfraItemNote, InfraVaultAccess
from schemas.infra import (
    InfraItemCreate, InfraItemUpdate, InfraItemResponse, InfraItemDetailResponse,
    InfraLinkRequest, InfraLinkedEntitySummary, InfraServerDomainRef,
)
from schemas.infra_vault import (
    InfraVaultItemCreate, InfraVaultItemUpdate, InfraVaultItemResponse,
    InfraVaultItemRevealResponse, InfraVaultAccessResponse, InfraVaultAccessGrant,
)
from utils.security_events import record_security_event
from utils.vault_access_log import should_log_vault_access
# EncryptedText on InfraVaultItem handles vault-secret column crypt
# transparently — encrypt_vault_fields / decrypt_vault_item are no
# longer needed in this router. encrypt_bytes / decrypt_bytes still
# wrap the stored blob (separate at-rest layer for FILE-type vault items).
from utils.vault_crypto import encrypt_bytes, decrypt_bytes
from utils.storage import storage_service
from utils.uploads import MAX_VAULT_FILE_BYTES, read_upload_capped, content_disposition_attachment
from utils import storage_tx

from schemas.user_ref import user_ref

from schemas.infra_vault import VaultAccessCheck
from utils.partial_update import sent_fields

router = APIRouter(prefix="/infra", tags=["infrastructure"])


# ── Helpers ──────────────────────────────────────────────────────

async def _sees_all_vaults(current_user: User, db: AsyncSession, *, manage: bool) -> bool:
    """Whether the user passes every item's vault ACL: manage_all_infra_vault
    for managing, either of it or view_all_infra_vault for viewing. Admins
    hold both, and read-only admins the view half (it's a read)."""
    if await has_global_permission(current_user, Permission.MANAGE_ALL_INFRA_VAULT, db):
        return True
    return not manage and await has_global_permission(current_user, Permission.VIEW_ALL_INFRA_VAULT, db)


async def _check_vault_access(
    infra_item_id: str,
    current_user: User,
    db: AsyncSession,
    require_manage: bool = False,
):
    """Check that current_user can access the vault for this infra item.

    This is the CONTENT-access gate. view_all_infra_vault /
    manage_all_infra_vault holders always pass; other users need the
    INFRA_VAULT_VIEW (or INFRA_VAULT_MANAGE) global permission AND any
    InfraVaultAccess row on this item.

    Membership management (grant / revoke ACL rows) uses the separate
    _check_vault_membership_manage gate below — without that split,
    every grantee was implicitly a granter (GHSA-58q3-f33p-w84m).
    """
    if await _sees_all_vaults(current_user, db, manage=require_manage):
        return

    perm = Permission.INFRA_VAULT_MANAGE if require_manage else Permission.INFRA_VAULT_VIEW
    await require_global_permission(perm, current_user, db)

    # Check per-item ACL
    result = await db.execute(
        select(InfraVaultAccess).where(
            InfraVaultAccess.infra_item_id == infra_item_id,
            InfraVaultAccess.user_id == current_user.id,
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this infrastructure item's vault. Ask an admin to grant access.",
        )


async def _check_vault_membership_manage(
    infra_item_id: str,
    current_user: User,
    db: AsyncSession,
):
    """Check that current_user can grant/revoke ACL rows on this item.

    manage_all_infra_vault holders always pass. Other users must hold an explicit
    InfraVaultAccess row with can_manage=True on this item. A view-only
    grantee (can_manage=False) cannot onboard or revoke other users.
    Closes GHSA-58q3-f33p-w84m.
    """
    if await _sees_all_vaults(current_user, db, manage=True):
        return

    result = await db.execute(
        select(InfraVaultAccess).where(
            InfraVaultAccess.infra_item_id == infra_item_id,
            InfraVaultAccess.user_id == current_user.id,
            InfraVaultAccess.can_manage.is_(True),
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to manage access on this infrastructure item's vault.",
        )


# ── Infra Items ──────────────────────────────────────────────────

def jsonable_changes(changes: dict) -> dict:
    """Dates as ISO strings and amounts as floats: the changes ride in the
    automation context, which webhook actions serialize."""
    from decimal import Decimal

    def conv(v):
        if isinstance(v, (date, datetime)):
            return v.isoformat()
        return float(v) if isinstance(v, Decimal) else v
    return {k: {kk: conv(vv) for kk, vv in v.items()} for k, v in changes.items()}


def apply_lifecycle_rules(obj, updates: dict, burned_value: str = "BURNED") -> None:
    """Shared by server and domain writes (``updates`` is changed in place):
    moving to BURNED stamps burned_on (today) unless one is given or set; a
    cost with no period is monthly, and clearing the cost clears its period."""
    if (updates.get("status") == burned_value and getattr(obj, "status", None) != burned_value
            and not updates.get("burned_on") and not getattr(obj, "burned_on", None)):
        updates["burned_on"] = datetime.utcnow().date()
    if "cost_amount" in updates:
        if updates["cost_amount"] is None:
            updates["cost_period"] = None
        elif not updates.get("cost_period") and not getattr(obj, "cost_period", None):
            updates["cost_period"] = "MONTHLY"


async def with_usage(db: AsyncSession, user: User, kind: str, rows, schema):
    """Responses for these servers / domains with their usage filled in."""
    from utils.infra_lifecycle import usage_for
    usage = await usage_for(db, user, kind, rows)
    out = []
    for r in rows:
        resp = schema.model_validate(r)
        resp.usage = usage.get(r.id)
        out.append(resp)
    return out


@router.get("/items", response_model=Page[InfraItemResponse])
async def list_infra_items(
    response: Response,
    infra_type: Optional[List[str]] = Query(None),
    status_filter: Optional[List[InfraStatus]] = Query(None, alias="status"),
    usage: Optional[Literal["in_use", "idle"]] = Query(
        None, description="in_use: a current assignment on any engagement; idle: not decommissioned / "
                          "expired and not in use"),
    expiring_within: Optional[int] = Query(None, ge=0, le=3650,
                                           description="Only servers expiring within this many days "
                                                       "(or already past expiry), excluding expired / "
                                                       "decommissioned"),
    page: listing.ListParams = Depends(listing.list_params(default_limit=50, max_limit=200)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List infra items with optional filters; the total is in the body and
    X-Total-Count. Each item carries its current usage (engagements named
    only where the caller can view them)."""
    from utils import infra_lifecycle as L
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    today = datetime.utcnow().date()
    filters = []
    if page.q:
        filters.append(listing.search_clause(page.q, [InfraItem.name, InfraItem.ip_address, InfraItem.hostname,
                                                      InfraItem.provider, InfraItem.point_of_presence]))
    if infra_type:
        filters.append(InfraItem.infra_type.in_(infra_type))
    if status_filter:
        filters.append(InfraItem.status.in_([s.value for s in status_filter]))
    if usage:
        filters.append(L.usage_filter("server", usage, today))
    if expiring_within is not None:
        filters.append(L.expiring_filter("server", expiring_within, today))
    sortable = {"created_at": InfraItem.created_at, "name": func.lower(InfraItem.name),
                "infra_type": InfraItem.infra_type, "status": InfraItem.status,
                "provider": func.lower(InfraItem.provider), "ip_address": InfraItem.ip_address,
                "expires_on": InfraItem.expires_on, "monthly_cost": L.monthly_cost_expr(InfraItem)}
    rank = listing.search_rank(page.q, [InfraItem.name, InfraItem.hostname, InfraItem.ip_address]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True, pk=InfraItem.id, rank=rank)
    rows = await listing.count_and_page(db, response, select(InfraItem).where(*filters), page,
                                        count_from=InfraItem, filters=filters, order=order)
    return listing.page(await with_usage(db, current_user, "server", [r[0] for r in rows], InfraItemResponse), page)


@router.post("/items", response_model=InfraItemResponse, status_code=status.HTTP_201_CREATED)
async def create_infra_item(
    data: InfraItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new infra item."""
    await require_global_permission(Permission.INFRA_CREATE, current_user, db)
    from utils.infra_lifecycle import resolve_infra_type
    from utils.collaboration import create_activity_log

    fields = data.model_dump()
    fields["infra_type"] = await resolve_infra_type(fields.get("infra_type"), db)
    apply_lifecycle_rules(None, fields)
    item = InfraItem(
        **fields,
        created_by=current_user.id,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="created_infra_item",
        resource_type="infra_item", resource_id=item.id, resource_name=item.name,
        extra_context={"infra_type": item.infra_type, "status": item.status},
    )
    await _notify_infra_change()
    return item


@router.get("/items/{infra_item_id}", response_model=InfraItemDetailResponse)
async def get_infra_item(
    infra_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single infra item with linked entities."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    result = await db.execute(
        select(InfraItem)
        .options(
            selectinload(InfraItem.findings),
            selectinload(InfraItem.testcases),
            selectinload(InfraItem.notes_rel),
        )
        .where(InfraItem.id == infra_item_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Infra item not found")

    # Infra items are global but what they link to isn't: a linked finding /
    # test case / note shows only to callers who can view it in its
    # engagement (as intel item detail does).
    from auth.rbac import viewable_types
    seen_by_engagement: dict[str, set] = {}

    async def visible(entities, kind):
        out = []
        for e in entities:
            if e.engagement_id not in seen_by_engagement:
                seen_by_engagement[e.engagement_id] = await viewable_types(current_user, e.engagement_id, db)
            if kind in seen_by_engagement[e.engagement_id]:
                out.append(e)
        return out

    detail = InfraItemDetailResponse.model_validate(item)
    from utils.infra_lifecycle import usage_for
    from models.infra_domain import InfraDomain, InfraDomainServer
    detail.usage = (await usage_for(db, current_user, "server", [item])).get(item.id)
    pointing = (await db.execute(
        select(InfraDomain)
        .join(InfraDomainServer, InfraDomainServer.domain_id == InfraDomain.id)
        .where(InfraDomainServer.infra_item_id == item.id)
        .order_by(InfraDomain.name)
    )).scalars().all()
    detail.domains = [InfraServerDomainRef.model_validate(d) for d in pointing]
    detail.linked_findings = [
        InfraLinkedEntitySummary(id=f.id, title=f.title, type="finding")
        for f in await visible(item.findings, "finding")
    ]
    detail.linked_testcases = [
        InfraLinkedEntitySummary(id=tc.id, title=tc.title, type="testcase")
        for tc in await visible(item.testcases, "testcase")
    ]
    detail.linked_notes = [
        InfraLinkedEntitySummary(id=n.id, title=n.title, type="note")
        for n in await visible(item.notes_rel, "note")
    ]
    detail.linked_count = len(detail.linked_findings) + len(detail.linked_testcases) + len(detail.linked_notes)
    return detail


@router.put("/items/{infra_item_id}", response_model=InfraItemResponse)
async def update_infra_item(
    infra_item_id: str,
    data: InfraItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update an infra item."""
    await require_global_permission(Permission.INFRA_EDIT, current_user, db)
    result = await db.execute(select(InfraItem).where(InfraItem.id == infra_item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Infra item not found")

    from utils.infra_lifecycle import resolve_infra_type
    from utils.collaboration import compute_changes_dict, create_activity_log
    updates = sent_fields(data, required=("name", "infra_type", "status"))
    if "infra_type" in updates:
        from utils.asset_types import type_key
        if updates["infra_type"] and item.infra_type and type_key(updates["infra_type"]) == type_key(item.infra_type):
            # Unchanged: kept as stored, so an item whose type was removed
            # from the configured list still saves.
            updates["infra_type"] = item.infra_type
        else:
            updates["infra_type"] = await resolve_infra_type(updates["infra_type"], db)
    apply_lifecycle_rules(item, updates)
    from utils.infra_lifecycle import reopen_on_renewal
    reopen_on_renewal(item, updates, InfraStatus.EXPIRED.value, InfraStatus.ACTIVE.value)
    changes = compute_changes_dict(item, updates)
    if "expires_on" in changes:
        item.last_expiry_notice_days = None  # re-arm the expiry notices
    for field, value in updates.items():
        setattr(item, field, value)
    item.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(item)
    if changes:
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_infra_item",
            resource_type="infra_item", resource_id=item.id, resource_name=item.name,
            details="Changed: " + ", ".join(sorted(changes)),
            extra_context={"changes": jsonable_changes(changes), "infra_type": item.infra_type,
                           "status": item.status},
        )
    await _notify_infra_change()
    return item


@router.delete("/items/{infra_item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_infra_item(
    infra_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an infra item.

    The FK on `infra_vault_items.infra_item_id` is declared with
    ``ondelete=CASCADE`` (GHSA-jw3p-gjp8-2cf3), so the parent delete
    drops the child credential rows automatically. The CASCADE only
    reaches the database rows, not the stored objects that back
    FILE-type vault entries — so we enumerate the child `file_path`s
    and best-effort delete those objects FIRST, before the cascade
    fires (RDW-115, follow-up to GHSA-58q3-f33p-w84m).
    """
    await require_global_permission(Permission.INFRA_DELETE, current_user, db)
    result = await db.execute(select(InfraItem).where(InfraItem.id == infra_item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Infra item not found")

    # Best-effort cleanup of any vault-item stored files before the
    # DB cascade drops the rows. Failures are logged but don't block
    # the delete — the DB rows are the source of truth.
    child_files = await db.execute(
        select(InfraVaultItem.file_path).where(
            InfraVaultItem.infra_item_id == infra_item_id,
            InfraVaultItem.file_path.isnot(None),
        )
    )
    for (file_path,) in child_files.all():
        if file_path:
            storage_tx.delete_after_commit(db, file_path)  # once the rows are gone

    name = item.name
    await db.delete(item)
    await db.commit()
    from utils.collaboration import create_activity_log
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="deleted_infra_item",
        resource_type="infra_item", resource_id=infra_item_id, resource_name=name,
    )
    await _notify_infra_change()


# ── Linking ──────────────────────────────────────────────────────

_LINK_LABEL = {"finding": "Finding", "testcase": "Test case", "note": "Note"}

@router.post("/items/{infra_item_id}/links/{entity_type}/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def link_infra_item(
    infra_item_id: str,
    entity_type: Literal["finding", "testcase", "note"],
    entity_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link an infra item to a finding, testcase, or note."""
    data = InfraLinkRequest(entity_type=entity_type, entity_id=entity_id)
    from models.finding import Finding as _F
    from models.testcase import TestCase as _TC
    from models.note import Note as _N

    await require_global_permission(Permission.INFRA_EDIT, current_user, db)

    # Verify item exists
    result = await db.execute(select(InfraItem).where(InfraItem.id == infra_item_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Infra item not found")

    # InfraItem is global (no engagement_id): the record linked must be one
    # the caller may view, as its own GET requires (404 otherwise, so a
    # hidden record's existence doesn't show).
    if not await can_view_record(current_user, db, entity_type, entity_id):
        raise HTTPException(status_code=404, detail=_LINK_LABEL[entity_type] + " not found")

    if data.entity_type == "finding":
        f = (await db.execute(select(_F).where(_F.id == data.entity_id))).scalar_one_or_none()
        if not f:
            raise HTTPException(status_code=404, detail="Finding not found")
        link = InfraItemFinding(infra_item_id=infra_item_id, finding_id=data.entity_id)
    elif data.entity_type == "testcase":
        tc = (await db.execute(select(_TC).where(_TC.id == data.entity_id))).scalar_one_or_none()
        if not tc:
            raise HTTPException(status_code=404, detail="Test case not found")
        link = InfraItemTestCase(infra_item_id=infra_item_id, testcase_id=data.entity_id)
    elif data.entity_type == "note":
        note = (await db.execute(select(_N).where(_N.id == data.entity_id))).scalar_one_or_none()
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        link = InfraItemNote(infra_item_id=infra_item_id, note_id=data.entity_id)
    else:
        raise HTTPException(status_code=400, detail="Invalid entity_type")

    db.add(link)
    try:
        await db.commit()
    except IntegrityError as e:
        # Only a duplicate is a conflict; anything else (an outage, a bad
        # reference) goes to the global handler with its real status.
        await db.rollback()
        if "duplicate key" not in str(e.orig):
            raise
        raise HTTPException(status_code=409, detail="Already linked")
    else:
        await _notify_infra_change()


@router.delete("/items/{infra_item_id}/links/{entity_type}/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_infra_item(
    infra_item_id: str,
    entity_type: Literal["finding", "testcase", "note"],
    entity_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink an infra item from a finding, testcase, or note."""
    data = InfraLinkRequest(entity_type=entity_type, entity_id=entity_id)
    await require_global_permission(Permission.INFRA_EDIT, current_user, db)
    # Same rule as linking: no stripping links off records you can't see.
    if not await can_view_record(current_user, db, entity_type, entity_id):
        raise HTTPException(status_code=404, detail=_LINK_LABEL[entity_type] + " not found")

    if data.entity_type == "finding":
        result = await db.execute(
            select(InfraItemFinding).where(
                InfraItemFinding.infra_item_id == infra_item_id,
                InfraItemFinding.finding_id == data.entity_id,
            )
        )
    elif data.entity_type == "testcase":
        result = await db.execute(
            select(InfraItemTestCase).where(
                InfraItemTestCase.infra_item_id == infra_item_id,
                InfraItemTestCase.testcase_id == data.entity_id,
            )
        )
    elif data.entity_type == "note":
        result = await db.execute(
            select(InfraItemNote).where(
                InfraItemNote.infra_item_id == infra_item_id,
                InfraItemNote.note_id == data.entity_id,
            )
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid entity_type")

    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")

    await db.delete(link)
    await db.commit()
    await _notify_infra_change()


# ── By Entity ────────────────────────────────────────────────────

@router.get("/by-entity", response_model=List[InfraItemResponse])
async def get_infra_by_entity(
    entity_type: str = Query(...),
    entity_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get infra items linked to a specific entity."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    if entity_type not in ("finding", "testcase", "note"):
        raise HTTPException(status_code=400, detail="Invalid entity_type")
    # Which items link to a record is that record's data: empty unless the
    # caller can view it.
    from utils.link_visibility import can_view_record
    if not await can_view_record(current_user, db, entity_type, entity_id):
        return []

    if entity_type == "finding":
        query = (
            select(InfraItem)
            .join(InfraItemFinding, InfraItemFinding.infra_item_id == InfraItem.id)
            .where(InfraItemFinding.finding_id == entity_id)
        )
    elif entity_type == "testcase":
        query = (
            select(InfraItem)
            .join(InfraItemTestCase, InfraItemTestCase.infra_item_id == InfraItem.id)
            .where(InfraItemTestCase.testcase_id == entity_id)
        )
    elif entity_type == "note":
        query = (
            select(InfraItem)
            .join(InfraItemNote, InfraItemNote.infra_item_id == InfraItem.id)
            .where(InfraItemNote.note_id == entity_id)
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid entity_type")

    result = await db.execute(query.order_by(InfraItem.created_at.desc()))
    items = result.scalars().all()
    return [InfraItemResponse.model_validate(item) for item in items]


# ══════════════════════════════════════════════════════════════════
# Infra Vault — Per-item credential storage
# ══════════════════════════════════════════════════════════════════

def _vault_response(vi: InfraVaultItem, cls=InfraVaultItemResponse):
    # EncryptedText already decrypts on ORM read; the secret fields only
    # leave the server on the reveal response.
    resp = cls.model_validate(vi)
    resp.has_password = bool(vi.password)
    resp.has_note = bool(vi.note)
    return resp


@router.get("/items/{infra_item_id}/vault", response_model=List[InfraVaultItemResponse])
async def list_infra_vault(
    infra_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List vault items for an infrastructure item."""
    # GHSA-jw3p-gjp8-2cf3 follow-up: the FK cascade added in that fix
    # means orphan rows can no longer accumulate, so this endpoint will
    # return an empty list once the parent is deleted — but returning
    # 200 for a deleted/never-existed parent is misleading and out of
    # step with the rest of the router. Mirror the existence check used
    # by every other /items/{infra_item_id}/* handler.
    if not await db.get(InfraItem, infra_item_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Infrastructure item not found",
        )
    await _check_vault_access(infra_item_id, current_user, db)

    result = await db.execute(
        select(InfraVaultItem)
        .where(InfraVaultItem.infra_item_id == infra_item_id)
        .order_by(InfraVaultItem.created_at.desc())
    )
    items = result.scalars().all()

    responses = []
    for vi in items:
        resp = _vault_response(vi)
        if vi.created_by:
            user = await db.get(User, vi.created_by)
            for k, v in user_ref("created_by", user, vi.created_by).items():
                setattr(resp, k, v)
        responses.append(resp)

    return responses


@router.post("/items/{infra_item_id}/vault", response_model=InfraVaultItemResponse, status_code=status.HTTP_201_CREATED)
async def create_infra_vault_item(
    infra_item_id: str,
    data: InfraVaultItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new vault item (credential, key, note) for an infra item."""
    await _check_vault_access(infra_item_id, current_user, db, require_manage=True)

    infra = await db.get(InfraItem, infra_item_id)
    if not infra:
        raise HTTPException(status_code=404, detail="Infra item not found")

    # EncryptedText on the column types encrypts on bind, decrypts on
    # refresh — no per-router wrapping required.
    db_item = InfraVaultItem(
        infra_item_id=infra_item_id,
        **data.model_dump(),
        created_by=current_user.id,
    )
    db.add(db_item)
    await db.commit()
    await db.refresh(db_item)
    await _notify_infra_change()
    return _vault_response(db_item)


# ── Fixed-path routes MUST come before {infra_vault_item_id} routes ─────────

@router.post("/items/{infra_item_id}/vault/upload", response_model=InfraVaultItemResponse, status_code=status.HTTP_201_CREATED)
async def upload_infra_vault_file(
    infra_item_id: str,
    name: str = Form(..., max_length=255),
    description: Optional[str] = Form(None, max_length=32768),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a sensitive file to an infra item's vault."""
    await _check_vault_access(infra_item_id, current_user, db, require_manage=True)

    infra = await db.get(InfraItem, infra_item_id)
    if not infra:
        raise HTTPException(status_code=404, detail="Infra item not found")

    # Fernet-encrypt before upload so stored files are protected at
    # rest the same way other vault columns are protected in Postgres
    # (RDW-057). Force application/octet-stream + .enc suffix so the
    # ciphertext blob isn't mis-advertised by a downstream content-type.
    content = await read_upload_capped(
        file, MAX_VAULT_FILE_BYTES,
        detail=f"Vault file exceeds the {MAX_VAULT_FILE_BYTES}-byte size limit.",
    )
    encrypted_content = await asyncio.to_thread(encrypt_bytes, content)  # Fernet on a whole file: off the event loop
    storage_key = f"infra-vault/{uuid.uuid4()}.enc"
    await storage_tx.upload(db,
        encrypted_content,
        storage_key,
        content_type="application/octet-stream",
    )

    db_item = InfraVaultItem(
        infra_item_id=infra_item_id,
        name=name,
        item_type="FILE",
        filename=file.filename,
        file_path=storage_key,
        description=description,
        created_by=current_user.id,
    )
    db.add(db_item)
    await db.commit()
    await db.refresh(db_item)
    await _notify_infra_change()
    return _vault_response(db_item)


@router.get("/items/{infra_item_id}/vault/access", response_model=List[InfraVaultAccessResponse])
async def list_vault_access(
    infra_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List users who have access to this infra item's vault."""
    # Reading the ACL is allowed for any vault-content viewer/manager —
    # they need to see who else has access. It's NOT membership-manage. The
    # read-only admin (auditor) reads the list too; it holds no secrets.
    if not is_auditor(current_user):
        await _check_vault_access(infra_item_id, current_user, db, require_manage=True)

    result = await db.execute(
        select(InfraVaultAccess).where(InfraVaultAccess.infra_item_id == infra_item_id)
    )
    grants = result.scalars().all()

    responses = []
    for g in grants:
        user = await db.get(User, g.user_id)
        if user:
            responses.append(InfraVaultAccessResponse(
                user_id=g.user_id,
                username=user.username,
                display_name=user.display_name,
                profile_photo=user.profile_photo,
                granted_by=g.granted_by,
                granted_at=g.granted_at,
                can_manage=g.can_manage,
            ))
    return responses


@router.post("/items/{infra_item_id}/vault/access", status_code=status.HTTP_204_NO_CONTENT)
async def grant_vault_access(
    infra_item_id: str,
    body: InfraVaultAccessGrant,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Grant a user access to this infra item's vault.

    Membership-management gate: only manage_all_infra_vault holders, or
    grantees who themselves hold can_manage=True on this item, may call this.
    Only manage_all_infra_vault holders may delegate `can_manage=True`;
    a can_manage=True grantee can onboard view-only users but cannot
    delegate further management.
    """
    await _check_vault_membership_manage(infra_item_id, current_user, db)
    user_id, can_manage = body.user_id, body.can_manage

    # Only manage_all_infra_vault holders can delegate ACL management
    # itself. A can_manage=True grantee can grant view-only access but
    # cannot propagate the can_manage flag — preventing transitive escalation.
    if can_manage and not await _sees_all_vaults(current_user, db, manage=True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Delegating ACL management needs the 'manage_all_infra_vault' permission.",
        )

    target_user = await db.get(User, user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    existing = await db.execute(
        select(InfraVaultAccess).where(
            InfraVaultAccess.infra_item_id == infra_item_id,
            InfraVaultAccess.user_id == user_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Access already granted")

    grant = InfraVaultAccess(
        infra_item_id=infra_item_id,
        user_id=user_id,
        granted_by=current_user.id,
        can_manage=can_manage,
    )
    db.add(grant)
    await db.commit()
    await _notify_infra_change()


@router.get("/items/{infra_item_id}/vault/check-access", response_model=VaultAccessCheck)
async def check_vault_access(
    infra_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check if the current user has vault access to this infra item."""
    # manage_all_infra_vault passes access and management; view_all only
    # access (read-only admins hold it, being a read).
    if await _sees_all_vaults(current_user, db, manage=True):
        return {"has_access": True, "can_manage": True}
    if await _sees_all_vaults(current_user, db, manage=False):
        return {"has_access": True, "can_manage": False}

    result = await db.execute(
        select(InfraVaultAccess).where(
            InfraVaultAccess.infra_item_id == infra_item_id,
            InfraVaultAccess.user_id == current_user.id,
        )
    )
    row = result.scalar_one_or_none()
    has_access = row is not None
    # can_manage is driven by the explicit per-grant flag — a view-only
    # grantee never sees the manage UI (GHSA-58q3-f33p-w84m).
    can_manage = bool(row and row.can_manage)
    return {"has_access": has_access, "can_manage": can_manage}


@router.delete("/items/{infra_item_id}/vault/access/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_vault_access(
    infra_item_id: str,
    user_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke a user's access to this infra item's vault.

    Membership-management gate (GHSA-58q3-f33p-w84m): only admins /
    team-leads, or grantees who hold can_manage=True on this item.
    """
    await _check_vault_membership_manage(infra_item_id, current_user, db)

    result = await db.execute(
        select(InfraVaultAccess).where(
            InfraVaultAccess.infra_item_id == infra_item_id,
            InfraVaultAccess.user_id == user_id,
        )
    )
    grant = result.scalar_one_or_none()
    if not grant:
        raise HTTPException(status_code=404, detail="Access grant not found")

    # A delegated manager (can_manage=True grantee) may onboard view-only
    # users but cannot revoke another manager — only manage_all_infra_vault
    # holders can adjust managers.
    if grant.can_manage and not await _sees_all_vaults(current_user, db, manage=True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Revoking a delegated manager needs the 'manage_all_infra_vault' permission.",
        )

    await db.delete(grant)
    await db.commit()
    await _notify_infra_change()


# ── Parameterized {infra_vault_item_id} routes ──────────────────────────────

async def _get_vault_item(db: AsyncSession, item_id: str, vault_id: str) -> Optional[InfraVaultItem]:
    return (await db.execute(
        select(InfraVaultItem).where(
            InfraVaultItem.id == vault_id,
            InfraVaultItem.infra_item_id == item_id,
        )
    )).scalar_one_or_none()


@router.get("/items/{infra_item_id}/vault/{infra_vault_item_id}/reveal", response_model=InfraVaultItemRevealResponse)
async def reveal_infra_vault_item(
    infra_item_id: str,
    infra_vault_item_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The decrypted password / note for one infra vault item. The only
    endpoint that returns them; each reveal is recorded as a Security
    Center event (deduped per user+item over 5 minutes, like the engagement
    vault). Infra items have no engagement, so this isn't an activity-log
    row — those broadcast to every dashboard subscriber when unscoped."""
    await _check_vault_access(infra_item_id, current_user, db)
    vi = await _get_vault_item(db, infra_item_id, infra_vault_item_id)
    if not vi:
        raise HTTPException(status_code=404, detail="Vault item not found")
    if should_log_vault_access(current_user.id, vi.id):
        await record_security_event("infra_vault_accessed", request=request, actor=current_user,
                                    user=current_user, details={"infra_item_id": infra_item_id,
                                    "vault_item_id": vi.id, "name": vi.name, "via": "reveal"})
    return _vault_response(vi, InfraVaultItemRevealResponse)


@router.put("/items/{infra_item_id}/vault/{infra_vault_item_id}", response_model=InfraVaultItemResponse)
async def update_infra_vault_item(
    infra_item_id: str,
    infra_vault_item_id: str,
    data: InfraVaultItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a vault item."""
    await _check_vault_access(infra_item_id, current_user, db, require_manage=True)

    result = await db.execute(
        select(InfraVaultItem).where(
            InfraVaultItem.id == infra_vault_item_id,
            InfraVaultItem.infra_item_id == infra_item_id,
        )
    )
    vi = result.scalar_one_or_none()
    if not vi:
        raise HTTPException(status_code=404, detail="Vault item not found")

    updates = sent_fields(data, required=("name", "item_type"))
    # EncryptedText encrypts each bound value on commit; subsequent
    # refresh decrypts on read.
    for field, value in updates.items():
        setattr(vi, field, value)
    vi.updated_by = current_user.id
    vi.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(vi)
    await _notify_infra_change()
    return _vault_response(vi)


@router.delete("/items/{infra_item_id}/vault/{infra_vault_item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_infra_vault_item(
    infra_item_id: str,
    infra_vault_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a vault item. Also removes its stored file if it's a file type."""
    await _check_vault_access(infra_item_id, current_user, db, require_manage=True)

    result = await db.execute(
        select(InfraVaultItem).where(
            InfraVaultItem.id == infra_vault_item_id,
            InfraVaultItem.infra_item_id == infra_item_id,
        )
    )
    vi = result.scalar_one_or_none()
    if not vi:
        raise HTTPException(status_code=404, detail="Vault item not found")

    storage_tx.delete_after_commit(db, vi.file_path)  # once the row is gone
    await db.delete(vi)
    await db.commit()
    await _notify_infra_change()


@router.get("/items/{infra_item_id}/vault/{infra_vault_item_id}/download", response_class=StreamingResponse,
            responses={200: {"content": {"application/octet-stream": {}}, "description": "The stored file"}})
async def download_infra_vault_file(
    infra_item_id: str,
    infra_vault_item_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download a file from the infra vault."""
    await _check_vault_access(infra_item_id, current_user, db)

    result = await db.execute(
        select(InfraVaultItem).where(
            InfraVaultItem.id == infra_vault_item_id,
            InfraVaultItem.infra_item_id == infra_item_id,
        )
    )
    vi = result.scalar_one_or_none()
    if not vi or vi.item_type != "FILE" or not vi.file_path:
        raise HTTPException(status_code=404, detail="File not found")
    if should_log_vault_access(current_user.id, vi.id):
        await record_security_event("infra_vault_accessed", request=request, actor=current_user,
                                    user=current_user, details={"infra_item_id": infra_item_id,
                                    "vault_item_id": vi.id, "name": vi.name, "via": "download"})

    # decrypt_bytes falls back to the raw payload if the stored blob
    # isn't Fernet-shaped — covers legacy plaintext files uploaded
    # before RDW-057 shipped.
    file_data = await storage_service.download_file(vi.file_path)
    file_data = await asyncio.to_thread(decrypt_bytes, file_data)  # Fernet on a whole file: off the event loop
    return StreamingResponse(
        io.BytesIO(file_data),
        media_type="application/octet-stream",
        headers={"Content-Disposition": content_disposition_attachment(vi.filename or "file")},
    )


