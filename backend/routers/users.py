import logging
from rate_limit import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, File, UploadFile
from auth.rbac import permission_denied
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from typing import Optional
from database import get_db
from models.user import User
from schemas.user import UserResponse, UserSummary, UserUpdate, UserPasswordUpdate, ALLOWED_THEMES, ALLOWED_PALETTES
from auth.dependencies import get_current_user
from auth.permissions import has_global_permission
from models.permission import Permission
from auth.password import get_password_hash_async, verify_password_async
from utils.uploads import read_upload_capped, MAX_PROFILE_PHOTO_BYTES
from utils import storage_tx
from utils.profile_photos import MIME_BY_EXT, photo_key, photo_value

logger = logging.getLogger(__name__)


from utils.security_events import record_security_event

from schemas.work_queue import MyQueue

router = APIRouter(prefix="/users", tags=["users"])


# GHSA-h77m-pjqc-5cm3: profile-photo upload hardening.
# Allow-list, size cap, and magic-byte sniff so a client can never
# store an executable extension or HTML body as a profile photo.
_ALLOWED_PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def _sniff_image_ext(head: bytes) -> "str | None":
    """Return a canonical image extension (with leading dot) if ``head``
    starts with a known image signature. None otherwise.
    """
    if not head:
        return None
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return ".gif"
    # WebP: 'RIFF' .... 'WEBP'
    if len(head) >= 12 and head[0:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None

async def _reloaded(db: AsyncSession, user_id: str) -> User:
    """The user as UserResponse reads it, after a commit: a plain refresh
    leaves groups (lazy="raise") and column properties unloaded."""
    return (await db.execute(
        select(User).options(selectinload(User.groups)).where(User.id == user_id)
        .execution_options(populate_existing=True))).scalar_one()


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(
    current_user: User = Depends(get_current_user)
):
    """Get current user information."""
    return current_user

@router.get("/me/queue", response_model=MyQueue)
async def get_my_queue(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What is waiting on the caller, counted per group with the first five
    of each: findings in a review status they'd be asked to review (member
    of the engagement with finding_view, not the author, not yet answered),
    unread mentions, engagements they're assigned to that end within seven
    days, and, for a template curator, submissions waiting in the libraries
    they manage (null otherwise). Every group is scoped like its own pages."""
    from utils.work_queue import my_queue
    return await my_queue(db, current_user)


@router.get("/me/permissions", response_model=list[str])
async def get_my_global_permissions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The caller's effective global permissions — exactly what
    has_global_permission enforces (ADMIN: all; READ_ONLY_ADMIN: the view
    permissions plus group grants; everyone else, TEAM_LEAD included: group
    grants), so the UI never offers an action the API will refuse."""
    from auth.permissions import global_permission_set
    return sorted(await global_permission_set(current_user, db))


# In-memory throttle: only write last_active once per user per interval, even if
# multiple tabs send heartbeats. Reset on process restart (fine — it's a floor).
_HEARTBEAT_INTERVAL = 45  # seconds
_heartbeat_cache: dict[str, float] = {}

# Separate throttle for the resource activity-ping (per user+resource), so
# switching resources within the heartbeat window still records a ping.
_PING_INTERVAL = 30  # seconds
_ping_cache: dict[str, float] = {}

# Resources whose "actively working on it" time we track for effort metrics.
_PING_RESOURCE_TYPES = {"finding", "testcase", "asset", "note"}


from schemas.user import (
    HeartbeatBody,
)


async def _resolve_ping_engagement_id(db: AsyncSession, resource_type: str, resource_id: str) -> Optional[str]:
    """Best-effort lookup of the engagement a pinged resource belongs to, so
    pings can be aggregated per engagement. Returns None if not resolvable."""
    try:
        if resource_type == "finding":
            from models.finding import Finding
            m = Finding
        elif resource_type == "testcase":
            from models.testcase import TestCase
            m = TestCase
        elif resource_type == "asset":
            from models.asset import Asset
            m = Asset
        elif resource_type == "note":
            from models.note import Note
            m = Note
        else:
            return None
        return (await db.execute(select(m.engagement_id).where(m.id == resource_id))).scalar_one_or_none()
    except Exception:
        logger.debug("engagement lookup for %s %s failed", resource_type, resource_id, exc_info=True)
        return None


@router.post("/me/heartbeat", status_code=status.HTTP_204_NO_CONTENT)
async def activity_heartbeat(
    body: Optional[HeartbeatBody] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark the current user as actively using the app *right now*, and — if a
    resource is open — record a resource-scoped activity ping.

    The frontend sends this only while the tab is visible and the user has
    genuinely interacted recently (mouse/keyboard), so `last_active` reflects
    real activity rather than any authenticated request (which background
    polling would keep falsely fresh). When `body.resource_type`/`resource_id`
    name the record the user has open, an append-only ActivityPing is written
    (throttled per user+resource) — the substrate for time-on-task metrics.
    Both writes are throttled and best-effort.
    """
    import time as _time
    from datetime import datetime as _dt
    now = _time.monotonic()
    # The throttle caches are per worker and keyed per user (+resource);
    # bound them so a long-lived worker doesn't accumulate every key forever.
    from utils.retention import evict_stale
    evict_stale(_heartbeat_cache, now, _HEARTBEAT_INTERVAL)
    evict_stale(_ping_cache, now, _PING_INTERVAL)

    # 1. Presence: bump last_active (per-user throttle).
    if now - _heartbeat_cache.get(current_user.id, 0.0) >= _HEARTBEAT_INTERVAL:
        _heartbeat_cache[current_user.id] = now
        from sqlalchemy import update as _update
        await db.execute(_update(User).where(User.id == current_user.id).values(last_active=_dt.utcnow()))
        await db.commit()

    # 2. Effort: resource-scoped ping (per user+resource throttle).
    if body and body.resource_type in _PING_RESOURCE_TYPES and body.resource_id:
        pkey = f"{current_user.id}:{body.resource_type}:{body.resource_id}"
        if now - _ping_cache.get(pkey, 0.0) >= _PING_INTERVAL:
            _ping_cache[pkey] = now
            try:
                from models.activity_ping import ActivityPing
                eng_id = await _resolve_ping_engagement_id(db, body.resource_type, body.resource_id)
                db.add(ActivityPing(
                    user_id=current_user.id,
                    engagement_id=eng_id,
                    resource_type=body.resource_type,
                    resource_id=body.resource_id,
                ))
                await db.commit()
            except Exception:
                logger.warning("activity ping not recorded", exc_info=True)
                await db.rollback()


@router.put("/me", response_model=UserResponse)
@limiter.limit("20/minute")
async def update_current_user(
    request: Request,
    user_data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update current user profile information."""
    # Email is the password-reset identity (POST /auth/forgot-password
    # mails the reset link to this address). Changing it with only a
    # bearer token converts a stolen session into permanent account
    # takeover (GHSA-hc9w-hggj-r52w). Require the current password and,
    # if 2FA is enrolled, a TOTP code — mirroring PUT /me/password.
    email_changing = bool(user_data.email and user_data.email != current_user.email)
    if email_changing:
        # SSO/LDAP accounts authenticate via the IdP and have no
        # local hashed_password to verify against — and the IdP is
        # the owner of that attribute anyway.
        if current_user.auth_provider != "local":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Email is managed by your identity provider.",
            )
        from utils.stepup_throttle import count_stepup_attempt
        await count_stepup_attempt(current_user, request)
        if not user_data.current_password or not await verify_password_async(
            user_data.current_password, current_user.hashed_password
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password required to change email.",
            )
        if current_user.totp_enabled and current_user.totp_secret:
            from auth.totp import verify_totp_code
            if not user_data.totp_code:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Two-factor authentication code required.",
                )
            decrypted_secret = current_user.totp_secret_plain
            matched_step = verify_totp_code(
                decrypted_secret, user_data.totp_code, current_user.totp_last_timestep
            )
            if matched_step is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid or already-used two-factor authentication code",
                )
            current_user.totp_last_timestep = matched_step
        result = await db.execute(select(User).where(User.email == user_data.email))
        if result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered"
            )

    # Update fields (excluding role and is_active which are admin-only in UserUpdate).
    # current_password / totp_code are step-up inputs, never persisted.
    update_data = user_data.model_dump(
        exclude_unset=True,
        exclude={"current_password", "totp_code"},
    )

    # `profile_photo` is intentionally excluded — it is server-set by
    # POST /users/me/photo. Allowing self-service writes here would
    # turn the upload handler's pre-delete into an arbitrary-path
    # os.remove primitive.
    allowed_fields = {"email", "full_name", "theme_preference", "theme_palette", "theme_accent_custom"}
    if "theme_preference" in update_data:
        if update_data["theme_preference"] not in ALLOWED_THEMES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid theme. Allowed: {sorted(ALLOWED_THEMES)}",
            )
    if "theme_palette" in update_data:
        if update_data["theme_palette"] not in ALLOWED_PALETTES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid palette. Allowed: {sorted(ALLOWED_PALETTES)}",
            )
    if "theme_accent_custom" in update_data:
        v = update_data["theme_accent_custom"]
        if v is not None and v != "":
            import re
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid custom color. Must be hex like #a855f7.",
                )
        else:
            update_data["theme_accent_custom"] = None
    for field, value in update_data.items():
        if field in allowed_fields:
            setattr(current_user, field, value)

    if email_changing:
        # Treat email change as a credential change — end all outstanding
        # sessions and long-lived API tokens (in the same commit as the
        # change) so any other stolen bearer can't keep the attacker in.
        # GHSA-hc9w-hggj-r52w.
        from auth.sessions import end_all_sessions
        await end_all_sessions(db, current_user.id)
        # The reset identity changed: as visible in Security Center as an
        # admin editing the account.
        await record_security_event("user_updated", request=request, user=current_user, actor=current_user,
                                    reason="Email changed (self-service)", details={"fields": ["email"]})
    else:
        await db.commit()
    return await _reloaded(db, current_user.id)

