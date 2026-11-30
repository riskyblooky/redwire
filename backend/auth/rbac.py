from fastapi import HTTPException, status
from models.user import UserRole
from models.associations import EngagementAssignment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

async def is_engagement_member(user_id: str, engagement_id: str, db: AsyncSession) -> bool:
    """GHSA-7x2f-ff7r-h388 #1 (CWE-863): does this user currently hold
    an EngagementAssignment on this engagement?

    The is_creator bypass at several router sites (discussions, testcases,
    findings) let a user who created a resource keep writing to it
    forever, including after they were removed from the engagement.
    Gating the creator bypass on this membership predicate makes an
    ex-member's write attempts 403 while preserving the "creator can
    edit their own content without a specific role permission" flow
    for current members.
    """
    result = await db.execute(
        select(EngagementAssignment.user_id).where(
            EngagementAssignment.user_id == user_id,
            EngagementAssignment.engagement_id == engagement_id,
        ).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def _assigned_permissions(user_id: str, engagement_id: str, db: AsyncSession) -> list:
    """Permissions the user's engagement role grants here ([] if unassigned)."""
    from models.engagement_role import EngagementRole
    from models.permission import EngagementRolePermissions
    result = await db.execute(
        select(EngagementRolePermissions.permissions)
        .join(EngagementRole, EngagementRolePermissions.role_id == EngagementRole.id)
        .join(EngagementAssignment, EngagementAssignment.role_id == EngagementRole.id)
        .where(
            EngagementAssignment.user_id == user_id,
            EngagementAssignment.engagement_id == engagement_id,
        )
    )
    return result.scalar_one_or_none() or []


async def _has_view_all(user_id: str, db: AsyncSession) -> bool:
    """Middle tier: a group-granted VIEW_ALL_ENGAGEMENTS reads every
    engagement's content without an assignment (VIEW_ALL_ENGAGEMENT_GRANTS —
    never the vault)."""
    from models.user import User
    from models.permission import Permission
    from auth.permissions import has_global_permission
    user = await db.get(User, user_id)
    return user is not None and user.is_active and await has_global_permission(
        user, Permission.VIEW_ALL_ENGAGEMENTS, db)


async def check_engagement_permission(user_id: str, engagement_id: str, required_permission: str, db: AsyncSession) -> bool:
    """Does the user hold ``required_permission`` on this engagement through
    their engagement role, or through the view-all tier? Role bypasses
    (ADMIN / TEAM_LEAD / READ_ONLY_ADMIN) are applied by has_engagement_perm,
    not here. ``engagement_permissions`` is the set form."""
    if required_permission in await _assigned_permissions(user_id, engagement_id, db):
        return True
    from models.permission import VIEW_ALL_ENGAGEMENT_GRANTS
    return required_permission in VIEW_ALL_ENGAGEMENT_GRANTS and await _has_view_all(user_id, db)


def engagements_with_permission(user_id: str, permission: str):
    """Scalar subquery of the engagement ids where the user holds
    ``permission`` — the set form of check_engagement_permission, for scoping
    list / search / feed queries with ``column.in_(...)``: the engagements
    whose role grants it, or every engagement when the permission is one the
    view-all tier grants and a group gives the user VIEW_ALL_ENGAGEMENTS.
    Membership alone is not enough: a role without e.g. finding_view must not
    see findings through a list when the single-item GET refuses them. Role
    bypasses (admin roles) are the caller's, as for check_engagement_permission.

    The view-all half used to be missing, so a view-all user could open an
    engagement and each finding in it, but its findings / assets / test case
    lists came back empty."""
    from sqlalchemy import cast, exists, or_
    from sqlalchemy.dialects.postgresql import JSONB
    from models.engagement import Engagement
    from models.group import user_groups
    from models.permission import EngagementRolePermissions, GroupPermissions, Permission, VIEW_ALL_ENGAGEMENT_GRANTS
    from models.user import User
    assigned = (
        select(EngagementAssignment.engagement_id)
        .join(EngagementRolePermissions, EngagementRolePermissions.role_id == EngagementAssignment.role_id)
        .where(
            EngagementAssignment.user_id == user_id,
            cast(EngagementRolePermissions.permissions, JSONB).contains([permission]),
        )
    )
    if permission not in VIEW_ALL_ENGAGEMENT_GRANTS:
        return assigned.scalar_subquery()
    # Same rule as _has_view_all: an active user in a group granting it.
    view_all = exists(
        select(1)
        .select_from(user_groups)
        .join(GroupPermissions, GroupPermissions.group_id == user_groups.c.group_id)
        .join(User, User.id == user_groups.c.user_id)
        .where(
            user_groups.c.user_id == user_id,
            User.is_active.is_(True),
            cast(GroupPermissions.permissions, JSONB).contains([Permission.VIEW_ALL_ENGAGEMENTS.value]),
        )
    )
    return select(Engagement.id).where(or_(Engagement.id.in_(assigned), view_all)).scalar_subquery()


_ADMIN_ROLES = (UserRole.ADMIN, UserRole.READ_ONLY_ADMIN, UserRole.TEAM_LEAD)


async def can_view_engagement(user_id: str, engagement_id: str, db: AsyncSession) -> bool:
    """Engagement read access with the standard 3-tier gate: admin roles, then
    a group-granted VIEW_ALL_ENGAGEMENTS, then an ENGAGEMENT_VIEW role on the
    engagement. The role is read from the DB, never from client-supplied data.
    """
    from models.user import User
    from models.permission import Permission
    from auth.permissions import has_global_permission

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        return False
    if user.role in _ADMIN_ROLES:
        return True
    if await has_global_permission(user, Permission.VIEW_ALL_ENGAGEMENTS, db):
        return True
    return await check_engagement_permission(user_id, engagement_id, Permission.ENGAGEMENT_VIEW.value, db)


async def resolve_engagement_scope(
    engagement_id: Optional[str],
    db: AsyncSession,
    current_user,
):
    """Resolve the engagement-scoping context for an aggregate-read endpoint.

    Returns ``(is_admin, allowed_eng_subq)``:
      - ``is_admin`` — True for ADMIN / READ_ONLY_ADMIN / TEAM_LEAD; those
        callers bypass engagement scoping entirely.
      - ``allowed_eng_subq`` — a SQLAlchemy scalar subquery yielding the
        engagement ids the caller is assigned to. Use with
        ``column.in_(allowed_eng_subq)`` via ``scope_to_assignments``.

    If ``engagement_id`` is supplied by a non-admin caller, the caller's
    membership on that engagement is verified; if absent, raises 403.
    """
    is_admin = current_user.role in _ADMIN_ROLES
    allowed_eng_subq = (
        select(EngagementAssignment.engagement_id)
        .where(EngagementAssignment.user_id == current_user.id)
        .scalar_subquery()
    )
    if engagement_id and not is_admin:
        member = await db.execute(
            select(EngagementAssignment.user_id).where(
                EngagementAssignment.user_id == current_user.id,
                EngagementAssignment.engagement_id == engagement_id,
            )
        )
        if not member.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this engagement.",
            )
    return is_admin, allowed_eng_subq


