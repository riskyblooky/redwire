from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from utils import listing
from schemas.page import Page
from utils.security_events import record_security_event
from utils.uploads import content_disposition_attachment
from sqlalchemy.ext.asyncio import AsyncSession
import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from typing import List, Optional
from datetime import datetime, timedelta

from database import get_db
from models.user import User, UserRole
from models.group import Group
from schemas.user import AdminUserResponse, UserResponse, UserUpdate
from auth.dependencies import get_current_user, require_global_perm, require_global_perm_read
from auth.permissions import has_global_permission, manageable_user_ids
from models.permission import Permission

from schemas.system import AdminConfig, TemporaryPassword

router = APIRouter(
    prefix="/admin",
    tags=["admin"]
)


# The least-privilege ceiling for delegated user managers lives in
# auth.permissions (the Security Center applies it too).
from auth.permissions import guard_user_admin_action as _guard_user_admin_action  # noqa: E402





from schemas.finding_history import FindingHistorySettingsResponse, FindingHistorySettingsUpdate
from schemas.admin import (
    AdminUserCreate,
    StatsScopeModeResponse,
    StatsScopeModeUpdate,
    PeerReviewConfigResponse,
    PeerReviewConfigUpdate,
    ReportReviewConfigResponse,
    ReportReviewConfigUpdate,
    ScoringPolicyModelInfo,
    ScoringPolicyResponse,
    ScoringPolicyUpdate,
    DeletedEngagementLogGroupResponse,
    DeletedEngagementLogEntryResponse,
    AdminUserBulkAction,
    AdminUserBulkResult,
    AdminUserSummary,
)


@router.get("/config", response_model=AdminConfig)
async def get_admin_config(
    current_user: User = Depends(get_current_user)
):
    """Return platform config values needed by the admin UI."""
    from auth.jwt import REFRESH_TOKEN_EXPIRE_HOURS
    return {
        "session_timeout_hours": REFRESH_TOKEN_EXPIRE_HOURS,
    }

# "Online" on the Operators table: active within the last five minutes (the
# activity heartbeat is throttled to 45s, so this is a few missed beats).
ONLINE_WINDOW = timedelta(minutes=5)

_USER_SEARCH = (User.username, User.full_name, User.email)
_USER_SORTS = {
    "created_at": User.created_at, "username": func.lower(User.username),
    "full_name": func.lower(User.full_name), "email": func.lower(User.email),
    "role": User.role, "last_login": User.last_login, "last_active": User.last_active,
    "is_active": User.is_active, "auth_provider": User.auth_provider, "totp_enabled": User.totp_enabled,
}


async def _user_list_filters(
    role: Optional[List[UserRole]] = Query(None),
    is_active: Optional[bool] = Query(None, description="Enabled (true) or disabled (false) accounts."),
    auth_provider: Optional[str] = Query(None, max_length=16, description="local, ldap or saml."),
    online: Optional[bool] = Query(None, description="Active within the last five minutes."),
    totp_enabled: Optional[bool] = Query(None, description="Two-factor authentication on or off."),
    group_id: Optional[str] = Query(None, max_length=64, description="Members of this group."),
) -> list:
    """The Operators table's filters, shared by the list and its CSV export."""
    from models.group import user_groups
    filters = []
    if role:
        filters.append(User.role.in_(role))
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))
    if auth_provider:
        filters.append(User.auth_provider == auth_provider)
    if totp_enabled is not None:
        filters.append(User.totp_enabled.is_(totp_enabled))
    if online is not None:
        recent = User.last_active > datetime.utcnow() - ONLINE_WINDOW
        filters.append(recent if online else sa.or_(User.last_active.is_(None), sa.not_(recent)))
    if group_id:
        filters.append(User.id.in_(select(user_groups.c.user_id).where(user_groups.c.group_id == group_id)))
    return filters


def _user_list_query(page: listing.ListParams, filters: list):
    if page.q:
        filters = [*filters, listing.search_clause(page.q, _USER_SEARCH)]
    rank = listing.search_rank(page.q, _USER_SEARCH) if page.q else None
    order = listing.order_keys(page, _USER_SORTS, default="created_at", default_descending=True, pk=User.id, rank=rank)
    return filters, order


@router.get("/users", response_model=Page[AdminUserResponse], dependencies=[Depends(require_global_perm(Permission.VIEW_ALL_USERS))])
async def list_users(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: listing.ListParams = Depends(listing.list_params()),
    filters: list = Depends(_user_list_filters),
):
    """List all users in the system (admin-only — full UserResponse with
    auth_provider, totp_enabled, last_login, etc.). The lightweight team
    picker lives at /api/users (GHSA-52gv-wf4c-7qmm). Every user when no
    limit is sent; the total is in X-Total-Count."""
    filters, order = _user_list_query(page, filters)
    rows = await listing.count_and_page(
        db, response, select(User).options(selectinload(User.groups)).where(*filters), page,
        count_from=User, filters=filters, order=order)
    users = [r[0] for r in rows]
    manageable = set()
    if await has_global_permission(current_user, Permission.MANAGE_USERS, db):
        manageable = await manageable_user_ids(current_user, users, db)
    return listing.page([AdminUserResponse.model_validate(u).model_copy(update={"can_manage": u.id in manageable})
            for u in users], page)


