"""Admin-configurable test case detection results (docs/configurable-statuses.md §3).

Anyone signed in can read the list; writes need manage_site_settings (like
finding statuses) and are audit-logged. NOT_ASSESSED is the column's database
default: it can be renamed and recoloured, but not deleted or given another
outcome.
"""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user, require_global_perm
from auth.permissions import has_global_permission
from database import get_db
from models.detection_result import DetectionResultDef
from models.permission import Permission
from models.testcase import TestCase
from models.user import User
from schemas.detection_result import (
    DetectionResultCatalogResponse, DetectionResultCreate, DetectionResultOrder, DetectionResultResponse,
    DetectionResultUpdate,
)
from utils import status_roles as R
from utils.collaboration import create_activity_log
from utils.partial_update import sent_fields

router = APIRouter(prefix="/detection-results", tags=["detection-results"])

_manage = [Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))]


async def _rows(db: AsyncSession) -> list[DetectionResultDef]:
    return list((await db.execute(
        select(DetectionResultDef).order_by(DetectionResultDef.sort_order, DetectionResultDef.key)
    )).scalars().all())


def _check_outcome(outcome: str) -> None:
    if outcome not in R.DETECTION_OUTCOMES:
        raise HTTPException(status_code=400, detail=f"Unknown outcome '{outcome}'")


def _response(r: DetectionResultDef, usage: dict | None) -> DetectionResultResponse:
    return DetectionResultResponse(
        key=r.key, label=r.label, color=r.color, sort_order=r.sort_order, outcome=r.outcome,
        is_default=r.key == R.DETECTION_DEFAULT_KEY,
        usage=None if usage is None else usage.get(r.key, 0),
    )


async def _audit(db, user: User, action: str, key: str, label: str, details: str) -> None:
    await create_activity_log(
        db=db, engagement_id=None, user_id=user.id, action=action,
        resource_type="detection_result", resource_id=key, resource_name=label, details=details,
    )


@router.get("", response_model=DetectionResultCatalogResponse)
async def list_detection_results(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The configured detection results in display order, with the outcome
    catalog. Usage counts are included for administrators."""
    usage = None
    if await has_global_permission(current_user, Permission.MANAGE_SITE_SETTINGS, db):
        usage = dict((await db.execute(
            select(TestCase.detection_result, func.count()).group_by(TestCase.detection_result))).all())
    return DetectionResultCatalogResponse(
        results=[_response(r, usage) for r in await _rows(db)],
        outcomes=[{"outcome": k, "description": v} for k, v in R.DETECTION_OUTCOMES.items()],
    )


@router.post("", response_model=DetectionResultResponse, status_code=201, dependencies=_manage)
async def create_detection_result(
    payload: DetectionResultCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a result. Its key is fixed from here on; the label can change."""
    _check_outcome(payload.outcome)
    rows = await _rows(db)
    taken = {r.key for r in rows}
    key = payload.key
    if not key:
        base = re.sub(r"[^A-Z0-9]+", "_", payload.label.upper()).strip("_")[:44] or "RESULT"
        if not base[0].isalpha():
            base = f"R_{base}"[:44]
        key, n = base, 2
        while key in taken:
            key, n = f"{base}_{n}", n + 1
    if key in taken:
        raise HTTPException(status_code=409, detail=f"A detection result with key '{key}' already exists")
    row = DetectionResultDef(
        id=str(uuid.uuid4()), key=key, label=payload.label, color=payload.color, outcome=payload.outcome,
        sort_order=max((r.sort_order for r in rows), default=0) + 1,
        created_by=current_user.id, updated_by=current_user.id,
    )
    db.add(row)
    await db.commit()
    await _audit(db, current_user, "created_detection_result", key, row.label,
                 f"Added detection result '{row.label}' ({key}), outcome {row.outcome}")
    return _response(row, {})


@router.put("/order", response_model=list[DetectionResultResponse], dependencies=_manage)
async def reorder_detection_results(
    payload: DetectionResultOrder,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the display order: ``keys`` lists every result once."""
    rows = await _rows(db)
    if sorted(payload.keys) != sorted(r.key for r in rows):
        raise HTTPException(status_code=400, detail="List every detection result exactly once")
    by_key = {r.key: r for r in rows}
    for i, k in enumerate(payload.keys, 1):
        by_key[k].sort_order = i
    await db.commit()
    await _audit(db, current_user, "reordered_detection_results", "order", "Detection results",
                 "Detection result order: " + ", ".join(payload.keys))
    return [_response(by_key[k], None) for k in payload.keys]


@router.put("/{result_key}", response_model=DetectionResultResponse, dependencies=_manage)
async def update_detection_result(
    result_key: str,
    payload: DetectionResultUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename, recolour, or change a result's outcome. The key never changes."""
    row = (await db.execute(
        select(DetectionResultDef).where(DetectionResultDef.key == result_key))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Detection result not found")
    data = sent_fields(payload, required=("label", "color", "outcome"))
    if "outcome" in data:
        _check_outcome(data["outcome"])
        if result_key == R.DETECTION_DEFAULT_KEY and data["outcome"] != "not_assessed":
            raise HTTPException(status_code=400, detail=(
                f"'{row.label}' is where every test case starts: its outcome stays 'not_assessed'"))
    changes = []
    for field in ("label", "color", "outcome"):
        if field in data and data[field] != getattr(row, field):
            changes.append(f"{field} '{getattr(row, field)}' → '{data[field]}'")
            setattr(row, field, data[field])
    if changes:
        row.updated_by = current_user.id
        await db.commit()
        await _audit(db, current_user, "updated_detection_result", result_key, row.label,
                     f"Updated detection result {result_key}: " + "; ".join(changes))
    return _response(row, None)


@router.delete("/{result_key}", status_code=204, dependencies=_manage)
async def delete_detection_result(
    result_key: str,
    move_to: str | None = Query(None, description="Result to move this result's test cases to (required when any use it)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a result. NOT_ASSESSED can't be deleted; one in use needs
    ``move_to``. Version history keeps the old key."""
    rows = await _rows(db)
    row = next((r for r in rows if r.key == result_key), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Detection result not found")
    if result_key == R.DETECTION_DEFAULT_KEY:
        raise HTTPException(status_code=409, detail=f"'{row.label}' is where every test case starts and can't be deleted")
    in_use = (await db.execute(select(func.count()).where(TestCase.detection_result == result_key))).scalar_one()
    target = None
    if in_use:
        if not move_to:
            raise HTTPException(status_code=409, detail=(
                f"{in_use} test case(s) are '{row.label}': choose a result to move them to"))
        target = next((r for r in rows if r.key == move_to and r.key != result_key), None)
        if target is None:
            raise HTTPException(status_code=400, detail="move_to must be another existing detection result")
        # executed_at follows (utils/record_lifecycle): moved to "not
        # assessed", only an executed test case still has a result.
        from sqlalchemy import case
        from utils.timeutil import utcnow
        executed_at = (case((TestCase.is_executed.is_(True), TestCase.executed_at), else_=None)
                       if target.key == R.DETECTION_DEFAULT_KEY
                       else func.coalesce(TestCase.executed_at, utcnow()))
        await db.execute(update(TestCase).where(TestCase.detection_result == result_key)
                         .values(detection_result=target.key, executed_at=executed_at,
                                 updated_by=current_user.id))
    await db.delete(row)
    await db.commit()
    await _audit(db, current_user, "deleted_detection_result", result_key, row.label,
                 f"Deleted detection result '{row.label}' ({result_key})"
                 + (f"; moved {in_use} test case(s) to '{target.label}' ({target.key})" if target else ""))