def scope_to_assignments(query, column, engagement_id, is_admin, allowed_eng_subq):
    """Apply engagement scoping to an aggregate-read query.

    Use after ``resolve_engagement_scope``:
      - if ``engagement_id`` is supplied, filter the query to that engagement;
      - else if the caller is non-admin, restrict to their assigned engagements;
      - else (admin, no scope) return the query unchanged.
    """
    if engagement_id:
        return query.where(column == engagement_id)
    if not is_admin:
        return query.where(column.in_(allowed_eng_subq))
    return query


# ── stats-page scope toggle ──────────────────────────────────────────
#
# The post-GHSA-ffmc stats endpoints scope counts to the caller's assigned
# engagements. An admin can flip the platform-wide STATS_SCOPE_MODE setting
# to "global" so non-admin operators see platform-wide aggregates instead.
# To make global-mode safe by default, non-admin responses in global mode
# are *anonymised*: engagement/client/user names are stripped, only counts
# and aggregates remain. Scoped mode keeps full identifiers since the data
# is already restricted to the caller's own engagements.

_STATS_SCOPE_MODE_KEY = "STATS_SCOPE_MODE"
_STATS_SCOPE_MODE_DEFAULT = "global"
_STATS_SCOPE_MODE_VALID = {"global", "scoped"}


