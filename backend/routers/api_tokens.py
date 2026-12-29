"""
API Token endpoints.

User endpoints:
  GET    /api-tokens       — list own tokens
  POST   /api-tokens       — create a token (returns raw value once)
  DELETE /api-tokens/{id}  — revoke own token

Admin endpoints:
  GET    /admin/api-tokens       — list all tokens
  POST   /admin/api-tokens       — create token for any user
  DELETE /admin/api-tokens/{id}  — revoke any token
"""
from rate_limit import limiter
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status, Request
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from typing import Optional
from database import get_db
from models.user import User
from models.api_token import ApiToken
from schemas.api_token import (
    ApiTokenCreate, ApiTokenAdminCreate,
    ApiTokenResponse, ApiTokenCreatedResponse, ApiTokenAdminResponse,
)
from auth.dependencies import get_current_user
from auth.permissions import guard_user_admin_action, require_global_permission, require_global_permission_or_auditor
from models.permission import Permission
from datetime import datetime
import uuid
import hashlib
import secrets
import logging
from utils.security_events import record_security_event
from utils.timeutil import to_naive_utc

logger = logging.getLogger(__name__)

from schemas.user_ref import user_ref

router = APIRouter(tags=["api-tokens"])

_TOKEN_SORTS = {
    "created_at": ApiToken.created_at, "name": func.lower(ApiToken.name),
    "last_used_at": ApiToken.last_used_at, "expires_at": ApiToken.expires_at,
}


def _generate_token(permission: str) -> tuple[str, str, str]:
    """Generate a raw token, its hash, and prefix.

    Format: {permission}_{40 hex chars}
    Returns: (raw_token, token_hash, token_prefix)
    """
    random_part = secrets.token_hex(20)  # 40 hex chars
    raw_token = f"{permission}_{random_part}"
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    token_prefix = raw_token[:12]  # e.g. "rw_a1b2c3d4e"
    return raw_token, token_hash, token_prefix


# ─── User endpoints ──────────────────────────────────────────────────────────


_naive_utc = to_naive_utc  # stored expiries are naive UTC

@router.get(
    "/api-tokens",
    response_model=Page[ApiTokenResponse],
    summary="List own API tokens",
    description="Returns all API tokens belonging to the current user.",
)
async def list_own_tokens(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    page: listing.ListParams = Depends(listing.list_params()),
):
    """List the current user's API tokens (every one when no limit is sent)."""
    filters = [ApiToken.user_id == current_user.id]
    if page.q:
        filters.append(listing.search_clause(page.q, [ApiToken.name, ApiToken.token_prefix]))
    order = listing.order_keys(page, _TOKEN_SORTS, default="created_at", default_descending=True, pk=ApiToken.id)
    rows = await listing.count_and_page(db, response, select(ApiToken).where(*filters), page,
                                        count_from=ApiToken, filters=filters, order=order)
    return listing.page([r[0] for r in rows], page)