@router.get("/users/summary", response_model=AdminUserSummary,
            dependencies=[Depends(require_global_perm(Permission.VIEW_ALL_USERS))])
async def users_summary(db: AsyncSession = Depends(get_db)):
    """Counts for the Operators tab cards: every account, those online now,
    and the admin-role accounts."""
    count = lambda *w: select(func.count()).select_from(User).where(*w)  # noqa: E731
    total = (await db.execute(count())).scalar_one()
    online = (await db.execute(count(User.last_active > datetime.utcnow() - ONLINE_WINDOW))).scalar_one()
    admins = (await db.execute(count(User.role.in_([UserRole.ADMIN, UserRole.READ_ONLY_ADMIN])))).scalar_one()
    return {"total": total, "online": online, "admins": admins}


# CSV columns of the Operators export. Nothing secret: no password hash,
# TOTP seed, recovery codes or tokens — only what the table shows.
_EXPORT_COLUMNS = ("username", "full_name", "email", "role", "status", "auth_provider", "two_factor",
                   "groups", "online", "created_at", "last_login", "last_active")


def _csv_cell(value) -> str:
    """A CSV cell a spreadsheet won't run: a leading =, +, -, @, tab or CR
    is prefixed with a quote (CSV / formula injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/users/export", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "The filtered Operators list as CSV"}},
            dependencies=[Depends(require_global_perm(Permission.VIEW_ALL_USERS))])
async def export_users(
    db: AsyncSession = Depends(get_db),
    filters: list = Depends(_user_list_filters),
    q: Optional[str] = Query(None, max_length=listing.MAX_QUERY_LENGTH),
    sort_by: Optional[str] = Query(None, max_length=64),
    sort_order: Optional[str] = Query(None, pattern="^(asc|desc)$"),
):
    """Every account matching the list's filters, search and sort, as CSV
    (the same view as /admin/users, unpaged)."""
    import csv
    import io
    page = listing.ListParams(skip=0, limit=None, q=(q or "").strip() or None, sort_by=sort_by or None,
                              descending=None if sort_order is None else sort_order == "desc")
    filters, order = _user_list_query(page, filters)
    users = (await db.execute(
        select(User).options(selectinload(User.groups)).where(*filters).order_by(*order)
        .execution_options(populate_existing=True))).scalars().all()
    cutoff = datetime.utcnow() - ONLINE_WINDOW
    iso = lambda d: d.isoformat() + "Z" if d else ""  # noqa: E731
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(_EXPORT_COLUMNS)
    for u in users:
        out.writerow([_csv_cell(v) for v in (
            u.username, u.full_name, u.email, getattr(u.role, "value", u.role),
            "enabled" if u.is_active else "disabled", u.auth_provider,
            "on" if u.totp_enabled else "off", "; ".join(sorted(g.name for g in u.groups)),
            "yes" if u.last_active and u.last_active > cutoff else "no",
            iso(u.created_at), iso(u.last_login), iso(u.last_active),
        )])
    stamp = datetime.utcnow().strftime("%Y%m%d")
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": content_disposition_attachment(f"operators-{stamp}.csv")})


@router.post("/users/bulk", response_model=AdminUserBulkResult)
async def bulk_user_action(
    body: AdminUserBulkAction,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Apply one action to many accounts: add to / remove from a group,
    disable, enable, or sign out everywhere.

    Each action is gated on the permission its single-user form uses:
    manage_users for groups and enable / disable (PUT /admin/users/{id}),
    manage_security_center for sign-out (the Security Center's
    revoke-sessions). Every target passes the same user-manager ceiling.
    Accounts the action can't or needn't touch are skipped with a reason
    rather than failing the batch: your own account (disable, sign-out,
    group removal), the last active admin, accounts outside your ceiling,
    and accounts already in the requested state. Each change is a security
    event, as for one user."""
    from models.group import user_groups
    from auth.permissions import require_global_permission
    from auth.sessions import end_sessions_of

    action = body.action
    await require_global_permission(
        Permission.MANAGE_SECURITY_CENTER if action == "revoke_sessions" else Permission.MANAGE_USERS,
        current_user, db)

    group = None
    if action in ("add_group", "remove_group"):
        if not body.group_id:
            raise HTTPException(status_code=400, detail="group_id is required")
        group = await db.get(Group, body.group_id)
        if group is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")

    ids = list(dict.fromkeys(body.user_ids))
    found = {u.id: u for u in (await db.execute(
        select(User).where(User.id.in_(ids)).options(selectinload(User.groups))
        .execution_options(populate_existing=True))).scalars().all()}

    skipped: list[dict] = []
    targets: list[User] = []

    def skip(uid, user, reason):
        skipped.append({"user_id": uid, "username": user.username if user else None, "reason": reason})

    for uid in ids:
        user = found.get(uid)
        if user is None:
            skip(uid, None, "User not found")
            continue
        if user.id == current_user.id and action in ("disable", "revoke_sessions", "remove_group"):
            skip(uid, user, "Your own account")
            continue
        member = group is not None and any(g.id == group.id for g in user.groups)
        if (action == "add_group" and member) or (action == "remove_group" and not member):
            skip(uid, user, "Already in the group" if member else "Not in the group")
            continue
        if (action == "disable" and not user.is_active) or (action == "enable" and user.is_active):
            skip(uid, user, "Already disabled" if action == "disable" else "Already enabled")
            continue
        try:
            await _guard_user_admin_action(current_user, db, target=user,
                                           added_group_ids={group.id} if action == "add_group" else None)
        except HTTPException as exc:
            skip(uid, user, str(exc.detail))
            continue
        targets.append(user)

    # Never leave the install without an active admin (as PUT /admin/users).
    if action == "disable":
        losing = {u.id for u in targets if u.role == UserRole.ADMIN and u.is_active}
        if losing:
            others = (await db.execute(
                select(func.count()).select_from(User)
                .where(User.role == UserRole.ADMIN, User.is_active.is_(True), User.id.notin_(losing))
            )).scalar_one()
            if not others:
                for u in [t for t in targets if t.id in losing]:
                    skip(u.id, u, "This is the only active admin. Make another user an admin first.")
                targets = [t for t in targets if t.id not in losing]

    changes: dict[str, dict] = {}
    for user in targets:
        if action in ("add_group", "remove_group"):
            old = sorted(g.id for g in user.groups)
            new = sorted({*old, group.id}) if action == "add_group" else [g for g in old if g != group.id]
            changes[user.id] = {"groups": {"old": old, "new": new}}
        elif action in ("disable", "enable"):
            changes[user.id] = {"is_active": {"old": user.is_active, "new": action == "enable"}}
            user.is_active = action == "enable"

    tids = [u.id for u in targets]
    if tids and action == "add_group":
        await db.execute(user_groups.insert(), [{"user_id": uid, "group_id": group.id} for uid in tids])
    elif tids and action == "remove_group":
        await db.execute(user_groups.delete().where(user_groups.c.group_id == group.id,
                                                    user_groups.c.user_id.in_(tids)))
    await db.commit()

    # Disabling ends the sessions (as for one user); so does sign-out.
    failed: set[str] = set()
    if tids and action in ("disable", "revoke_sessions"):
        failed = set(await end_sessions_of(tids))

    for user in targets:
        if action == "revoke_sessions":
            if user.id not in failed:
                await record_security_event("sessions_revoked", request=request, user=user, actor=current_user,
                                            details={"via": "bulk"})
        else:
            await record_security_event(
                "user_updated", request=request, user=user, actor=current_user,
                details={"changes": changes[user.id], "via": "bulk",
                         "sessions_revoked": action == "disable" and user.id not in failed})

    if failed:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(f"{'Accounts disabled, but s' if action == 'disable' else 'S'}ession revocation failed "
                    f"for {len(failed)} account(s). Please retry."),
        )
    return {"action": action, "updated": tids, "skipped": skipped}


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_global_perm(Permission.MANAGE_USERS))])
async def create_local_user(
    user_data: "AdminUserCreate",
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a local user account directly (admin-only). Bypasses invite codes."""
    from auth import get_password_hash_async
    from models.group import Group, user_groups

    await _guard_user_admin_action(current_user, db, new_role=user_data.role)

    # Check username/email uniqueness
    existing = await db.execute(
        select(User).where(
            (User.username == user_data.username) | (User.email == user_data.email)
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already in use",
        )

    new_user = User(
        username=user_data.username,
        email=user_data.email,
        full_name=user_data.full_name or "",
        role=user_data.role,
        hashed_password=await get_password_hash_async(user_data.password),
        is_active=True,
    )
    db.add(new_user)
    await db.flush()

    # Auto-assign to default group
    default_group_result = await db.execute(select(Group).where(Group.is_default == True))
    default_group = default_group_result.scalar_one_or_none()
    if default_group:
        await db.execute(
            user_groups.insert().values(user_id=new_user.id, group_id=default_group.id)
        )

    await db.commit()

    result = await db.execute(
        select(User).where(User.id == new_user.id).options(selectinload(User.groups))
    )
    created = result.scalar_one()
    await record_security_event("user_created", request=request, user=created, actor=current_user,
                                details={"role": getattr(created.role, "value", created.role)})
    from utils.event_bus import emit_user_created
    await emit_user_created(created, "admin")
    return created


@router.put("/users/{user_id}", response_model=UserResponse, dependencies=[Depends(require_global_perm(Permission.MANAGE_USERS))])
async def update_user(
    user_id: str,
    user_update: UserUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Update a user's role, status, or group memberships."""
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
        
    # current_password / totp_code are only for the self-service endpoint.
    update_data = user_update.model_dump(exclude={'group_ids', 'current_password', 'totp_code'},
                                         exclude_unset=True)
    email_changing = "email" in update_data and update_data["email"] != user.email
    # Your own email is the password-reset identity: changing it goes
    # through PUT /users/me, which asks for your password and 2FA code.
    if email_changing and user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Change your own email from your profile; that asks for your password.",
        )
    await _guard_user_admin_action(
        current_user, db,
        target=user,
        new_role=update_data.get("role"),
        added_group_ids=(set(user_update.group_ids) - {g.id for g in user.groups})
        if user_update.group_ids is not None else None,
    )
    # Detect deactivation BEFORE we mutate the row, so we can force-revoke
    # outstanding tokens after the commit. Role and group changes are
    # already reflected on every REST and (post-fix) WebSocket call by the
    # in-handler User row lookup, so we deliberately do not revoke on those
    # — that would be a disruptive forced logout for a benign privilege
    # adjustment. Deactivation does revoke so the access-token never
    # becomes usable again if the admin later reactivates the account.
    # GHSA-464j-7qr3-47pj.
    deactivating = (
        'is_active' in update_data
        and update_data['is_active'] is False
        and user.is_active is True
    )

    # Never leave the install without an active admin: refuse to demote or
    # deactivate the last one (yourself included).
    losing_admin = user.role == UserRole.ADMIN and user.is_active and (
        ("role" in update_data and update_data["role"] != UserRole.ADMIN)
        or ("is_active" in update_data and update_data["is_active"] is False)
    )
    if losing_admin:
        others = (await db.execute(
            select(sa.func.count()).select_from(User)
            .where(User.role == UserRole.ADMIN, User.is_active.is_(True), User.id != user.id)
        )).scalar_one()
        if not others:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This is the only active admin. Make another user an admin first.",
            )

    _sv = lambda v: getattr(v, "value", v)  # noqa: E731
    changes = {k: {"old": _sv(getattr(user, k, None)), "new": _sv(v)}
               for k, v in update_data.items()
               if k in ("role", "is_active", "email") and _sv(getattr(user, k, None)) != _sv(v)}
    if user_update.group_ids is not None:
        changes["groups"] = {"old": sorted(g.id for g in user.groups), "new": sorted(user_update.group_ids)}

    for key, value in update_data.items():
        setattr(user, key, value)

    if user_update.group_ids is not None:
        group_ids = user_update.group_ids
        if not group_ids:
            user.groups = []
        else:
            group_result = await db.execute(select(Group).where(Group.id.in_(group_ids)))
            user.groups = group_result.scalars().all()

    await db.commit()
    await db.refresh(user)

    # A new email is a new password-reset identity: sign the account out
    # everywhere (tokens included), as the self-service change does.
    if email_changing:
        from auth.sessions import end_all_sessions
        await end_all_sessions(db, user.id)
    elif deactivating:
        from auth.sessions import end_all_sessions
        await end_all_sessions(db, user.id, api_tokens=False)
    if email_changing or deactivating:
        # end_all_sessions commits, which expires the row: re-read it with
        # the groups the response shows.
        user = (await db.execute(
            select(User).where(User.id == user.id).options(selectinload(User.groups))
            .execution_options(populate_existing=True)
        )).scalar_one()

    if changes:
        await record_security_event("user_updated", request=request, user=user, actor=current_user,
                                    details={"changes": changes,
                                             "sessions_revoked": deactivating or email_changing})
    return user

