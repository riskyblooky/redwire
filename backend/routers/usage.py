"""Anonymous feature-usage analytics.

``/usage``: the browser reads whether analytics is on and posts batches of
(feature name, VIEW|CLICK, count). Who sent them is used only to count
different people, anonymised; see utils/usage_analytics.py.

``/admin/usage``: the Usage admin tab. Reading needs VIEW_USAGE_ANALYTICS;
settings and purge need MANAGE_SITE_SETTINGS. Under /admin/, so changes are
recorded in the Security Center audit trail automatically.
"""

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.permissions import has_global_permission, require_global_permission
from database import get_db
from models.permission import Permission
from models.user import User
from rate_limit import limiter
from utils import usage_analytics as ua

import schemas.usage as us

router = APIRouter(prefix="/usage", tags=["usage"])
admin_router = APIRouter(prefix="/admin/usage", tags=["usage"])


@router.get("/config", response_model=us.UsageConfig)
async def usage_config(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Whether the browser should collect and send usage counts."""
    return {"enabled": await ua.is_enabled(db)}


@router.post("/events", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("120/minute")
async def usage_events(
    request: Request, body: us.UsageEventBatch,
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    """Add a batch of counts. Always 204: unknown or malformed names are
    dropped, and nothing is kept while analytics is off. API tokens are
    ignored (this is for the web app)."""
    if getattr(request.state, "api_token_permission", None) or not await ua.is_enabled(db):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    keys = ua.accept(e.model_dump() for e in body.events)
    if keys:
        await ua.count_person(current_user.id, keys)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _viewer(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> User:
    if not await has_global_permission(current_user, Permission.MANAGE_SITE_SETTINGS, db):
        await require_global_permission(Permission.VIEW_USAGE_ANALYTICS, current_user, db)
    return current_user


async def _manager(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> User:
    await require_global_permission(Permission.MANAGE_SITE_SETTINGS, current_user, db)
    return current_user


@admin_router.get("/summary", response_model=us.UsageSummary)
async def usage_summary(
    days: int = Query(30, ge=1, le=730),
    current_user: User = Depends(_viewer), db: AsyncSession = Depends(get_db),
):
    """Per feature: events, last day used, 12 weekly totals and how many
    different people (no names). Counts from the last minute may not be in
    yet."""
    await ua.flush_into(db)  # this worker's last minute; the other's lands within a minute
    out = await ua.summary(db, days)
    return {"enabled": await ua.is_enabled(db), **out}


@admin_router.get("/settings", response_model=us.UsageSettings)
async def usage_settings(current_user: User = Depends(_viewer), db: AsyncSession = Depends(get_db)):
    """Whether analytics is on and how many days of counts are kept."""
    return await ua.get_settings(db)


@admin_router.put("/settings", response_model=us.UsageSettings)
async def update_usage_settings(
    body: us.UsageSettingsUpdate,
    current_user: User = Depends(_manager), db: AsyncSession = Depends(get_db),
):
    """Switch analytics on or off, or change how many days of counts are kept
    (0 keeps everything)."""
    return await ua.save_settings(db, body.model_dump(exclude_unset=True), current_user.id)


@admin_router.post("/purge", response_model=us.UsagePurged)
async def purge_usage_data(current_user: User = Depends(_manager), db: AsyncSession = Depends(get_db)):
    """Delete every collected count and people sketch."""
    return {"deleted_rows": await ua.purge(db)}
