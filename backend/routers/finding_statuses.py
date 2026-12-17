"""Admin-configurable finding statuses (docs/configurable-statuses.md).

Anyone signed in can read the list (every finding screen renders it); writes
need manage_site_settings, the same permission as the peer-review policy the
security roles work with. Every write is checked against the role invariants
(utils/status_roles.check_finding_status_config) before it is committed, and
audit-logged.
"""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user, require_global_perm
from auth.permissions import has_global_permission
from database import get_db
from models.finding import Finding
from models.finding_status import FindingStatusDef
from models.permission import Permission
from models.user import User
from schemas.finding_status import (
    FindingStatusCatalogResponse, FindingStatusCreate, FindingStatusOrder, FindingStatusResponse,
    FindingStatusUpdate,
)
from utils import status_roles as R
from utils.collaboration import create_activity_log
from utils.partial_update import sent_fields
from utils.timeutil import utcnow

router = APIRouter(prefix="/finding-statuses", tags=["finding-statuses"])

_manage = [Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))]


def _cardinality(role: str) -> str:
    if role in R.FINDING_SINGLE_ROLES:
        return "one"
    if role in R.FINDING_AT_MOST_ONE_ROLES:
        return "at_most_one"
    return "any"


async def _rows(db: AsyncSession) -> list[FindingStatusDef]:
    return list((await db.execute(
        select(FindingStatusDef).order_by(FindingStatusDef.sort_order, FindingStatusDef.key)
    )).scalars().all())