@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_global_perm(Permission.MANAGE_USERS))])
async def delete_user(
    user_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Delete a user account."""
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete your own account"
        )
        
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    await _guard_user_admin_action(current_user, db, target=user)

    deleted_name = user.username
    await db.delete(user)
    await db.commit()
    await record_security_event("user_deleted", request=request, username=deleted_name,
                                actor=current_user, details={"user_id": user_id})
    return None

@router.post("/users/{user_id}/reset-password", response_model=TemporaryPassword, dependencies=[Depends(require_global_perm(Permission.MANAGE_USERS))])
async def reset_password(
    user_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Reset a user's password to a temporary one."""
    import secrets
    import string
    from auth import get_password_hash_async
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    if user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Change your own password from your profile.",
        )
    await _guard_user_admin_action(current_user, db, target=user)

    # SSO/LDAP-bound accounts authenticate against their IdP — planting
    # a hashed_password here would create a permanent IdP bypass for
    # them via the login path (GHSA-39x9-f79h-rh4r precondition).
    # Mirrors the existing guard at auth.py:894 on /auth/reset-password.
    if user.auth_provider != "local":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot reset password for users authenticated via "
                f"{user.auth_provider.upper()}. They authenticate via "
                "their identity provider."
            ),
        )

    # Generate temporary password
    alphabet = string.ascii_letters + string.digits
    temp_password = ''.join(secrets.choice(alphabet) for i in range(12))
    
    # Update user's password and force them to change it on next login
    user.hashed_password = await get_password_hash_async(temp_password)
    user.must_change_password = True
    from utils.account_notices import queue_security_notice
    queue_security_notice(db, user, "password_reset_admin")
    from auth.sessions import end_all_sessions
    await end_all_sessions(db, user.id)
    
    # Notify user that their password was reset
    from utils.collaboration import create_notification
    await create_notification(
        db=db,
        user_id=user_id,
        event_type="password_reset",
        title="Password reset",
        message="An administrator has reset your password. You will need to change it on next login.",
        actor_id=None,
        email=False,  # the security notice above
    )
    await db.commit()
    await record_security_event("password_reset", request=request, user=user, actor=current_user,
                                details={"via": "admin"})
    
    return {"temporary_password": temp_password}