async def get_stats_scope_mode(db: AsyncSession) -> str:
    """Return the current stats-scope mode ("global" or "scoped").

    Defaults to "global" if the key isn't set yet. Unknown values fall
    back to the default rather than letting a typo lock the page.
    """
    from models.auth_settings import AuthSetting  # avoid import cycle

    result = await db.execute(
        select(AuthSetting.value).where(AuthSetting.key == _STATS_SCOPE_MODE_KEY)
    )
    raw = result.scalar_one_or_none()
    if raw and raw.strip().lower() in _STATS_SCOPE_MODE_VALID:
        return raw.strip().lower()
    return _STATS_SCOPE_MODE_DEFAULT


async def apply_stats_scope(
    engagement_id: Optional[str],
    db: AsyncSession,
    current_user,
):
    """Resolve the scoping context for a stats/analytics endpoint.

    Returns ``(is_admin_effective, allowed_eng_subq, strip_identifiers)``:
      - ``is_admin_effective`` — feed straight into ``scope_to_assignments``.
        True for actual admins, also True for non-admins when the toggle is
        in "global" mode (their query returns platform-wide counts).
      - ``allowed_eng_subq`` — same shape as ``resolve_engagement_scope``.
      - ``strip_identifiers`` — True when the caller is a non-admin in
        global mode; the handler MUST null out engagement/client/user names
        before returning so platform-wide counts don't leak identities.

    Admins always see full data. ``engagement_id`` narrowing still 403s
    a non-admin who isn't on that engagement, regardless of mode — the
    mode only affects the no-engagement-supplied path.
    """
    is_admin = current_user.role in _ADMIN_ROLES

    # Middle tier of the standard 3-tier gate: a group-granted
    # VIEW_ALL_ENGAGEMENTS (e.g. the Team Leads group) is platform-wide read
    # access, so treat it like an admin for stats scoping. Previously only the
    # enum role was consulted, so a user with this grant but no admin role and
    # no assignment on the pinned engagement got a spurious 403. Fail closed —
    # any lookup error leaves is_admin False and the assignment check runs.
    if not is_admin:
        try:
            from auth.permissions import has_global_permission
            from models.permission import Permission
            if await has_global_permission(current_user, Permission.VIEW_ALL_ENGAGEMENTS, db):
                is_admin = True
        except Exception:
            pass

    if engagement_id and not is_admin:
        member = await db.execute(
            select(EngagementAssignment.user_id).where(
                EngagementAssignment.user_id == current_user.id,
                EngagementAssignment.engagement_id == engagement_id,
            )
        )
        if not member.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this engagement.",
            )

    allowed_eng_subq = (
        select(EngagementAssignment.engagement_id)
        .where(EngagementAssignment.user_id == current_user.id)
        .scalar_subquery()
    )

    if is_admin:
        return True, allowed_eng_subq, False

    # Non-admin path. If they pinned an engagement_id they own, scope
    # tightly to it (the mode is irrelevant). Otherwise consult the mode.
    if engagement_id:
        return False, allowed_eng_subq, False

    mode = await get_stats_scope_mode(db)
    if mode == "global":
        # Bypass the scope filter (is_admin_effective=True) but flag
        # the handler to strip names before returning.
        return True, allowed_eng_subq, True
    # scoped mode — behave exactly like resolve_engagement_scope.
    return False, allowed_eng_subq, False


