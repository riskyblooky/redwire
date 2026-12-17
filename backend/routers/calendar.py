from fastapi import APIRouter, Depends, HTTPException, status, Query, Response, Request
from auth.rbac import sees_every_engagement, permission_denied
from schemas._field_limits import MAX_LIST_LIMIT
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, func
from sqlalchemy.orm import selectinload

from typing import Optional
from database import get_db
from models.user import User
from models.calendar import CalendarEvent, CalendarFeedToken
from models.engagement import Engagement
from models.associations import EngagementAssignment
from models.skill import UserSkill, Skill
from schemas.calendar import CalendarEventCreate, CalendarEventUpdate, CalendarEventResponse
from auth.dependencies import get_current_user
from auth.permissions import has_global_permission
from models.permission import Permission
from datetime import datetime, time
from utils.timeutil import utcnow, wall_clock
from rate_limit import limiter
from utils import calendar_feed
from utils.security_events import record_security_event
from utils import status_roles

from schemas.page import Page
from utils import listing

from schemas.calendar import (
    AssignSuggestion, FeedEvent, FeedTokenCreated, FeedTokenStatus, FeedTokenUpdate, TeamMemberAvailability,
)
from utils.partial_update import sent_fields

router = APIRouter(prefix="/calendar", tags=["calendar"])


def _normalised_times(start: datetime, end: datetime, all_day: bool) -> tuple[datetime, datetime]:
    """An all-day event covers whole days: start at 00:00 of its first day,
    end at 23:59:59 of its last (inclusive, so the overlap queries and the
    month / week grids treat it like any other span). End before start is
    refused. Event times are wall-clock (as entered, no zone): a time sent
    with an offset keeps its clock reading and drops the offset, so it can
    be compared with the stored (naive) one instead of failing."""
    start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
    if all_day:
        start = datetime.combine(start.date(), time.min)
        end = datetime.combine(end.date(), time(23, 59, 59))
    if end < start:
        raise HTTPException(status_code=400,
                            detail="The end must be on or after the start.")
    return start, end