# Groups and engagement roles are managed through routers/permissions.py
# (/admin/permissions/groups*, /admin/permissions/engagement-roles*), which
# carries the grant ceiling and the system/default-group guards. The
# unguarded duplicates that used to live here were removed.

# --- Registration Code Management ---

from models.registration_code import RegistrationCode
from schemas.registration_code import RegistrationCodeCreate, RegistrationCodeUpdate, RegistrationCodeResponse, RegistrationCodeUserResponse

@router.get("/registration-codes", response_model=Page[RegistrationCodeResponse], dependencies=[Depends(require_global_perm_read(Permission.MANAGE_REGISTRATION_CODES))])
async def list_registration_codes(
    response: Response,
    db: AsyncSession = Depends(get_db),
    page: listing.ListParams = Depends(listing.list_params()),
    is_active: Optional[bool] = Query(None),
):
    """List registration codes (every one when no limit is sent)."""
    filters = [RegistrationCode.is_active.is_(is_active)] if is_active is not None else []
    if page.q:
        filters.append(listing.search_clause(page.q, [RegistrationCode.code, RegistrationCode.label]))
    sortable = {"created_at": RegistrationCode.created_at, "label": func.lower(RegistrationCode.label),
                "expires_at": RegistrationCode.expires_at, "used_count": RegistrationCode.used_count}
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True, pk=RegistrationCode.id)
    rows = await listing.count_and_page(db, response, select(RegistrationCode).where(*filters), page,
                                        count_from=RegistrationCode, filters=filters, order=order)
    return listing.page([r[0] for r in rows], page)

