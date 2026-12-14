"""Saved views: personal named filter sets for the global Findings, Test
Cases, Assets and Engagements lists.

A view belongs to the user who saved it; every route reads only the
caller's own rows, and someone else's view id is a 404 (not a 403), so ids
can't be probed. No sharing yet, and no activity log: nothing here touches
an engagement or anyone else's data.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from database import get_db
from models.saved_view import SavedView
from models.user import User
from schemas.page import Page
from schemas.saved_view import SavedViewCreate, SavedViewResource, SavedViewResponse, SavedViewUpdate
from utils import listing
from utils.partial_update import sent_fields

router = APIRouter(prefix="/saved-views", tags=["saved-views"])

# Views one user may keep across all lists.
MAX_SAVED_VIEWS = 200


async def _own_view(view_id: str, user: User, db: AsyncSession) -> SavedView:
    view = (await db.execute(
        select(SavedView).where(SavedView.id == view_id, SavedView.user_id == user.id)
    )).scalar_one_or_none()
    if view is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved view not found")
    return view


async def _refuse_duplicate(db: AsyncSession, user: User, resource: str, name: str,
                            exclude_id: Optional[str] = None) -> None:
    """409 when the caller already has a view of this name on this list.
    The unique constraint catches a race; this answers the usual case
    without a failed flush."""
    query = select(SavedView.id).where(SavedView.user_id == user.id, SavedView.resource == resource,
                                       SavedView.name == name)
    if exclude_id:
        query = query.where(SavedView.id != exclude_id)
    if (await db.execute(query)).first() is not None:
        raise _duplicate(name)


def _duplicate(name: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT,
                         detail=f"You already have a view named '{name}' on this list.")


@router.get("", response_model=Page[SavedViewResponse])
async def list_saved_views(
    response: Response,
    resource: Optional[SavedViewResource] = Query(None, description="Only this list's views."),
    pinned: Optional[bool] = Query(None, description="Only pinned (true) or unpinned (false) views."),
    page: listing.ListParams = Depends(listing.list_params()),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The caller's own saved views, in their order (``sort_order``, then
    name). Sort by ``sort_order`` (default), ``name`` or ``created_at``."""
    filters = [SavedView.user_id == current_user.id]
    if resource:
        filters.append(SavedView.resource == resource)
    if pinned is not None:
        filters.append(SavedView.pinned.is_(pinned))
    if page.q:
        filters.append(listing.search_clause(page.q, [SavedView.name]))
    sortable = {
        "sort_order": SavedView.sort_order,
        "name": func.lower(SavedView.name),
        "created_at": SavedView.created_at,
    }
    order = listing.order_keys(page, sortable, default="sort_order", default_descending=False, pk=SavedView.id)
    # Within one sort_order, by name.
    order.insert(-1, func.lower(SavedView.name).asc())
    rows = await listing.count_and_page(db, response, select(SavedView).where(*filters), page,
                                        count_from=SavedView, filters=filters, order=order)
    return listing.page((r[0] for r in rows), page)


@router.post("", response_model=SavedViewResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_view(
    data: SavedViewCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save the current filters of a list under a name. The new view goes
    last in the caller's order for that list."""
    count = (await db.execute(
        select(func.count()).select_from(SavedView).where(SavedView.user_id == current_user.id)
    )).scalar_one()
    if count >= MAX_SAVED_VIEWS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"You can keep at most {MAX_SAVED_VIEWS} saved views; delete one first.")
    await _refuse_duplicate(db, current_user, data.resource, data.name)
    last = (await db.execute(
        select(func.max(SavedView.sort_order))
        .where(SavedView.user_id == current_user.id, SavedView.resource == data.resource)
    )).scalar_one_or_none()
    view = SavedView(
        user_id=current_user.id,
        resource=data.resource,
        name=data.name,
        query=data.query,
        pinned=data.pinned,
        sort_order=0 if last is None else last + 1,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(view)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _duplicate(data.name)
    await db.refresh(view)
    return view


@router.get("/{view_id}", response_model=SavedViewResponse)
async def get_saved_view(
    view_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One of the caller's own views (404 for anyone else's)."""
    return await _own_view(view_id, current_user, db)


@router.put("/{view_id}", response_model=SavedViewResponse)
async def update_saved_view(
    view_id: str,
    data: SavedViewUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename, pin / unpin, move (``sort_order``) or replace the filters
    (``query``). Partial: only the fields sent change."""
    view = await _own_view(view_id, current_user, db)
    changes = sent_fields(data, required=("name", "query", "pinned", "sort_order"))
    if "name" in changes:
        await _refuse_duplicate(db, current_user, view.resource, changes["name"], exclude_id=view.id)
    for key, value in changes.items():
        setattr(view, key, value)
    view.updated_by = current_user.id
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _duplicate(changes.get("name", ""))
    await db.refresh(view)
    return view


@router.delete("/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_view(
    view_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete one of the caller's own views (404 for anyone else's)."""
    view = await _own_view(view_id, current_user, db)
    await db.delete(view)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
