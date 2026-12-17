"""The caller's own UI preferences (users.ui_preferences): sidebar pins and
the first-run setup checklist's dismissal. Anyone signed in reads and writes
their own; nothing here is visible to other users.

Every write re-reads the stored preferences under a row lock, so two saves
(two browsers, two tabs) can't interleave and drop one another's change.
List edits that can race (pins, collapsed sections) go through
POST /users/me/preferences/ops as operations applied to the list as stored, never as a whole list from a
client's cached copy."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from database import get_db
from models.user import User
from schemas.ui_preferences import UiPreferencesOps, UiPreferencesResponse, UiPreferencesUpdate
from utils.partial_update import sent_fields
from utils.ui_preferences import PinLimitReached, apply_ui_preference_ops, read_ui_preferences

router = APIRouter(prefix="/users/me/preferences", tags=["users"])


async def _locked_preferences(user: User, db: AsyncSession):
    """The caller's stored preferences as committed now, with their user row
    locked until this request commits."""
    return (await db.execute(
        select(User.ui_preferences).where(User.id == user.id).with_for_update()
    )).scalar_one_or_none()


@router.get("", response_model=UiPreferencesResponse)
async def get_my_preferences(current_user: User = Depends(get_current_user)):
    """Your UI preferences (defaults when none were saved)."""
    return read_ui_preferences(current_user.ui_preferences)


@router.put("", response_model=UiPreferencesResponse)
async def update_my_preferences(
    body: UiPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Replace the preferences that were sent; the rest are kept. Pins are
    de-duplicated on (kind, key), first one wins."""
    sent = sent_fields(body, required=tuple(UiPreferencesUpdate.model_fields))
    prefs = read_ui_preferences(await _locked_preferences(current_user, db))
    prefs.update(sent)
    # A fresh dict so SQLAlchemy sees the JSON column change.
    stored = read_ui_preferences(prefs)
    current_user.ui_preferences = stored
    await db.commit()
    return stored


@router.post("/ops", response_model=UiPreferencesResponse)
async def apply_preference_ops(
    body: UiPreferencesOps,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Apply list operations (pin add / remove / relabel / move, collapse a
    sidebar section) in order to the preferences as stored now. Each is
    idempotent; adding to a full pin list is refused (409) and nothing in
    the request is saved."""
    prefs = read_ui_preferences(await _locked_preferences(current_user, db))
    try:
        stored = apply_ui_preference_ops(prefs, body.ops)
    except PinLimitReached as e:
        # Nothing was changed; the row lock goes with the request's session.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    current_user.ui_preferences = stored
    await db.commit()
    return stored