def _generate_registration_code() -> str:
    """CSPRNG-backed registration code, 12 chars from an unambiguous alphabet
    formatted as XXXX-XXXX-XXXX (~60 bits of entropy). Replaces the
    client-side Math.random() previously trusted at this endpoint.
    GHSA-gc2q-wm5m-59xm.
    """
    import secrets
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L for legibility
    chunks = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return "-".join(chunks)


@router.post("/registration-codes", status_code=status.HTTP_201_CREATED, response_model=RegistrationCodeResponse, dependencies=[Depends(require_global_perm(Permission.MANAGE_REGISTRATION_CODES))])
async def create_registration_code(
    code_data: RegistrationCodeCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Create a new registration code.

    The code value is generated server-side with a CSPRNG and any
    client-supplied ``code`` in the request body is ignored. Math.random
    on the JS side is xorshift128+, so a single observed code lets an
    attacker invert the PRNG state and predict every subsequent code the
    admin tab will generate. GHSA-gc2q-wm5m-59xm.
    """
    # Retry on the (~negligible) chance of a collision against an existing row.
    for _ in range(8):
        candidate = _generate_registration_code()
        exists = await db.execute(select(RegistrationCode).where(RegistrationCode.code == candidate))
        if exists.scalar_one_or_none() is None:
            break
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not generate a unique registration code, please retry.",
        )

    new_code = RegistrationCode(
        code=candidate,
        label=code_data.label,
        max_uses=code_data.max_uses,
        expires_at=code_data.expires_at,
        created_by=current_user.id,
    )
    db.add(new_code)
    await db.commit()
    from utils.sign_in_options import invalidate as _invalidate_sign_in_options
    _invalidate_sign_in_options()
    await db.refresh(new_code)
    return new_code

@router.put("/registration-codes/{code_id}", response_model=RegistrationCodeResponse, dependencies=[Depends(require_global_perm(Permission.MANAGE_REGISTRATION_CODES))])
async def update_registration_code(
    code_id: str,
    code_update: RegistrationCodeUpdate,
    db: AsyncSession = Depends(get_db)
):
    """Update a registration code (toggle active, change max uses, etc)."""
    result = await db.execute(select(RegistrationCode).where(RegistrationCode.id == code_id))
    code = result.scalar_one_or_none()
    if not code:
        raise HTTPException(status_code=404, detail="Code not found")
    
    for key, value in code_update.model_dump(exclude_unset=True).items():
        setattr(code, key, value)
    
    await db.commit()
    from utils.sign_in_options import invalidate as _invalidate_sign_in_options
    _invalidate_sign_in_options()
    await db.refresh(code)
    return code

@router.get("/registration-codes/{code_id}/users", response_model=List[RegistrationCodeUserResponse], dependencies=[Depends(require_global_perm_read(Permission.MANAGE_REGISTRATION_CODES))])
async def get_registration_code_users(
    code_id: str,
    db: AsyncSession = Depends(get_db)
):
    """List users who registered with a specific code."""
    # Verify code exists
    code_result = await db.execute(select(RegistrationCode).where(RegistrationCode.id == code_id))
    if not code_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Code not found")
    
    result = await db.execute(
        select(User).where(User.registration_code_id == code_id).order_by(User.created_at.desc())
    )
    return result.scalars().all()

@router.delete("/registration-codes/{code_id}", status_code=204, dependencies=[Depends(require_global_perm(Permission.MANAGE_REGISTRATION_CODES))])
async def delete_registration_code(code_id: str, db: AsyncSession = Depends(get_db)):
    """Delete a registration code."""
    result = await db.execute(select(RegistrationCode).where(RegistrationCode.id == code_id))
    code = result.scalar_one_or_none()
    if not code:
        raise HTTPException(status_code=404, detail="Code not found")
        
    await db.delete(code)
    await db.commit()
    from utils.sign_in_options import invalidate as _invalidate_sign_in_options
    _invalidate_sign_in_options()
    return None


# ── stats scope-mode toggle ─────────────────────────────────────────
#
# Platform-wide knob controlling whether non-admin callers of the
# /analytics/* and /stats/* endpoints see aggregates across every
# engagement ("global") or only those they're assigned to ("scoped").
# In global mode, identifying fields are stripped from the responses
# so platform-wide counts don't leak engagement / client / user names.

from models.auth_settings import set_auth_setting
from auth.rbac import _STATS_SCOPE_MODE_KEY, get_stats_scope_mode


@router.get(
    "/settings/stats-scope-mode",
    response_model=StatsScopeModeResponse,
    dependencies=[Depends(require_global_perm_read(Permission.MANAGE_STATS_PAGES))],
)
async def read_stats_scope_mode(
    db: AsyncSession = Depends(get_db),
):
    """The site's stats scope mode: ``global`` (stats count every engagement) or ``scoped``
    (only the caller's)."""
    return StatsScopeModeResponse(mode=await get_stats_scope_mode(db))


@router.put(
    "/settings/stats-scope-mode",
    response_model=StatsScopeModeResponse,
    dependencies=[Depends(require_global_perm(Permission.MANAGE_STATS_PAGES))],
)
async def update_stats_scope_mode(
    payload: StatsScopeModeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the stats scope mode (audit-logged)."""
    await set_auth_setting(db, _STATS_SCOPE_MODE_KEY, payload.mode, current_user.id)
    await db.commit()

    from utils.collaboration import create_activity_log
    await create_activity_log(
        db=db,
        engagement_id=None,
        user_id=current_user.id,
        action="updated_setting",
        resource_type="auth_setting",
        resource_id=_STATS_SCOPE_MODE_KEY,
        resource_name="Stats scope mode",
        details=f"Stats scope mode set to '{payload.mode}'",
    )

    return StatsScopeModeResponse(mode=payload.mode)


@router.get(
    "/settings/peer-review",
    response_model=PeerReviewConfigResponse,
    dependencies=[Depends(require_global_perm_read(Permission.MANAGE_SITE_SETTINGS))],
)
async def read_peer_review_config(db: AsyncSession = Depends(get_db)):
    """Whether findings need peer review before they count as reviewed, and how many approvals."""
    from utils.peer_review import get_peer_review_config
    required, min_approvals = await get_peer_review_config(db)
    return PeerReviewConfigResponse(required=required, min_approvals=min_approvals)


@router.put(
    "/settings/peer-review",
    response_model=PeerReviewConfigResponse,
    dependencies=[Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))],
)
async def update_peer_review_config(
    payload: PeerReviewConfigUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Turn finding peer review on or off and set the approvals it needs."""
    from utils.peer_review import REQUIRED_KEY, MIN_APPROVALS_KEY


    async def _set(key: str, value: str):
        await set_auth_setting(db, key, value, current_user.id)

    await _set(REQUIRED_KEY, "true" if payload.required else "false")
    await _set(MIN_APPROVALS_KEY, str(payload.min_approvals))
    await db.commit()
    return PeerReviewConfigResponse(required=payload.required, min_approvals=payload.min_approvals)


@router.get(
    "/settings/report-review",
    response_model=ReportReviewConfigResponse,
    dependencies=[Depends(require_global_perm_read(Permission.MANAGE_SITE_SETTINGS))],
)
async def read_report_review_config(db: AsyncSession = Depends(get_db)):
    """Whether a final report needs an approved draft first, and how many approvals."""
    from utils.report_review import get_report_review_config
    required, min_approvals = await get_report_review_config(db)
    return ReportReviewConfigResponse(required=required, min_approvals=min_approvals)


@router.put(
    "/settings/report-review",
    response_model=ReportReviewConfigResponse,
    dependencies=[Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))],
)
async def update_report_review_config(
    payload: ReportReviewConfigUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Turn report review on or off and set the approvals a draft needs
    before a final version can be issued."""
    from utils.collaboration import create_activity_log
    from utils.report_review import MIN_APPROVALS_KEY, REQUIRED_KEY, get_report_review_config
    before = await get_report_review_config(db)
    await set_auth_setting(db, REQUIRED_KEY, "true" if payload.required else "false", current_user.id)
    await set_auth_setting(db, MIN_APPROVALS_KEY, str(payload.min_approvals), current_user.id)
    await db.commit()
    if before != (payload.required, payload.min_approvals):
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_setting",
            resource_type="auth_setting", resource_id=REQUIRED_KEY, resource_name="Report review",
            details=(f"Report review {'required' if payload.required else 'optional'}, "
                     f"{payload.min_approvals} approval{'s' if payload.min_approvals != 1 else ''}"),
        )
    return ReportReviewConfigResponse(required=payload.required, min_approvals=payload.min_approvals)


@router.get(
    "/settings/finding-history",
    response_model=FindingHistorySettingsResponse,
    dependencies=[Depends(require_global_perm_read(Permission.MANAGE_SITE_SETTINGS))],
)
async def read_finding_history_settings(db: AsyncSession = Depends(get_db)):
    """Which engagements count as a client's history when linking findings:
    ``tree`` (the same top-level client, sub-clients included) or ``exact``."""
    from utils.finding_history import get_scope
    return FindingHistorySettingsResponse(scope=await get_scope(db))


@router.put(
    "/settings/finding-history",
    response_model=FindingHistorySettingsResponse,
    dependencies=[Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))],
)
async def update_finding_history_settings(
    payload: FindingHistorySettingsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the finding history scope. Existing links are kept either way."""
    from utils.collaboration import create_activity_log
    from utils.finding_history import SCOPE_KEY, get_scope
    before = await get_scope(db)
    await set_auth_setting(db, SCOPE_KEY, payload.scope, current_user.id)
    await db.commit()
    if before != payload.scope:
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_setting",
            resource_type="auth_setting", resource_id=SCOPE_KEY, resource_name="Finding history",
            details=("Finding history across sub-clients: the same top-level client" if payload.scope == "tree"
                     else "Finding history: the identical client only"),
        )
    return FindingHistorySettingsResponse(scope=payload.scope)


# ─── Scoring policy (site-wide) ──────────────────────────────────────────────


def _scoring_policy_response(site: dict) -> "ScoringPolicyResponse":
    from scoring.registry import scoring_registry
    return ScoringPolicyResponse(
        enabled_models=site["enabled_models"],
        default_model=site["default_model"],
        locked_model=site["locked_model"],
        available_models=[ScoringPolicyModelInfo(id=m.id, label=m.label) for m in scoring_registry.list()],
    )


@router.get(
    "/settings/scoring",
    response_model=ScoringPolicyResponse,
    dependencies=[Depends(require_global_perm_read(Permission.MANAGE_SITE_SETTINGS))],
)
async def read_scoring_policy(db: AsyncSession = Depends(get_db)):
    """The site scoring policy: which scoring models engagements may use, the default, and a
    locked model if one is forced."""
    from utils.scoring_policy import get_site_policy
    return _scoring_policy_response(await get_site_policy(db))


@router.put(
    "/settings/scoring",
    response_model=ScoringPolicyResponse,
    dependencies=[Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))],
)
async def update_scoring_policy(
    payload: ScoringPolicyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the site scoring policy (enabled models, default, locked model)."""
    from utils.scoring_policy import get_site_policy, set_site_policy
    await set_site_policy(
        db,
        enabled_models=payload.enabled_models,
        default_model=payload.default_model,
        locked_model=payload.locked_model,
        user_id=current_user.id,
    )
    return _scoring_policy_response(await get_site_policy(db))


# ── Deleted-engagement audit logs ──────────────────────────────────────────
# GHSA-9h56 keeps activity_logs rows when their engagement is deleted (with
# engagement_id SET NULL), but every normal view filters by engagement_id, so
# those rows were only reachable from psql. These two read-only endpoints list
# deleted engagements (grouped by origin_engagement_id) and their rows.
from datetime import datetime as _dt
from sqlalchemy import func as _func
from models.discussion import ActivityLog


_ORPHAN = (ActivityLog.engagement_id.is_(None), ActivityLog.origin_engagement_id.isnot(None))


@router.get(
    "/deleted-engagement-logs",
    response_model=Page[DeletedEngagementLogGroupResponse],
    dependencies=[Depends(require_global_perm_read(Permission.VIEW_ALL_ENGAGEMENTS))],
)
async def list_deleted_engagement_logs(
    response: Response,
    db: AsyncSession = Depends(get_db),
    page: listing.ListParams = Depends(listing.list_params()),
):
    """Deleted engagements whose audit rows survive, newest deletion first
    (every one when no limit is sent; q matches the engagement name or who
    deleted it). The groups are assembled in Python, so paging slices them."""
    groups = (await db.execute(
        select(
            ActivityLog.origin_engagement_id,
            _func.count(ActivityLog.id),
            _func.min(ActivityLog.created_at),
            _func.max(ActivityLog.created_at),
        ).where(*_ORPHAN).group_by(ActivityLog.origin_engagement_id)
    )).all()
    if page.sort_by not in (None, "deleted_at"):
        raise HTTPException(status_code=422, detail="sort_by must be one of: deleted_at")
    if not groups:
        listing.set_total(response, 0, page)
        return listing.page([], page)
    ids = [g[0] for g in groups]
    tombstones = {
        t.origin_engagement_id: t for t in (await db.execute(
            select(ActivityLog).where(
                *_ORPHAN, ActivityLog.action == "deleted_engagement",
                ActivityLog.origin_engagement_id.in_(ids),
            )
        )).scalars()
    }
    user_ids = {t.user_id for t in tombstones.values()}
    names = {u.id: u.username for u in (await db.execute(
        select(User).where(User.id.in_(user_ids)))).scalars()} if user_ids else {}
    out = []
    for eid, count, first_at, last_at in groups:
        t = tombstones.get(eid)
        out.append(DeletedEngagementLogGroupResponse(
            engagement_id=eid,
            engagement_name=t.resource_name if t else None,
            deleted_at=t.created_at if t else None,
            deleted_by=names.get(t.user_id) if t else None,
            log_count=count, first_at=first_at, last_at=last_at,
        ))
    if page.q:
        term = page.q.lower()
        out = [g for g in out if term in (g.engagement_name or "").lower() or term in (g.deleted_by or "").lower()]
    out.sort(key=lambda g: g.deleted_at or g.last_at or _dt.min, reverse=page.descending is not False)
    listing.set_total(response, len(out), page)
    end = None if page.limit is None else page.skip + page.limit
    return listing.page(out[page.skip:end], page)


@router.get(
    "/deleted-engagement-logs/{engagement_id}",
    response_model=Page[DeletedEngagementLogEntryResponse],
    dependencies=[Depends(require_global_perm_read(Permission.VIEW_ALL_ENGAGEMENTS))],
)
async def get_deleted_engagement_logs(
    response: Response,
    engagement_id: str,
    page: listing.ListParams = Depends(listing.list_params(default_limit=200, max_limit=1000)),
    db: AsyncSession = Depends(get_db),
):
    """Audit rows of one deleted engagement, oldest first; the total is in
    X-Total-Count."""
    filters = [*_ORPHAN, ActivityLog.origin_engagement_id == engagement_id]
    if page.q:
        filters.append(listing.search_clause(page.q, [ActivityLog.action, ActivityLog.resource_name, ActivityLog.details]))
    sortable = {"created_at": ActivityLog.created_at, "action": ActivityLog.action,
                "resource_type": ActivityLog.resource_type}
    order = listing.order_keys(page, sortable, default="created_at", default_descending=False, pk=ActivityLog.id)
    rows = await listing.count_and_page(
        db, response,
        select(ActivityLog, User.username).outerjoin(User, User.id == ActivityLog.user_id).where(*filters),
        page, count_from=ActivityLog, filters=filters, order=order)
    return listing.page([
        DeletedEngagementLogEntryResponse(
            id=log.id, created_at=log.created_at, username=username, action=log.action,
            resource_type=log.resource_type, resource_id=log.resource_id,
            resource_name=log.resource_name, details=log.details,
        )
        for log, username in rows
    ], page)