def can_modify_resource(resource_owner_id: str, current_user, engagement_role: Optional[str] = None) -> bool:
    """Check if user can modify a resource."""
    # GHSA-rq7c-4v9x-mjfp issue 1 (CWE-269): READ_ONLY_ADMIN was previously
    # in this allow-list, letting a read-only auditor role silently mutate
    # any resource that routed through can_modify_resource. Dropped here.
    # Read-only administrators keep the aggregate-read bypass in
    # resolve_engagement_scope() below but no longer get modify rights on
    # anything. The broader "sweep READ_ONLY_ADMIN out of write-route admin
    # triplets" cleanup across the ~18 router files that still spell out
    # the tuple explicitly is tracked as a separate todo — this fix closes
    # the specific rq7c sink, not the whole class.
    if current_user.role in [UserRole.ADMIN, UserRole.TEAM_LEAD]:
        return True
    
    # Check engagement-level role if provided
    if engagement_role:
        if engagement_role == "Engagement Lead":
            return True
        # Operators might be allowed based on higher-level logic (e.g. adding vs editing)
    
    # Operators can only modify their own resources
    if current_user.role == UserRole.OPERATOR:
        return resource_owner_id == current_user.id
    
    # Read-only cannot modify anything
    return False



# ─────────────────────────────────────────────────────────────────────────
# Shared engagement-permission helpers.
#
# Routers used to spell these out inline — the admin role triplet, then
# "owner needs X, others need X_ANY" — about a hundred times, and the copies
# drifted (read-only admins let into writes, or kept out of reads; a
# creator bypass that forgot membership). New code, and routers as they're
# touched, should go through these instead.
# ─────────────────────────────────────────────────────────────────────────

# Roles that bypass engagement permission checks. Read-only admins bypass
# only read (view) permissions; writes need an explicit grant.
READ_BYPASS_ROLES = (UserRole.ADMIN, UserRole.READ_ONLY_ADMIN, UserRole.TEAM_LEAD)
WRITE_BYPASS_ROLES = (UserRole.ADMIN, UserRole.TEAM_LEAD)


def _perm_value(permission) -> str:
    return getattr(permission, "value", permission)


def is_read_permission(permission) -> bool:
    """View-style permissions (``*_view`` / ``view_*``) are reads; everything
    else is a write."""
    v = _perm_value(permission)
    return v.startswith("view_") or v.endswith("_view")


def role_bypasses(user, permission) -> bool:
    """True if the user's global role grants ``permission`` on every
    engagement without an assignment."""
    roles = READ_BYPASS_ROLES if is_read_permission(permission) else WRITE_BYPASS_ROLES
    return user.role in roles


def sees_every_engagement(user) -> bool:
    """The roles that read every engagement without an assignment (admin,
    read-only admin, team lead): the bypass behind every ``*_view`` gate,
    for callers that scope by engagement rather than check one permission."""
    return user.role in READ_BYPASS_ROLES


def writes_every_engagement(user) -> bool:
    """The roles that write on every engagement without an assignment
    (admin, team lead; never read-only admin)."""
    return user.role in WRITE_BYPASS_ROLES


def scope_filter(user, column, permission):
    """WHERE clause limiting ``column`` (an engagement id) to the
    engagements where ``user`` holds ``permission``, or None when their role
    bypasses it: the list form of has_engagement_perm.

        if (clause := scope_filter(current_user, Finding.engagement_id, Permission.FINDING_VIEW)) is not None:
            filters.append(clause)
    """
    if role_bypasses(user, permission):
        return None
    return column.in_(engagements_with_permission(user.id, _perm_value(permission)))


