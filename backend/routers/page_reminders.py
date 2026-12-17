"""Page reminders: the banner an admin can put on each engagement tab and
on the main list pages (utils/page_reminders.py has the slot list).

Anyone signed in reads the enabled reminders (one request for every slot,
cached briefly per worker); the full settings need manage_site_settings
(read-only admins may view them) and writes need it outright. Writes are
audit-logged.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user, require_global_perm, require_global_perm_read
from database import get_db
from models.permission import Permission
from models.user import User
from schemas.page_reminders import (
    PageReminderSettingsResponse,
    PageReminderSettingsUpdate,
    PageRemindersResponse,
)
from utils import page_reminders as R
from utils.collaboration import create_activity_log
from utils.partial_update import sent_fields

router = APIRouter(prefix="/page-reminders", tags=["page-reminders"])


async def _settings(db: AsyncSession) -> dict:
    current = await R.all_reminders(db)
    slots = []
    for key, (label, group) in R.SLOTS.items():
        d = R.DEFAULTS[key]
        slots.append({"key": key, "label": label, "group": group, **current[key],
                      "default_title": d["title"], "default_text": d["text"],
                      "default_tone": d["tone"], "default_enabled": d["enabled"]})
    return {"slots": slots, "text_max": R.TEXT_MAX, "title_max": R.TITLE_MAX}


@router.get("", response_model=PageRemindersResponse)
async def read_page_reminders(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The reminders switched on, by slot key (slots that are off or empty
    are left out)."""
    return {"reminders": await R.enabled_reminders(db)}


@router.get("/settings", response_model=PageReminderSettingsResponse,
            dependencies=[Depends(require_global_perm_read(Permission.MANAGE_SITE_SETTINGS))])
async def read_page_reminder_settings(db: AsyncSession = Depends(get_db)):
    """Every slot with its toggle, title, text, tone and defaults."""
    return await _settings(db)


@router.put("/settings", response_model=PageReminderSettingsResponse,
            dependencies=[Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))])
async def update_page_reminder_settings(
    payload: PageReminderSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change some slots: only the slots and fields sent change. An unknown
    slot is a 400 and nothing is saved."""
    unknown = set(payload.reminders) - set(R.SLOTS)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown reminder slot: {', '.join(sorted(unknown))}")
    current = await R.all_reminders(db)
    changes = []
    for key, upd in payload.reminders.items():
        slot = current[key]
        label = f"{R.SLOTS[key][1].rstrip('s').lower()} {R.SLOTS[key][0]}"
        # Every field of a slot has a value (a cleared text is ""), so null is a 400.
        fields = sent_fields(upd, required=("enabled", "title", "text", "tone"))
        changed = [f for f, v in fields.items() if slot[f] != v]
        if not changed:
            continue
        if "enabled" in changed:
            changes.append(f"{label} {'on' if fields['enabled'] else 'off'}")
        rest = [f for f in changed if f != "enabled"]
        if rest:
            changes.append(f"{label} {', '.join(rest)} changed")
        slot.update(fields)
    if changes:
        await R.save_reminders(db, current, current_user.id)
        await db.commit()
        R.invalidate()
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_page_reminders",
            resource_type="auth_setting", resource_id=R.SETTING_KEY, resource_name="Page reminders",
            details="Page reminders: " + "; ".join(changes),
        )
    return await _settings(db)