@router.post(
    "/api-tokens",
    response_model=ApiTokenCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create API token",
    description="Generates a new API token. The raw token is returned once in the response — store it securely.",
)
@limiter.limit("5/minute")
async def create_own_token(
    request: Request,
    body: ApiTokenCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new API token for the current user. Raw token is returned once.

    Minting is a credential-issuance event, so for local-auth users we
    require the current password (and TOTP if enabled) before issuing the
    token — same step-up the password-change path already enforces. A
    stolen session bearer alone is not sufficient to mint a long-lived
    API token (GHSA-7rcx-8hqc-mm5f). SSO/LDAP users have no local
    hashed_password to verify against and currently skip this step-up;
    session-freshness-based step-up for them is tracked as a follow-up.
    """
    # An API token must not be able to mint another API token — that would
    # let a stolen/expiring token replace itself indefinitely and defeats
    # revocation (GHSA-x64x-c7pw-7g8x). Require an interactive (JWT) session.
    # api_token_permission is set only on the API-token branch of
    # get_current_user (auth/dependencies.py:100); it is None for JWTs.
    # Reject BEFORE the password gate so an API-token caller can't probe
    # the password-error oracle.
    if getattr(request.state, "api_token_permission", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API tokens cannot be used to create other API tokens. "
                   "Please log in interactively.",
        )

    if current_user.auth_provider == "local":
        from auth.password import verify_password_async
        from utils.stepup_throttle import count_stepup_attempt
        await count_stepup_attempt(current_user, request)
        if not body.password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password is required to mint an API token.",
            )
        if not await verify_password_async(body.password, current_user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Incorrect password",
            )
        if current_user.totp_enabled and current_user.totp_secret:
            from auth.totp import verify_totp_code
            if not body.totp_code:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Two-factor authentication code required.",
                )
            decrypted_secret = current_user.totp_secret_plain
            matched_step = verify_totp_code(
                decrypted_secret, body.totp_code, current_user.totp_last_timestep
            )
            if matched_step is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid or already-used two-factor authentication code",
                )
            current_user.totp_last_timestep = matched_step

    raw_token, token_hash, token_prefix = _generate_token(body.permission)

    # Strip timezone info if present (DB uses naive timestamps)
    expires = _naive_utc(body.expires_at)

    token = ApiToken(
        id=str(uuid.uuid4()),
        name=body.name,
        token_hash=token_hash,
        token_prefix=token_prefix,
        permission=body.permission,
        user_id=current_user.id,
        expires_at=expires,
        created_by=current_user.id,
        created_at=datetime.utcnow(),
        is_active=True,
    )
    db.add(token)
    await db.commit()
    await db.refresh(token)

    logger.info(f"API token created: {token_prefix}... for user {current_user.username}")
    await record_security_event("api_token_created", request=request, user=current_user,
                                details={"token_prefix": token_prefix, "permission": token.permission,
                                         "expires_at": expires.isoformat() if expires else None})

    return ApiTokenCreatedResponse(
        id=token.id,
        name=token.name,
        token_prefix=token.token_prefix,
        permission=token.permission,
        user_id=token.user_id,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        expires_at=token.expires_at,
        is_active=token.is_active,
        created_by=token.created_by,
        raw_token=raw_token,
    )


@router.delete(
    "/api-tokens/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke own API token",
    description="Deactivates one of the current user's API tokens. The token becomes immediately unusable.",
)
async def revoke_own_token(
    token_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke one of the current user's API tokens."""
    result = await db.execute(
        select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == current_user.id)
    )
    token = result.scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=404, detail="Token not found")

    token.is_active = False
    await db.commit()
    await record_security_event("api_token_revoked", request=request, user=current_user,
                                details={"token_prefix": token.token_prefix})


# ─── Admin endpoints ─────────────────────────────────────────────────────────

@router.get(
    "/admin/api-tokens",
    response_model=Page[ApiTokenAdminResponse],
    summary="List all API tokens (admin)",
    description="Returns every API token across all users. Includes username and full name for each token owner.",
)
async def admin_list_tokens(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    page: listing.ListParams = Depends(listing.list_params()),
    active: Optional[bool] = Query(None, description="Only active (true) or revoked (false) tokens"),
):
    """List all API tokens (api_token_manage, or a read-only admin)."""
    await require_global_permission_or_auditor(Permission.API_TOKEN_MANAGE, current_user, db)

    filters = [] if active is None else [ApiToken.is_active.is_(active)]
    if page.q:
        filters.append(listing.search_clause(page.q, [ApiToken.name, ApiToken.token_prefix, User.username, User.full_name]))
    sortable = {**_TOKEN_SORTS, "username": func.lower(User.username)}
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True, pk=ApiToken.id)
    query = select(ApiToken, User).join(User, ApiToken.user_id == User.id).where(*filters)
    total = (await db.execute(
        select(func.count()).select_from(ApiToken).join(User, ApiToken.user_id == User.id).where(*filters)
    )).scalar_one()
    listing.set_total(response, total, page)
    query = query.order_by(*order).offset(page.skip)
    if page.limit is not None:
        query = query.limit(page.limit)
    rows = (await db.execute(query)).all()

    return listing.page([
        ApiTokenAdminResponse(
            id=token.id,
            name=token.name,
            token_prefix=token.token_prefix,
            permission=token.permission,
            user_id=token.user_id,
            created_at=token.created_at,
            last_used_at=token.last_used_at,
            expires_at=token.expires_at,
            is_active=token.is_active,
            created_by=token.created_by,
            **user_ref("owner", owner, token.user_id),
        )
        for token, owner in rows
    ], page)