@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("5/minute")
async def change_password(
    request: Request,
    password_data: UserPasswordUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Change current user password.

    If 2FA is enabled on the account, a valid TOTP code must accompany the
    request — preventing a stolen session token from being used to lock the
    real owner out. On success, all existing sessions for the user are
    revoked so the caller (and any other live session) must re-authenticate.
    """
    from auth.totp import verify_totp_code
    from utils.stepup_throttle import count_stepup_attempt

    await count_stepup_attempt(current_user, request)
    if not await verify_password_async(password_data.old_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect old password"
        )

    if current_user.totp_enabled and current_user.totp_secret:
        if not password_data.totp_code:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Two-factor authentication code required",
            )
        decrypted_secret = current_user.totp_secret_plain
        matched_step = verify_totp_code(
            decrypted_secret, password_data.totp_code, current_user.totp_last_timestep
        )
        if matched_step is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or already-used two-factor authentication code",
            )
        current_user.totp_last_timestep = matched_step

    current_user.hashed_password = await get_password_hash_async(password_data.new_password)
    from utils.account_notices import queue_security_notice
    queue_security_notice(db, current_user, "password_changed")
    # Ends API tokens too: a stolen session could have minted an rw_ token.
    from auth.sessions import end_all_sessions
    await end_all_sessions(db, current_user.id)
    await record_security_event("password_changed", request=request, user=current_user,
                                details={"forced": False})

    return None

@router.post("/me/photo", response_model=UserResponse)
async def upload_profile_photo(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Upload profile photo. GHSA-h77m-pjqc-5cm3: allow-list + magic-byte
    sniff + size cap; the stored extension comes from the sniffed image
    signature, never from the client-supplied filename.
    """
    import os
    import uuid

    # GHSA-h77m: reject any extension outside the image allow-list before
    # we read a byte of the body.
    claimed_ext = os.path.splitext(file.filename or "")[1].lower()
    if claimed_ext not in _ALLOWED_PHOTO_EXTS:
        logger.warning(
            "Refused profile photo upload from user %s: extension %r not in allow-list",
            current_user.id, claimed_ext,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Profile photo must be an image: "
                f"{', '.join(sorted(_ALLOWED_PHOTO_EXTS))}."
            ),
        )

    content = await read_upload_capped(
        file, MAX_PROFILE_PHOTO_BYTES,
        detail=f"Profile photo exceeds the {MAX_PROFILE_PHOTO_BYTES}-byte size limit.",
    )

    # GHSA-h77m: confirm the body actually IS an image; reject otherwise.
    # The stored extension comes from the sniff, not the client's claim,
    # so a renamed .html → .png never lands as .png on disk.
    sniffed_ext = _sniff_image_ext(content[:16])
    if sniffed_ext is None:
        logger.warning(
            "Refused profile photo upload from user %s: content is not a recognized image",
            current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Profile photo content is not a recognized image (PNG/JPEG/GIF/WebP).",
        )

    # Stored in the object store; the key is a fresh UUID per upload (so a
    # changed photo is a new URL and the avatar can be cached), with the
    # sniffed extension, not the client's claim. Tied to the transaction:
    # a failed commit removes the new object, and the old one is deleted
    # only once the new value is saved.
    key = f"profile_photos/{uuid.uuid4()}{sniffed_ext}"
    await storage_tx.upload(db, content, key, MIME_BY_EXT[sniffed_ext])
    storage_tx.delete_after_commit(db, photo_key(current_user.profile_photo))

    # Update user record
    current_user.profile_photo = photo_value(key)
    await db.commit()
    return await _reloaded(db, current_user.id)

