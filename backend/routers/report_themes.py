from fastapi import APIRouter, Depends, HTTPException, status
from auth.rbac import permission_denied
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
import logging

from database import get_db
from models.user import User, UserRole
from models.permission import Permission
from auth.permissions import has_global_permission, holds_every_global_permission
from models.report_theme import ReportTheme
from schemas.report_theme import ReportThemeCreate, ReportThemeUpdate, ReportThemeResponse
from auth.dependencies import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/report-themes", tags=["report-themes"])


async def _check_manage_permission(user: User, db: AsyncSession):
    """Gate report-theme management on the assignable MANAGE_REPORT_THEMES global
    permission (3-tier) rather than a hardcoded role, so it can be delegated via a
    group grant. ADMIN passes automatically; READ_ONLY_ADMIN no longer writes."""
    if not await has_global_permission(user, Permission.MANAGE_REPORT_THEMES, db):
        raise permission_denied(Permission.MANAGE_REPORT_THEMES, "manage report themes")


def _check_default_flag_permission(user: User, is_default: bool):
    """GHSA-3m9c-7f84-9cm2: only administrators may flip the platform default
    theme. The default row is consumed as a single fallback by every
    engagement that doesn't pin its own theme, so allowing TEAM_LEAD to take
    it over lets one team's manager rewrite every other team's deliverable.
    """
    if is_default and not holds_every_global_permission(user):
        logger.warning(
            "Blocked is_default takeover attempt by user %s (role=%s)",
            user.id, user.role,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators may set the platform default report theme.",
        )


@router.get("", response_model=List[ReportThemeResponse])
async def list_report_themes(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all report themes."""
    result = await db.execute(
        select(ReportTheme).order_by(ReportTheme.name)
    )
    return result.scalars().all()


@router.get("/{theme_id}", response_model=ReportThemeResponse)
async def get_report_theme(
    theme_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific report theme."""
    result = await db.execute(
        select(ReportTheme).where(ReportTheme.id == theme_id)
    )
    theme = result.scalar_one_or_none()
    if not theme:
        raise HTTPException(status_code=404, detail="Report theme not found")
    return theme


@router.post("", response_model=ReportThemeResponse, status_code=status.HTTP_201_CREATED)
async def create_report_theme(
    data: ReportThemeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new report theme. Admin/Team Lead only."""
    await _check_manage_permission(current_user, db)
    _check_default_flag_permission(current_user, bool(data.is_default))

    # If marking as default, unset other defaults
    if data.is_default:
        await _unset_defaults(db)

    theme = ReportTheme(
        **data.model_dump(),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(theme)
    await db.commit()
    await db.refresh(theme)
    return theme


@router.put("/{theme_id}", response_model=ReportThemeResponse)
async def update_report_theme(
    theme_id: str,
    data: ReportThemeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a report theme. Admin/Team Lead only."""
    await _check_manage_permission(current_user, db)
    update_data = data.model_dump(exclude_unset=True)
    _check_default_flag_permission(current_user, bool(update_data.get("is_default")))

    result = await db.execute(
        select(ReportTheme).where(ReportTheme.id == theme_id)
    )
    theme = result.scalar_one_or_none()
    if not theme:
        raise HTTPException(status_code=404, detail="Report theme not found")

    # If marking as default, unset other defaults
    if update_data.get("is_default"):
        await _unset_defaults(db, exclude_id=theme_id)

    for key, value in update_data.items():
        setattr(theme, key, value)

    theme.updated_by = current_user.id
    await db.commit()
    await db.refresh(theme)
    return theme


@router.delete("/{theme_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report_theme(
    theme_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a report theme. Admin/Team Lead only."""
    await _check_manage_permission(current_user, db)

    result = await db.execute(
        select(ReportTheme).where(ReportTheme.id == theme_id)
    )
    theme = result.scalar_one_or_none()
    if not theme:
        raise HTTPException(status_code=404, detail="Report theme not found")

    # GHSA-3m9c-7f84-9cm2 follow-up: refuse to delete the system-owned
    # theme. It's the last-resort fallback the report generator uses
    # when no user-created default exists; letting an admin delete it
    # (intentionally or accidentally) breaks every engagement that
    # relies on the fallback path.
    if theme.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This is the system-owned default theme and cannot be "
                "deleted. You can clear its 'is_default' flag on another "
                "theme to unpin it, but the system theme remains as the "
                "generator's ultimate fallback."
            ),
        )

    await db.delete(theme)
    await db.commit()
    return None


async def _unset_defaults(db: AsyncSession, exclude_id: str = None):
    """Unset is_default on all themes (optionally except one)."""
    query = select(ReportTheme).where(ReportTheme.is_default == True)
    if exclude_id:
        query = query.where(ReportTheme.id != exclude_id)
    result = await db.execute(query)
    for theme in result.scalars().all():
        theme.is_default = False
    # Flush now: the one-default index is checked row by row, so the old
    # default must be cleared before the new one is written.
    await db.flush()