async def _guard_engagement_ceiling(actor: User, target: User, db: AsyncSession) -> None:
    """A delegated token manager may not mint a token that reaches further
    into an engagement than they do: on every engagement the target is
    assigned to, the target's permissions must be ones the actor holds there."""
    from auth.permissions import holds_every_global_permission
    from auth.rbac import engagement_permissions
    from models.associations import EngagementAssignment
    if holds_every_global_permission(actor):
        return
    engagement_ids = (await db.execute(
        select(EngagementAssignment.engagement_id).where(EngagementAssignment.user_id == target.id)
    )).scalars().all()
    for engagement_id in set(engagement_ids):
        if not await engagement_permissions(target, engagement_id, db) <= \
                await engagement_permissions(actor, engagement_id, db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot create a token for an account with engagement access you do not have",
            )


@router.post(
    "/admin/api-tokens",
    response_model=ApiTokenCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create service token (admin)",
    description="Generates an API token for any user. Useful for creating service account tokens.",
)
async def admin_create_token(
    request: Request,
    body: ApiTokenAdminCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create an API token for any user (admin only). Used for service tokens."""
    # Same protection as create_own_token (GHSA-x64x-c7pw-7g8x): an
    # admin's leaked rw_ token must not be able to mint tokens on behalf
    # of any user. Interactive admin session required.
    if getattr(request.state, "api_token_permission", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API tokens cannot be used to create other API tokens. "
                   "Please log in interactively.",
        )

    await require_global_permission(Permission.API_TOKEN_MANAGE, current_user, db)

    # Verify target user exists
    target = await db.execute(select(User).where(User.id == body.user_id))
    target_user = target.scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="Target user not found")
    # Your own tokens go through POST /api-tokens, which asks for your
    # password and 2FA code: this route must not be the way round that.
    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Create your own tokens from your profile; that asks for your password.",
        )
    # A token acts as its owner, so a delegated (non-admin) holder may only
    # mint for accounts that hold nothing they don't: the user-manager
    # ceiling for global permissions, and the same on every engagement.
    await guard_user_admin_action(current_user, db, target=target_user)
    await _guard_engagement_ceiling(current_user, target_user, db)

    raw_token, token_hash, token_prefix = _generate_token(body.permission)

    # Strip timezone info if present (DB uses naive timestamps)
    expires = _naive_utc(body.expires_at)

    token = ApiToken(
        id=str(uuid.uuid4()),
        name=body.name,
        token_hash=token_hash,
        token_prefix=token_prefix,
        permission=body.permission,
        user_id=body.user_id,
        expires_at=expires,
        created_by=current_user.id,
        created_at=datetime.utcnow(),
        is_active=True,
    )
    db.add(token)
    await db.commit()
    await db.refresh(token)

    logger.info(
        f"Admin {current_user.username} created API token {token_prefix}... for user {target_user.username}"
    )
    await record_security_event("api_token_created", request=request, user=target_user, actor=current_user,
                                details={"token_prefix": token_prefix, "permission": token.permission,
                                         "expires_at": token.expires_at.isoformat() if token.expires_at else None})

    return ApiTokenCreatedResponse(
        id=token.id,
        name=token.name,
        token_prefix=token.token_prefix,
        permission=token.permission,
        user_id=token.user_id,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        expires_at=token.expires_at,
        is_active=token.is_active,
        created_by=token.created_by,
        raw_token=raw_token,
    )


@router.delete(
    "/admin/api-tokens/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke any API token (admin)",
    description="Deactivates any API token regardless of owner.",
)
async def admin_revoke_token(
    token_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke any API token (api_token_manage)."""
    await require_global_permission(Permission.API_TOKEN_MANAGE, current_user, db)

    result = await db.execute(select(ApiToken).where(ApiToken.id == token_id))
    token = result.scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=404, detail="Token not found")
    owner = (await db.execute(select(User).where(User.id == token.user_id))).scalar_one_or_none()
    if owner is not None and owner.id != current_user.id:
        await guard_user_admin_action(current_user, db, target=owner)

    token.is_active = False
    await db.commit()
    await record_security_event("api_token_revoked", request=request, user_id=token.user_id,
                                actor=current_user, details={"token_prefix": token.token_prefix})