@router.get("", response_model=Page[UserSummary])
async def get_users(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: listing.ListParams = Depends(listing.list_params(default_limit=100)),
):
    """Team picker — returns lightweight UserSummary rows visible to any
    authenticated user. The full UserResponse (with auth_provider,
    totp_enabled, last_login etc.) is reserved for /api/admin/users
    (GHSA-52gv-wf4c-7qmm).

    Filters to `is_active=True` at the query level so disabled accounts
    don't clutter the team-assignment picker. The frontend used to
    filter client-side but the switch to UserSummary (which
    intentionally omits is_active) turned that filter into a no-op
    that dropped every row.
    """
    filters = [User.is_active == True]  # noqa: E712
    if page.q:
        filters.append(listing.search_clause(page.q, [User.username, User.full_name]))
    sortable = {"username": func.lower(User.username), "full_name": func.lower(User.full_name)}
    rank = listing.search_rank(page.q, [User.username, User.full_name]) if page.q else None
    order = listing.order_keys(page, sortable, default="username", default_descending=False, pk=User.id, rank=rank)
    rows = await listing.count_and_page(db, response, select(User).where(*filters), page,
                                        count_from=User, filters=filters, order=order)
    return listing.page([r[0] for r in rows], page)

@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a specific user by ID. Allowed for the user themselves, or anyone
    holding the assignable VIEW_ALL_USERS permission (ADMIN/READ_ONLY_ADMIN or a
    group grant)."""
    if current_user.id != user_id and not await has_global_permission(current_user, Permission.VIEW_ALL_USERS, db):
        raise permission_denied(Permission.VIEW_ALL_USERS, "view other users' profiles")
    
    result = await db.execute(
        select(User)
        .where(User.id == user_id)
        .options(selectinload(User.groups))
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    return user


# User create / update / delete live in routers/admin.py (/admin/users),
# which enforces the MANAGE_USERS least-privilege ceiling. The duplicate
# POST / PUT / DELETE routes that used to sit here skipped it.
