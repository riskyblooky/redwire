"""The caller's own UI preferences (users.ui_preferences): sidebar pins and
the first-run setup checklist's dismissal. Anyone signed in reads and writes
their own; nothing here is visible to other users."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from database import get_db
from models.user import User
from schemas.ui_preferences import UiPreferencesResponse, UiPreferencesUpdate
from utils.partial_update import sent_fields
from utils.ui_preferences import read_ui_preferences

router = APIRouter(prefix="/users/me/preferences", tags=["users"])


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
    prefs = read_ui_preferences(current_user.ui_preferences)
    prefs.update(sent)
    # A fresh dict so SQLAlchemy sees the JSON column change.
    stored = read_ui_preferences(prefs)
    current_user.ui_preferences = stored
    await db.commit()
    return stored
