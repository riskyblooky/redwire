from fastapi import APIRouter, Depends, HTTPException, Response, status, Query
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update, delete, or_
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime

from database import get_db
from models.user import User
from models.notification import Notification, NotificationPreference, EVENT_TYPES
from auth.dependencies import get_current_user

from schemas.user_ref import UserRef, user_ref

from schemas.base import ResponseModel

router = APIRouter(prefix="/notifications", tags=["notifications"])


# ── Schemas ──────────────────────────────────────────────────────────────────

class NotificationResponse(UserRef("actor")):
    """``user_id`` is the recipient; ``actor`` is who caused it."""
    id: str
    user_id: str
    event_type: str
    title: str
    message: Optional[str] = None
    link: Optional[str] = None
    is_read: bool
    engagement_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class UnreadCount(ResponseModel):
    count: int


class NotificationPreferenceResponse(BaseModel):
    event_type: str
    label: str
    site_muted: bool
    email_muted: bool


class NotificationPreferenceUpdate(BaseModel):
    event_type: str = Field(..., max_length=64)
    site_muted: bool
    email_muted: bool


# ── Endpoints ────────────────────────────────────────────────────────────────

_NOTIFICATION_SORTS = {"created_at": Notification.created_at, "event_type": Notification.event_type,
                       "title": func.lower(Notification.title)}


async def _page_notifications(db, response: Response, page: listing.ListParams, conds: list):
    """(notification, actor) rows for one page of the caller's
    notifications, newest first by default, with X-Total-Count set."""
    rank = listing.search_rank(page.q, [Notification.title]) if page.q else None
    order = listing.order_keys(page, _NOTIFICATION_SORTS, default="created_at", default_descending=True,
                               pk=Notification.id, rank=rank)
    query = (
        select(Notification, User)
        .outerjoin(User, Notification.actor_id == User.id)
        .where(*conds)
    )
    return await listing.count_and_page(db, response, query, page, count_from=Notification, filters=conds, order=order)


@router.get("", response_model=Page[NotificationResponse])
async def get_notifications(
    response: Response,
    unread_only: bool = Query(False),
    page: listing.ListParams = Depends(listing.list_params(default_limit=50, max_limit=100)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List current user's notifications, newest first; the total is in
    X-Total-Count."""
    conds = [Notification.user_id == current_user.id]
    if unread_only:
        conds.append(Notification.is_read == False)  # noqa: E712
    rows = await _page_notifications(db, response, page, conds)

    return listing.page([
        NotificationResponse(
            id=n.id,
            user_id=n.user_id,
            event_type=n.event_type,
            title=n.title,
            message=n.message,
            link=n.link,
            is_read=n.is_read,
            engagement_id=n.engagement_id,
            created_at=n.created_at,
            **user_ref("actor", actor, n.actor_id),
        )
        for n, actor in rows
    ], page)


@router.get("/browse", response_model=Page[NotificationResponse])
async def browse_notifications(
    response: Response,
    read_status: Optional[str] = Query(None, pattern="^(read|unread)$"),
    event_type: Optional[List[str]] = Query(None),
    page: listing.ListParams = Depends(listing.list_params(default_limit=25, max_limit=100)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Paginated + filtered notifications for the full notifications page.

    The bare collection endpoint (``GET /notifications``) stays a plain list for
    the dropdown; this sibling adds filters, sort, and a ``total`` for paging.
    """
    conds = [Notification.user_id == current_user.id]
    if read_status == "unread":
        conds.append(Notification.is_read == False)
    elif read_status == "read":
        conds.append(Notification.is_read == True)
    if event_type:
        conds.append(Notification.event_type.in_(event_type))
    if page.q:
        conds.append(listing.search_clause(page.q, [Notification.title, Notification.message]))
    rows = await _page_notifications(db, response, page, conds)
    total = page.total

    items = [
        NotificationResponse(
            id=n.id, user_id=n.user_id, event_type=n.event_type, title=n.title,
            message=n.message, link=n.link, is_read=n.is_read,
            engagement_id=n.engagement_id, created_at=n.created_at, **user_ref("actor", actor, n.actor_id),
        ).model_dump()
        for n, actor in rows
    ]
    return {"items": items, "total": total}


@router.get("/unread-count", response_model=UnreadCount)
async def get_unread_count(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get count of unread notifications."""
    result = await db.execute(
        select(func.count(Notification.id)).where(
            Notification.user_id == current_user.id,
            Notification.is_read == False,
        )
    )
    count = result.scalar() or 0
    return {"count": count}


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(
    notification_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark a notification as read."""
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    notification.is_read = True
    await db.commit()
    return None


@router.post("/{notification_id}/unread", status_code=status.HTTP_204_NO_CONTENT)
async def mark_unread(
    notification_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark a notification as unread (flip it back)."""
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    notification.is_read = False
    await db.commit()
    return None


@router.post("/mark-all-read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark all notifications as read."""
    await db.execute(
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.is_read == False)
        .values(is_read=True)
    )
    await db.commit()
    return None


@router.post("/clear-all", status_code=status.HTTP_204_NO_CONTENT)
async def clear_all_notifications(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete all notifications for the current user."""
    await db.execute(
        delete(Notification).where(Notification.user_id == current_user.id)
    )
    await db.commit()
    return None


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_notification(
    notification_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a notification."""
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    await db.delete(notification)
    await db.commit()
    return None


# ── Preferences ──────────────────────────────────────────────────────────────

@router.get("/preferences", response_model=List[NotificationPreferenceResponse])
async def get_preferences(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get notification preferences for all event types."""
    result = await db.execute(
        select(NotificationPreference).where(
            NotificationPreference.user_id == current_user.id
        )
    )
    prefs = {p.event_type: p for p in result.scalars().all()}

    # Return all event types, filling in defaults for missing ones
    response = []
    for event_type, label in EVENT_TYPES.items():
        pref = prefs.get(event_type)
        response.append(
            NotificationPreferenceResponse(
                event_type=event_type,
                label=label,
                site_muted=pref.site_muted if pref else False,
                email_muted=pref.email_muted if pref else True,
            )
        )
    return response


@router.put("/preferences", status_code=status.HTTP_204_NO_CONTENT)
async def update_preferences(
    preferences: List[NotificationPreferenceUpdate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update notification preferences."""
    for pref_data in preferences:
        if pref_data.event_type not in EVENT_TYPES:
            continue

        result = await db.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == current_user.id,
                NotificationPreference.event_type == pref_data.event_type,
            )
        )
        existing = result.scalar_one_or_none()

        if existing:
            existing.site_muted = pref_data.site_muted
            existing.email_muted = pref_data.email_muted
        else:
            new_pref = NotificationPreference(
                user_id=current_user.id,
                event_type=pref_data.event_type,
                site_muted=pref_data.site_muted,
                email_muted=pref_data.email_muted,
            )
            db.add(new_pref)

    await db.commit()
    return None