async def _get(db: AsyncSession, key: str) -> FindingStatusDef:
    row = (await db.execute(select(FindingStatusDef).where(FindingStatusDef.key == key))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Finding status not found")
    return row


def _check(rows) -> None:
    try:
        R.check_finding_status_config(rows)
    except R.FindingStatusConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _as_dict(r) -> dict:
    return {"key": r.key, "roles": list(r.roles or []), "report_group": r.report_group}


_MOVABLE = R.FINDING_SINGLE_ROLES | R.FINDING_AT_MOST_ONE_ROLES


def _take_single_roles(rows, key: str, roles) -> dict[str, list[str]]:
    """Giving a status a one-holder role (initial, fixed, remediation_target)
    moves it there: the other statuses' new role lists, by key, for the
    ones that change."""
    moving = set(roles or []) & _MOVABLE
    return {r.key: [x for x in (r.roles or []) if x not in moving]
            for r in rows if r.key != key and moving & set(r.roles or [])}


async def _usage(db: AsyncSession) -> dict[str, int]:
    return dict((await db.execute(select(Finding.status, func.count()).group_by(Finding.status))).all())


def _response(r: FindingStatusDef, usage: dict | None) -> FindingStatusResponse:
    return FindingStatusResponse(
        key=r.key, label=r.label, color=r.color, sort_order=r.sort_order,
        roles=list(r.roles or []), report_group=r.report_group,
        usage=None if usage is None else usage.get(r.key, 0),
    )


async def _audit(db, user: User, action: str, key: str, label: str, details: str) -> None:
    await create_activity_log(
        db=db, engagement_id=None, user_id=user.id, action=action,
        resource_type="finding_status", resource_id=key, resource_name=label, details=details,
    )


@router.get("", response_model=FindingStatusCatalogResponse)
async def list_finding_statuses(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The configured finding statuses in display order, with the role
    catalog. Usage counts are included for status administrators."""
    usage = (await _usage(db)
             if await has_global_permission(current_user, Permission.MANAGE_SITE_SETTINGS, db) else None)
    return FindingStatusCatalogResponse(
        statuses=[_response(r, usage) for r in await _rows(db)],
        roles=[{"role": role, "description": desc, "security": role in R.FINDING_SECURITY_ROLES,
                "required": role in R.FINDING_REQUIRED_ROLES, "cardinality": _cardinality(role)}
               for role, desc in R.FINDING_ROLES.items()],
        report_groups=list(R.FINDING_REPORT_GROUPS),
    )


def _key_from_label(label: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Z0-9]+", "_", label.upper()).strip("_")[:44] or "STATUS"
    if not base[0].isalpha():
        base = f"S_{base}"[:44]
    key, n = base, 2
    while key in taken:
        key, n = f"{base}_{n}", n + 1
    return key


@router.post("", response_model=FindingStatusResponse, status_code=201, dependencies=_manage)
async def create_finding_status(
    payload: FindingStatusCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a status. Its key is fixed from here on (findings, automation
    rules and widget filters store it); the label can change any time."""
    rows = await _rows(db)
    taken = {r.key for r in rows}
    key = payload.key or _key_from_label(payload.label, taken)
    if key in taken:
        raise HTTPException(status_code=409, detail=f"A status with key '{key}' already exists")
    new = {"key": key, "roles": payload.roles, "report_group": payload.report_group}
    moved = _take_single_roles(rows, key, payload.roles)
    _check([{**_as_dict(r), "roles": moved.get(r.key, list(r.roles or []))} for r in rows] + [new])
    for r in rows:
        if r.key in moved:
            r.roles, r.updated_by = moved[r.key], current_user.id

    row = FindingStatusDef(
        id=str(uuid.uuid4()), key=key, label=payload.label, color=payload.color,
        sort_order=max((r.sort_order for r in rows), default=0) + 1,
        roles=payload.roles, report_group=payload.report_group,
        created_by=current_user.id, updated_by=current_user.id,
    )
    db.add(row)
    await db.commit()
    await _audit(db, current_user, "created_finding_status", key, row.label,
                 f"Added finding status '{row.label}' ({key}); roles: {', '.join(row.roles) or 'none'}")
    return _response(row, {})


@router.put("/order", response_model=list[FindingStatusResponse], dependencies=_manage)
async def reorder_finding_statuses(
    payload: FindingStatusOrder,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the display order: ``keys`` lists every status once."""
    rows = await _rows(db)
    if sorted(payload.keys) != sorted(r.key for r in rows):
        raise HTTPException(status_code=400, detail="List every finding status exactly once")
    by_key = {r.key: r for r in rows}
    for i, k in enumerate(payload.keys, 1):
        by_key[k].sort_order = i
    await db.commit()
    await _audit(db, current_user, "reordered_finding_statuses", "order", "Finding statuses",
                 "Finding status order: " + ", ".join(payload.keys))
    return [_response(by_key[k], None) for k in payload.keys]


@router.put("/{status_key}", response_model=FindingStatusResponse, dependencies=_manage)
async def update_finding_status(
    status_key: str,
    payload: FindingStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename, recolour, or rebind a status's roles / report group. The key
    never changes. A one-holder role (initial, fixed, remediation_target)
    given here moves off the status that had it."""
    rows = await _rows(db)
    row = next((r for r in rows if r.key == status_key), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Finding status not found")
    data = sent_fields(payload, required=("label", "color", "roles", "report_group"))

    moved = _take_single_roles(rows, status_key, set(data.get("roles", [])) - set(row.roles or []))
    if "roles" in data or "report_group" in data:
        after = [{**_as_dict(r), "roles": moved.get(r.key, list(r.roles or []))} if r.key != status_key else
                 {"key": status_key, "roles": data.get("roles", row.roles), "report_group": data.get("report_group", row.report_group)}
                 for r in rows]
        _check(after)

    changes = []
    for field in ("label", "color", "report_group"):
        if field in data and data[field] != getattr(row, field):
            changes.append(f"{field} '{getattr(row, field)}' → '{data[field]}'")
            setattr(row, field, data[field])
    if "roles" in data and set(data["roles"]) != set(row.roles or []):
        added = sorted(set(data["roles"]) - set(row.roles or []))
        removed = sorted(set(row.roles or []) - set(data["roles"]))
        changes.append("roles" + (f" +{', +'.join(added)}" if added else "") + (f" -{', -'.join(removed)}" if removed else ""))
        row.roles = data["roles"]
        # Its findings' closed_at follows the role, as a status change would
        # (trends and MTTR read closed_at): gaining 'resolved' closes them
        # when they entered this status; losing it reopens them.
        if "resolved" in added:
            closed = await db.execute(
                update(Finding).where(Finding.status == status_key, Finding.closed_at.is_(None))
                .values(closed_at=func.coalesce(Finding.status_changed_at, Finding.updated_at,
                                                Finding.created_at, utcnow()))
                .execution_options(synchronize_session=False))
            if closed.rowcount:
                changes.append(f"closed {closed.rowcount} finding(s)")
        elif "resolved" in removed:
            reopened = await db.execute(
                update(Finding).where(Finding.status == status_key, Finding.closed_at.is_not(None))
                .values(closed_at=None).execution_options(synchronize_session=False))
            if reopened.rowcount:
                changes.append(f"reopened {reopened.rowcount} finding(s)")
        for r in rows:
            if r.key in moved:
                changes.append(f"{', '.join(sorted(set(r.roles or []) - set(moved[r.key])))} moved from {r.key}")
                r.roles, r.updated_by = moved[r.key], current_user.id
    if not changes:
        return _response(row, None)
    row.updated_by = current_user.id
    await db.commit()
    await _audit(db, current_user, "updated_finding_status", status_key, row.label,
                 f"Updated finding status {status_key}: " + "; ".join(changes))
    return _response(row, None)


@router.delete("/{status_key}", status_code=204, dependencies=_manage)
async def delete_finding_status(
    status_key: str,
    move_to: str | None = Query(None, description="Status to move this status's findings to (required when any use it)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a status. One holding a security role can't be deleted (unbind
    the role first, which needs another status to hold it); one in use needs
    ``move_to``. Version history and activity logs keep the old key."""
    rows = await _rows(db)
    row = next((r for r in rows if r.key == status_key), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Finding status not found")
    security = sorted(set(row.roles or []) & R.FINDING_SECURITY_ROLES)
    if security:
        raise HTTPException(status_code=409, detail=(
            f"'{row.label}' enforces {', '.join(security)}: give that role to another status "
            "and remove it here before deleting"))
    _check([_as_dict(r) for r in rows if r.key != status_key])

    in_use = (await db.execute(select(func.count()).where(Finding.status == status_key))).scalar_one()
    target = None
    if in_use:
        if not move_to:
            raise HTTPException(status_code=409, detail=(
                f"{in_use} finding(s) are '{row.label}': choose a status to move them to"))
        target = next((r for r in rows if r.key == move_to and r.key != status_key), None)
        if target is None:
            raise HTTPException(status_code=400, detail="move_to must be another existing status")
        # A bulk move is no way around the peer-review gate.
        if "needs_peer_review" in (target.roles or []):
            raise HTTPException(status_code=400, detail=(
                f"Can't move findings into '{target.label}': it needs peer review"))
        from utils.record_lifecycle import finding_status_move_values
        await db.execute(update(Finding).where(Finding.status == status_key)
                         .values(updated_by=current_user.id,
                                 **finding_status_move_values(status_key, target.key, R.FindingStatuses(rows))))
    await db.delete(row)
    await db.commit()
    await _audit(db, current_user, "deleted_finding_status", status_key, row.label,
                 f"Deleted finding status '{row.label}' ({status_key})"
                 + (f"; moved {in_use} finding(s) to '{target.label}' ({target.key})" if target else ""))