async def has_engagement_perm(user, engagement_id: Optional[str], permission, db: AsyncSession) -> bool:
    """Role bypass, else the permission via the user's role on this
    engagement. No engagement → only the bypass roles pass."""
    if role_bypasses(user, permission):
        return True
    if not engagement_id:
        return False
    return await check_engagement_permission(user.id, engagement_id, _perm_value(permission), db)


async def engagement_permissions(user, engagement_id: str, db: AsyncSession) -> set:
    """Every engagement permission the user holds here — the set form of
    has_engagement_perm (role bypasses, the engagement role, the view-all
    tier), for callers that need the whole set rather than one check."""
    from models.permission import ENGAGEMENT_PERMISSIONS, VIEW_ALL_ENGAGEMENT_GRANTS
    if user.role in WRITE_BYPASS_ROLES:
        return {p.value for p in ENGAGEMENT_PERMISSIONS}
    perms = set(await _assigned_permissions(user.id, engagement_id, db))
    if user.role in READ_BYPASS_ROLES:
        perms.update(p.value for p in ENGAGEMENT_PERMISSIONS if is_read_permission(p))
    elif await _has_view_all(user.id, db):
        perms.update(VIEW_ALL_ENGAGEMENT_GRANTS)
    return perms


# Each engagement record type and the permission that reveals its content.
# Aliases cover the spellings the routers use for the same type.
def _type_view_permissions() -> dict:
    from models.permission import Permission as P
    return {
        "finding": P.FINDING_VIEW, "testcase": P.TESTCASE_VIEW, "asset": P.ASSET_VIEW,
        "note": P.NOTE_VIEW, "evidence": P.EVIDENCE_VIEW,
        "cleanup": P.CLEANUP_VIEW, "cleanup_artifact": P.CLEANUP_VIEW,
        "vault": P.VAULT_VIEW, "vault_item": P.VAULT_VIEW,
        "thread": P.DISCUSSION_VIEW, "comment": P.DISCUSSION_VIEW,
    }


async def viewable_types(user, engagement_id: str, db: AsyncSession) -> set:
    """The record types whose content the user may see on this engagement
    (every key of the type map whose *_view they hold, aliases included).

    A response that carries another resource's data (a graph node, a link
    label, an embedded linked item) includes it only when its type is in
    here, matching that resource's own GET. Membership alone isn't enough."""
    held = await engagement_permissions(user, engagement_id, db)
    return {t for t, p in _type_view_permissions().items() if p.value in held}


def _denied(permission, action: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Insufficient permissions. You need the '{_perm_value(permission)}' permission to {action}.",
    )


async def require_engagement_perm(user, engagement_id: Optional[str], permission, db: AsyncSession,
                                  *, action: str = "do this") -> None:
    """403 unless has_engagement_perm. ``action`` completes the message:
    "...need the 'finding_edit' permission to <action>."."""
    if not await has_engagement_perm(user, engagement_id, permission, db):
        raise _denied(permission, action)


def owned_perm(user, owner_id: Optional[str], own_permission, any_permission):
    """The permission that applies to acting on a record: the base one on
    your own record, the ``*_ANY`` one on anyone else's."""
    return own_permission if owner_id and owner_id == user.id else any_permission


async def require_owned_perm(user, engagement_id: Optional[str], owner_id: Optional[str],
                             own_permission, any_permission, db: AsyncSession,
                             *, action: str = "do this") -> None:
    """The owner-vs-ANY check: owners need ``own_permission``, everyone else
    ``any_permission`` (bypass roles pass either way)."""
    await require_engagement_perm(
        user, engagement_id, owned_perm(user, owner_id, own_permission, any_permission), db, action=action,
    )


def assert_same_engagement(expected: Optional[str], actual: Optional[str], what: str = "item") -> None:
    """400 when a referenced record belongs to another engagement (the
    cross-engagement link / move guard)."""
    if expected and actual != expected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The {what} belongs to a different engagement.",
        )