@router.get("/events", response_model=Page[CalendarEventResponse])
async def get_calendar_events(
    response: Response,
    start: Optional[datetime] = Query(None, alias="start_date"),
    end: Optional[datetime] = Query(None, alias="end_date"),
    page: listing.ListParams = Depends(listing.list_params(default_limit=MAX_LIST_LIMIT)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Manual calendar events overlapping ``start_date``..``end_date`` (wall-clock
    times). ``q`` searches the title and description. Sort by ``start_time``
    (default), ``end_time``, ``title`` or ``created_at``."""
    # Check global calendar_view permission
    has_perm = await has_global_permission(current_user, Permission.CALENDAR_VIEW, db)
    if not has_perm:
        raise permission_denied(Permission.CALENDAR_VIEW, "view calendar events")

    query = select(CalendarEvent)
    
    if start and end:
        # Calendar times are wall-clock values with no zone (as entered); the
        # client sends ranges the same way. A zone, if sent, is dropped.
        start_naive = wall_clock(start)
        end_naive = wall_clock(end)
        query = query.where(
            CalendarEvent.start_time <= end_naive,
            CalendarEvent.end_time >= start_naive
        )

    searched = [CalendarEvent.title, CalendarEvent.description]
    if page.q:
        query = query.where(listing.search_clause(page.q, searched))

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    listing.set_total(response, total, page)
    rank = listing.search_rank(page.q, searched) if page.q else None
    order = listing.order_keys(page, {"start_time": CalendarEvent.start_time, "end_time": CalendarEvent.end_time,
                                      "title": CalendarEvent.title, "created_at": CalendarEvent.created_at},
                               default="start_time", default_descending=False, pk=CalendarEvent.id, rank=rank)
    query = query.order_by(*order).offset(page.skip).limit(page.limit)
    result = await db.execute(query)
    return listing.page(result.scalars().all(), page)

@router.post("/events", response_model=CalendarEventResponse, status_code=status.HTTP_201_CREATED)
async def create_calendar_event(
    event_data: CalendarEventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new manual calendar event."""
    # An Out-of-Office block is self-service availability — it is always
    # created for the caller themselves (created_by below) and is
    # creator-only to edit/delete — so any authenticated user may create
    # one. Regular (shared) events still require the global calendar_create
    # permission.
    is_ooo = (event_data.event_type or "EVENT").upper() == "OOO"
    if not is_ooo:
        has_perm = await has_global_permission(current_user, Permission.CALENDAR_CREATE, db)
        if not has_perm:
            raise permission_denied(Permission.CALENDAR_CREATE, "create calendar events")

    data = event_data.model_dump()
    data["start_time"], data["end_time"] = _normalised_times(
        data["start_time"], data["end_time"], bool(data.get("is_all_day")))
    new_event = CalendarEvent(
        **data,
        created_by=current_user.id
    )
    
    db.add(new_event)
    await db.commit()
    await db.refresh(new_event)
    return new_event

@router.put("/events/{event_id}", response_model=CalendarEventResponse)
async def update_calendar_event(
    event_id: str,
    event_data: CalendarEventUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a manual calendar event."""
    result = await db.execute(select(CalendarEvent).where(CalendarEvent.id == event_id))
    event = result.scalar_one_or_none()
    
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    
    # GHSA-fpj5-2p59-xq8r: OOO events are creator-only (mirrors DELETE), and
    # event_type is frozen at create time so a caller can't flip another
    # user's OOO to a non-OOO type to bypass the OOO guard on the DELETE path.
    # Like create and delete, an OOO is self-service: its creator edits it
    # without calendar_edit (which used to be required, so anyone without it
    # could add their own OOO but never change it).
    if event.event_type == "OOO":
        if event.created_by != current_user.id and not await has_global_permission(
            current_user, Permission.CALENDAR_MANAGE_OOO, db
        ):
            raise permission_denied(
                Permission.CALENDAR_MANAGE_OOO, "edit another user's Out of Office events"
            )
    else:
        has_perm = await has_global_permission(current_user, Permission.CALENDAR_EDIT, db)
        if not has_perm:
            raise permission_denied(Permission.CALENDAR_EDIT, "modify calendar events")
    # Null clears an optional field; on a required one it is a 400.
    update_data = sent_fields(event_data, required=("title", "start_time", "end_time", "is_all_day"))
    update_data.pop("event_type", None)
    all_day = update_data.get("is_all_day", bool(event.is_all_day))
    update_data["start_time"], update_data["end_time"] = _normalised_times(
        update_data.get("start_time", event.start_time), update_data.get("end_time", event.end_time), all_day)
    for field, value in update_data.items():
        setattr(event, field, value)
        
    event.updated_by = current_user.id
        
    await db.commit()
    await db.refresh(event)
    return event

@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_calendar_event(
    event_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a manual calendar event."""
    result = await db.execute(select(CalendarEvent).where(CalendarEvent.id == event_id))
    event = result.scalar_one_or_none()
    
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    
    # OOO events: only the creator, or calendar_manage_ooo (admins hold it)
    if event.event_type == "OOO":
        if event.created_by != current_user.id and not await has_global_permission(
            current_user, Permission.CALENDAR_MANAGE_OOO, db
        ):
            raise permission_denied(
                Permission.CALENDAR_MANAGE_OOO, "delete another user's Out of Office events"
            )
    else:
        # Regular events: check calendar_delete permission
        has_perm = await has_global_permission(current_user, Permission.CALENDAR_DELETE, db)
        if not has_perm:
            raise permission_denied(Permission.CALENDAR_DELETE, "delete calendar events")
        
    await db.delete(event)
    await db.commit()
    return None

@router.get("/feed", response_model=list[FeedEvent])
async def get_calendar_feed(
    start: datetime = Query(..., alias="start_date"),
    end: datetime = Query(..., alias="end_date"),
    user_ids: Optional[str] = Query(None, description="Comma-separated user IDs to filter by"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a unified feed of engagement timelines and manual events."""
    # Check global calendar_view permission
    has_perm = await has_global_permission(current_user, Permission.CALENDAR_VIEW, db)
    if not has_perm:
        raise permission_denied(Permission.CALENDAR_VIEW, "view the calendar feed")

    # Ensure naive datetimes for SQL comparison against naive columns
    # Calendar times are wall-clock values with no zone (as entered); the
    # client sends ranges the same way. A zone, if sent, is dropped.
    start_naive = wall_clock(start)
    end_naive = wall_clock(end)

    # Parse user_ids filter
    filter_user_ids = [uid.strip() for uid in user_ids.split(",")] if user_ids else None

    # Overlap logic: EventStart <= RangeEnd AND EventEnd >= RangeStart
    
    # Fetch manual events with creator info for OOO
    event_query = select(CalendarEvent).options(
        selectinload(CalendarEvent.created_by_user)
    ).where(
        CalendarEvent.start_time <= end_naive,
        CalendarEvent.end_time >= start_naive
    )
    events_result = await db.execute(event_query)
    manual_events = events_result.scalars().all()
    
    # Fetch engagements overlapping with the range, plus their phases
    eng_query = select(Engagement).options(
        selectinload(Engagement.assigned_users),
        selectinload(Engagement.phases),
    ).where(
        Engagement.start_date <= end_naive,
        or_(
            Engagement.end_date >= start_naive,
            Engagement.end_date.is_(None)
        )
    )
    # GHSA-fpj5-2p59-xq8r: CALENDAR_VIEW alone must not enumerate every
    # client's engagement. Confine to the caller's own assignments unless
    # they hold VIEW_ALL_ENGAGEMENTS (or are admin/team-lead).
    can_view_all = sees_every_engagement(current_user) or await has_global_permission(
        current_user, Permission.VIEW_ALL_ENGAGEMENTS, db
    )
    if not can_view_all:
        eng_query = (
            eng_query
            .join(EngagementAssignment, EngagementAssignment.engagement_id == Engagement.id)
            .where(EngagementAssignment.user_id == current_user.id)
        )
    eng_result = await db.execute(eng_query)
    engagements = eng_result.scalars().all()
    
    feed = []
    
    for me in manual_events:
        is_ooo = me.event_type == "OOO"

        # When filtering by user: show OOO events for those users, skip non-OOO events
        if filter_user_ids:
            if is_ooo and me.created_by in filter_user_ids:
                pass  # include this OOO event
            else:
                continue  # skip non-OOO events when filtering, and OOO for other users

        item = {
            "id": me.id,
            "title": me.title,
            "description": me.description,
            "start": me.start_time,
            "end": me.end_time,
            "type": "ooo" if is_ooo else "event",
            "color": "red" if is_ooo else "blue",
            "event_type": me.event_type,
            "location": me.location,
            "is_all_day": bool(me.is_all_day),
            "created_by": me.created_by,
        }

        # Include creator info for OOO events
        if me.created_by_user:
            item["created_by_username"] = me.created_by_user.username
            item["created_by_full_name"] = me.created_by_user.full_name
            item["created_by_profile_photo"] = me.created_by_user.profile_photo
            item["creator"] = {
                "id": me.created_by_user.id,
                "username": me.created_by_user.username,
                "full_name": me.created_by_user.full_name,
                "profile_photo": me.created_by_user.profile_photo,
            }

        feed.append(item)
        
    for eng in engagements:
        assigned = [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "role": u.role
            } for u in eng.assigned_users
        ]
        # If filtering by users, only include engagements with matching users
        if filter_user_ids:
            if not any(u["id"] in filter_user_ids for u in assigned):
                continue

        # When phases with planned dates exist, emit one event per phase so the
        # calendar grid can color days by phase. Otherwise fall back to a single
        # event spanning the engagement's date range.
        phase_events = [
            p for p in (eng.phases or [])
            if p.planned_start and p.planned_end
            and p.planned_start <= end_naive and p.planned_end >= start_naive
        ]

        if phase_events:
            for p in sorted(phase_events, key=lambda x: x.sort_order):
                feed.append({
                    "id": f"{eng.id}:{p.id}",
                    "engagement_id": eng.id,
                    "title": f"{eng.name} ({eng.client_name})",
                    "description": eng.description,
                    "start": p.planned_start,
                    "end": p.planned_end,
                    "type": "engagement",
                    "color": "purple",
                    "status": eng.status,
                    "phase": p.phase_name,
                    "phase_sort_order": p.sort_order,
                    "engagement_start": eng.start_date,
                    "engagement_end": eng.end_date,
                    "assigned_users": assigned,
                })
        else:
            feed.append({
                "id": eng.id,
                "engagement_id": eng.id,
                "title": f"{eng.name} ({eng.client_name})",
                "description": eng.description,
                "start": eng.start_date,
                "end": eng.end_date,
                "type": "engagement",
                "color": "purple",
                "status": eng.status,
                "phase": None,
                "engagement_start": eng.start_date,
                "engagement_end": eng.end_date,
                "assigned_users": assigned,
            })

    return feed


# ── iCal subscribe feed ───────────────────────────────────────────────
# A per-user secret URL (GET /calendar/feed/{feed_token}.ics) that Outlook /
# Google / Apple Calendar poll. Contents and the token scheme are described
# in utils/calendar_feed.py.

def _token_status(row: Optional[CalendarFeedToken]) -> dict:
    if row is None:
        return {"active": False, "hide_client_names": False, "issued_at": None, "last_used_at": None}
    return {"active": True, "hide_client_names": bool(row.hide_client_names),
            "issued_at": row.issued_at, "last_used_at": row.last_used_at}


async def _own_feed_token(db: AsyncSession, user: User) -> Optional[CalendarFeedToken]:
    return (await db.execute(
        select(CalendarFeedToken).where(CalendarFeedToken.user_id == user.id)
    )).scalar_one_or_none()


@router.get("/feed-token", response_model=FeedTokenStatus)
async def get_feed_token(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Whether the caller has a subscribe-feed URL, and its settings. The
    token itself can't be read back: only its hash is stored."""
    return _token_status(await _own_feed_token(db, current_user))


@router.post("/feed-token", response_model=FeedTokenCreated, status_code=status.HTTP_201_CREATED)
async def create_feed_token(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create the caller's subscribe-feed token, or regenerate it (the old
    URL stops working at once). The token is in this response only. Needs
    calendar_view, like the calendar itself."""
    if not await has_global_permission(current_user, Permission.CALENDAR_VIEW, db):
        raise permission_denied(Permission.CALENDAR_VIEW, "subscribe to the calendar")
    raw, digest = calendar_feed.new_token()
    row = await _own_feed_token(db, current_user)
    regenerated = row is not None
    if row is None:
        row = CalendarFeedToken(user_id=current_user.id, created_by=current_user.id)
        db.add(row)
    row.token_hash = digest
    row.issued_at = utcnow()
    row.last_used_at = None
    row.updated_by = current_user.id
    await db.commit()
    await db.refresh(row)
    # A long-lived bearer secret, like an API token: on the security log.
    await record_security_event("calendar_feed_created", request=request, user=current_user,
                                details={"regenerated": regenerated})
    return {**_token_status(row), "token": raw, "path": f"/calendar/feed/{raw}.ics"}


@router.put("/feed-token", response_model=FeedTokenStatus)
async def update_feed_token(
    body: FeedTokenUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change the feed's settings (hide client names); the URL stays the same."""
    row = await _own_feed_token(db, current_user)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No calendar feed to update")
    row.hide_client_names = body.hide_client_names
    row.updated_by = current_user.id
    await db.commit()
    await db.refresh(row)
    return _token_status(row)


@router.delete("/feed-token", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_feed_token(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke the caller's subscribe-feed URL. Subscribed calendars stop
    updating (the URL answers 404)."""
    row = await _own_feed_token(db, current_user)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No calendar feed to revoke")
    await db.delete(row)
    await db.commit()
    await record_security_event("calendar_feed_revoked", request=request, user=current_user)
    return None


_FEED_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@router.get(
    "/feed/{feed_token}.ics",
    response_class=Response,
    responses={200: {"content": {"text/calendar": {}}, "description": "An iCalendar (RFC 5545) feed"}},
)
@limiter.limit("60/minute")
async def get_ical_feed(
    request: Request,
    feed_token: str,
    tz: Optional[str] = Query(None, max_length=64, description="IANA zone the wall-clock times are in; "
                              "timed events are then sent as UTC. Without it they are floating local times."),
    db: AsyncSession = Depends(get_db),
):
    """The iCal subscribe feed (public: the secret token in the path is the
    credential). Built on every fetch from what the token's owner can see
    now: their engagements, shared events and out-of-office blocks. Any bad,
    revoked or regenerated token, a disabled owner, or an owner who no
    longer holds calendar_view is a 404."""
    if not calendar_feed.well_formed(feed_token):
        raise _FEED_NOT_FOUND
    digest = calendar_feed.hash_token(feed_token)
    row = (await db.execute(
        select(CalendarFeedToken).where(CalendarFeedToken.token_hash == digest)
    )).scalar_one_or_none()
    if row is None or not calendar_feed.hashes_match(row.token_hash, feed_token):
        raise _FEED_NOT_FOUND
    owner = (await db.execute(select(User).where(User.id == row.user_id))).scalar_one_or_none()
    if owner is None or not owner.is_active:
        raise _FEED_NOT_FOUND
    if not await has_global_permission(owner, Permission.CALENDAR_VIEW, db):
        raise _FEED_NOT_FOUND

    now = utcnow()
    body = await calendar_feed.build_feed(
        db, owner, hide_client_names=bool(row.hide_client_names), tz=calendar_feed.parse_tz(tz), now=now)
    # Last-used, for the Subscribe dialog; at most every 10 minutes so a
    # client polling often doesn't write on each fetch.
    if row.last_used_at is None or (now - row.last_used_at).total_seconds() > 600:
        row.last_used_at = now
        await db.commit()
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="redwire.ics"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.get("/team-availability", response_model=list[TeamMemberAvailability])
async def get_team_availability(
    start: datetime = Query(..., alias="start_date"),
    end: datetime = Query(..., alias="end_date"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get all active users with their engagement load for a date range."""
    has_perm = await has_global_permission(current_user, Permission.CALENDAR_VIEW, db)
    if not has_perm:
        raise permission_denied(Permission.CALENDAR_VIEW, "view team availability")

    # Calendar times are wall-clock values with no zone (as entered); the
    # client sends ranges the same way. A zone, if sent, is dropped.
    start_naive = wall_clock(start)
    end_naive = wall_clock(end)

    # Get all active users
    users_result = await db.execute(
        select(User).where(User.is_active == True).order_by(User.full_name, User.username)
    )
    all_users = users_result.scalars().all()

    # Get all engagements overlapping with the range
    eng_query = (
        select(Engagement)
        .options(selectinload(Engagement.assigned_users))
        .where(
            Engagement.start_date <= end_naive,
            or_(
                Engagement.end_date >= start_naive,
                Engagement.end_date.is_(None)
            )
        )
    )
    # GHSA-fpj5-2p59-xq8r: scope to assignments unless VIEW_ALL_ENGAGEMENTS.
    can_view_all = sees_every_engagement(current_user) or await has_global_permission(
        current_user, Permission.VIEW_ALL_ENGAGEMENTS, db
    )
    if not can_view_all:
        eng_query = (
            eng_query
            .join(EngagementAssignment, EngagementAssignment.engagement_id == Engagement.id)
            .where(EngagementAssignment.user_id == current_user.id)
        )
    eng_result = await db.execute(eng_query)
    engagements = eng_result.scalars().all()

    # Get OOO events overlapping with the range
    ooo_query = select(CalendarEvent).where(
        CalendarEvent.event_type == "OOO",
        CalendarEvent.start_time <= end_naive,
        CalendarEvent.end_time >= start_naive
    )
    ooo_result = await db.execute(ooo_query)
    ooo_events = ooo_result.scalars().all()

    # Get all user skills
    skills_result = await db.execute(
        select(UserSkill)
        .options(selectinload(UserSkill.skill).selectinload(Skill.category))
    )
    all_user_skills = skills_result.scalars().all()
    user_skills_map: dict = {u.id: [] for u in all_users}
    for us in all_user_skills:
        if us.user_id in user_skills_map:
            user_skills_map[us.user_id].append({
                "skill_id": us.skill_id,
                "skill_name": us.skill.name,
                "category_id": us.skill.category_id,
                "category_name": us.skill.category.name,
                "level": us.level,
            })

    # Build user -> engagements map
    user_eng_map: dict = {u.id: [] for u in all_users}
    for eng in engagements:
        for u in eng.assigned_users:
            if u.id in user_eng_map:
                user_eng_map[u.id].append({
                    "id": eng.id,
                    "name": eng.name,
                    "client_name": eng.client_name,
                    "start_date": eng.start_date.isoformat() if eng.start_date else None,
                    "end_date": eng.end_date.isoformat() if eng.end_date else None,
                    "status": eng.status.value if hasattr(eng.status, 'value') else eng.status,
                    "engagement_type": eng.engagement_type,
                })

    # Build user -> OOO events map
    user_ooo_map: dict = {u.id: [] for u in all_users}
    for ooo in ooo_events:
        if ooo.created_by in user_ooo_map:
            user_ooo_map[ooo.created_by].append({
                "id": ooo.id,
                "title": ooo.title,
                "start_time": ooo.start_time.isoformat(),
                "end_time": ooo.end_time.isoformat(),
            })

    result = []
    for user in all_users:
        result.append({
            "user": {
                "id": user.id,
                "username": user.username,
                "full_name": user.full_name,
                "role": user.role.value if hasattr(user.role, 'value') else user.role,
                "profile_photo": user.profile_photo,
            },
            "engagements": user_eng_map.get(user.id, []),
            "engagement_count": len(user_eng_map.get(user.id, [])),
            "ooo_events": user_ooo_map.get(user.id, []),
            "user_skills": user_skills_map.get(user.id, []),
        })

    return result


@router.get("/auto-assign", response_model=list[AssignSuggestion])
async def auto_assign_users(
    start: datetime = Query(..., alias="start_date"),
    end: datetime = Query(..., alias="end_date"),
    count: int = Query(3, ge=1, le=20),
    exclude_busy: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Suggest the most available users for a date range."""
    # Assignable CALENDAR_VIEW, matching the other calendar reads (was a
    # hardcoded admin/team-lead role gate). Same roster/availability data class
    # as /team-availability, which is already CALENDAR_VIEW.
    if not await has_global_permission(current_user, Permission.CALENDAR_VIEW, db):
        raise permission_denied(Permission.CALENDAR_VIEW, "get auto-assign suggestions")

    # Calendar times are wall-clock values with no zone (as entered); the
    # client sends ranges the same way. A zone, if sent, is dropped.
    start_naive = wall_clock(start)
    end_naive = wall_clock(end)

    # Get all active users
    users_result = await db.execute(
        select(User).where(User.is_active == True)
    )
    all_users = users_result.scalars().all()

    # Get overlapping engagements with assigned users. A completed one is
    # no longer load, even if its planned end date is still ahead.
    eng_query = (
        select(Engagement)
        .options(selectinload(Engagement.assigned_users))
        .where(
            Engagement.start_date <= end_naive,
            or_(
                Engagement.end_date >= start_naive,
                Engagement.end_date.is_(None)
            ),
            Engagement.status != status_roles.ENGAGEMENT_TERMINAL,
        )
    )
    # Same scope as /team-availability (GHSA-fpj5-2p59-xq8r): the response
    # names each engagement, so only ones the caller may see.
    can_view_all = sees_every_engagement(current_user) or await has_global_permission(
        current_user, Permission.VIEW_ALL_ENGAGEMENTS, db
    )
    if not can_view_all:
        eng_query = (
            eng_query
            .join(EngagementAssignment, EngagementAssignment.engagement_id == Engagement.id)
            .where(EngagementAssignment.user_id == current_user.id)
        )
    eng_result = await db.execute(eng_query)
    engagements = eng_result.scalars().all()

    # Get OOO events overlapping with the range
    ooo_query = select(CalendarEvent).where(
        CalendarEvent.event_type == "OOO",
        CalendarEvent.start_time <= end_naive,
        CalendarEvent.end_time >= start_naive
    )
    ooo_result = await db.execute(ooo_query)
    ooo_events = ooo_result.scalars().all()

    # Build set of user IDs who have OOO during this period
    users_with_ooo = set()
    user_ooo_map: dict = {}
    for ooo in ooo_events:
        users_with_ooo.add(ooo.created_by)
        if ooo.created_by not in user_ooo_map:
            user_ooo_map[ooo.created_by] = []
        user_ooo_map[ooo.created_by].append({
            "id": ooo.id,
            "title": ooo.title,
            "start_time": ooo.start_time.isoformat(),
            "end_time": ooo.end_time.isoformat(),
        })

    # Count overlapping engagements per user
    user_overlap: dict = {u.id: [] for u in all_users}
    for eng in engagements:
        for u in eng.assigned_users:
            if u.id in user_overlap:
                user_overlap[u.id].append({
                    "id": eng.id,
                    "name": eng.name,
                    "client_name": eng.client_name,
                    "start_date": eng.start_date.isoformat() if eng.start_date else None,
                    "end_date": eng.end_date.isoformat() if eng.end_date else None,
                    "status": eng.status.value if hasattr(eng.status, 'value') else eng.status,
                })

    suggestions = []
    for user in all_users:
        overlapping = user_overlap.get(user.id, [])
        has_ooo = user.id in users_with_ooo

        # Skip users who are OOO or busy (when exclude_busy is set)
        if has_ooo:
            continue  # Always exclude OOO users from auto-assign
        if exclude_busy and len(overlapping) > 0:
            continue

        suggestions.append({
            "user": {
                "id": user.id,
                "username": user.username,
                "full_name": user.full_name,
                "role": user.role.value if hasattr(user.role, 'value') else user.role,
                "profile_photo": user.profile_photo,
            },
            "overlapping_count": len(overlapping),
            "engagements": overlapping,
            "ooo_events": user_ooo_map.get(user.id, []),
        })

    # Sort by fewest overlapping engagements
    suggestions.sort(key=lambda x: x["overlapping_count"])

    return suggestions[:count]
