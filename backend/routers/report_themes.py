from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
import asyncio
import base64
import logging

from database import get_db
from models.user import User
from models.permission import Permission
from auth.permissions import holds_every_global_permission, require_global_permission
from models.report_theme import ReportTheme
from schemas.report_theme import (
    ReportThemeCreate, ReportThemeUpdate, ReportThemeResponse,
    ThemeDeriveResponse, ThemePreviewRequest, ThemePreviewResponse,
)
from auth.dependencies import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/report-themes", tags=["report-themes"])

# One theme preview at a time per worker (docs/report-engine-weasyprint.md
# 8.5). A preview is small (about six pages, ~2 s, under ~150 MB) and does
# not take the cross-worker report render slot: a long report must not make
# the editor wait, and the editor must not delay a report.
_PREVIEW_LOCK = asyncio.Lock()
PREVIEW_WAIT_S = 20

_V2_KEYS = ("brand_color", "font_pair", "cover_style", "density", "advanced")


def _v2_values(src) -> dict:
    get = src.get if isinstance(src, dict) else (lambda k: getattr(src, k, None))
    return {k: get(k) for k in _V2_KEYS}


def _response(theme: ReportTheme) -> ReportThemeResponse:
    """The theme plus its contrast warnings (v2 values)."""
    from utils.reports.tokens import theme_token_set
    out = ReportThemeResponse.model_validate(theme)
    try:
        out.warnings = theme_token_set(theme).warnings
    except Exception:  # a warning list must never break reading a theme
        logger.warning("theme %s: token derivation failed", theme.id, exc_info=True)
    return out


def _fill_v2_defaults(values: dict) -> dict:
    """A theme saved without some v2 choices gets them from its old columns
    (section 8.3), so an API client that only knows the old fields still
    gets a coherent new-engine look. Always schema_version 2."""
    from utils.reports.tokens import legacy_theme_to_v2
    missing = [k for k in _V2_KEYS if values.get(k) is None]
    if missing:
        mapped = legacy_theme_to_v2(values)
        mapped["cover_style"] = mapped.pop("cover_template")
        for k in missing:
            values[k] = mapped[k]
    values["schema_version"] = 2
    return values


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
    """Get a specific report theme (with contrast warnings for its look)."""
    result = await db.execute(
        select(ReportTheme).where(ReportTheme.id == theme_id)
    )
    theme = result.scalar_one_or_none()
    if not theme:
        raise HTTPException(status_code=404, detail="Report theme not found")
    return _response(theme)


@router.post("", response_model=ReportThemeResponse, status_code=status.HTTP_201_CREATED)
async def create_report_theme(
    data: ReportThemeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new report theme. Admin/Team Lead only."""
    await require_global_permission(Permission.MANAGE_REPORT_THEMES, current_user, db, "manage report themes")
    _check_default_flag_permission(current_user, bool(data.is_default))

    # If marking as default, unset other defaults
    if data.is_default:
        await _unset_defaults(db)

    theme = ReportTheme(
        **_fill_v2_defaults(data.model_dump()),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(theme)
    await db.commit()
    await db.refresh(theme)
    return _response(theme)


@router.put("/{theme_id}", response_model=ReportThemeResponse)
async def update_report_theme(
    theme_id: str,
    data: ReportThemeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a report theme. Admin/Team Lead only."""
    await require_global_permission(Permission.MANAGE_REPORT_THEMES, current_user, db, "manage report themes")
    update_data = data.model_dump(exclude_unset=True)

    result = await db.execute(
        select(ReportTheme).where(ReportTheme.id == theme_id)
    )
    theme = result.scalar_one_or_none()
    if not theme:
        raise HTTPException(status_code=404, detail="Report theme not found")
    # Only making a theme the default is gated: re-sending the flag it
    # already has (the editor sends the whole form) is no change.
    _check_default_flag_permission(current_user, bool(update_data.get("is_default")) and not theme.is_default)

    # If marking as default, unset other defaults
    if update_data.get("is_default"):
        await _unset_defaults(db, exclude_id=theme_id)

    for key, value in update_data.items():
        setattr(theme, key, value)
    if (theme.schema_version or 1) < 2:
        # A row the migration never saw (or a v1 row): settle its v2 values.
        filled = _fill_v2_defaults({c.name: getattr(theme, c.name) for c in ReportTheme.__table__.columns})
        for k in _V2_KEYS + ("schema_version",):
            setattr(theme, k, filled[k])

    theme.updated_by = current_user.id
    await db.commit()
    await db.refresh(theme)
    return _response(theme)


@router.post("/derive", response_model=ThemeDeriveResponse)
async def derive_theme_tokens(
    data: ThemePreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Design tokens and contrast warnings for unsaved theme values. The
    editor uses this so the derivation has one implementation (tokens.py).
    Invalid ``advanced`` overrides are refused with 422 by the schema."""
    await require_global_permission(Permission.MANAGE_REPORT_THEMES, current_user, db, "manage report themes")
    from utils.reports.tokens import derive_tokens
    ts = derive_tokens(_v2_values(data.model_dump()))
    return ThemeDeriveResponse(tokens=ts.tokens, warnings=ts.warnings, choices=ts.choices)


@router.post("/preview", response_model=ThemePreviewResponse)
async def preview_theme(
    data: ThemePreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Real pages of a built-in fictional sample, rendered with these unsaved
    theme values through the paged engine and returned as WebP images
    (docs/report-engine-weasyprint.md 8.5). One at a time per worker; a
    request that waits too long gets 503 with Retry-After."""
    await require_global_permission(Permission.MANAGE_REPORT_THEMES, current_user, db, "manage report themes")
    from utils.reports.isolated import RenderError
    from utils.reports.theme_preview import render_preview
    from utils.reports.tokens import derive_tokens

    profile = None
    if data.marking_profile_id:
        from models.marking_profile import MarkingProfile
        profile = (await db.execute(
            select(MarkingProfile).where(MarkingProfile.id == data.marking_profile_id)
        )).scalar_one_or_none()
        if profile is None:
            raise HTTPException(status_code=404, detail="Marking profile not found")

    values = data.model_dump(exclude={"marking_profile_id"})
    try:
        await asyncio.wait_for(_PREVIEW_LOCK.acquire(), timeout=PREVIEW_WAIT_S)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Another preview is being built. Try again in a moment.",
                            headers={"Retry-After": "3"})
    try:
        result = await asyncio.to_thread(render_preview, values, profile)
    except RenderError as exc:
        logger.warning("theme preview failed (%s): %s", exc.kind, exc.message)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="The preview could not be built with these settings.")
    finally:
        _PREVIEW_LOCK.release()

    pages = [{"number": p["number"], "width": p["width"], "height": p["height"],
              "image": "data:image/webp;base64," + base64.b64encode(p["webp"]).decode("ascii")}
             for p in result["pages"]]
    return ThemePreviewResponse(pages=pages, page_count=result["page_count"],
                                warnings=derive_tokens(_v2_values(values)).warnings,
                                render_ms=result["render_ms"])


@router.delete("/{theme_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report_theme(
    theme_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a report theme. Admin/Team Lead only."""
    await require_global_permission(Permission.MANAGE_REPORT_THEMES, current_user, db, "manage report themes")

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
