"""
Permission checking utilities for RBAC system.

Global (site-wide, group-granted) permissions. Engagement permissions live in
auth/rbac.py (has_engagement_perm / require_engagement_perm and the set form,
engagement_permissions).
"""

from fastapi import HTTPException, status
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from models.user import User, UserRole
from models.permission import Permission, GroupPermissions, EngagementRolePermissions, GLOBAL_PERMISSIONS, ENGAGEMENT_PERMISSIONS
from models.group import Group, user_groups
from models.associations import EngagementAssignment


# View-style permissions are reads (one rule, shared with the engagement checks).
from auth.rbac import is_read_permission as _is_read_permission  # noqa: E402
from auth.rbac import sees_every_engagement, writes_every_engagement, permission_denied  # noqa: E402


def holds_every_global_permission(user) -> bool:
    """ADMIN holds every global permission without a group grant. Read-only
    admins hold the read-style ones (see has_global_permission)."""
    from models.user import UserRole
    return user.role == UserRole.ADMIN


async def has_global_permission(
    user: User,
    permission: Permission,
    db: AsyncSession
) -> bool:
    """
    Check if user has a global permission via their group memberships.

    Args:
        user: The user to check permissions for
        permission: The permission to verify
        db: Database session

    Returns:
        bool: True if user has the permission, False otherwise
    """
    from models.user import UserRole
    # ADMIN bypasses all checks. READ_ONLY_ADMIN bypasses only read-style
    # permissions — write actions still go through the group membership
    # check below (and will fall through to False unless an explicit
    # group grants it).
    if holds_every_global_permission(user):
        return True
    if user.role == UserRole.READ_ONLY_ADMIN and _is_read_permission(permission):
        return True
    if user.role == UserRole.READ_ONLY and not _is_read_permission(permission):
        return False  # the read-only role holds no write permission, whatever its groups grant
    
    # Verify this is actually a global permission
    if permission not in GLOBAL_PERMISSIONS:
        return False
    
    # Query all groups the user belongs to
    query = (
        select(GroupPermissions.permissions)
        .join(Group, GroupPermissions.group_id == Group.id)
        .join(user_groups, Group.id == user_groups.c.group_id)
        .where(user_groups.c.user_id == user.id)
    )
    
    result = await db.execute(query)
    all_group_permissions = result.scalars().all()
    
    # Check if any group grants this permission
    for group_perms in all_group_permissions:
        if group_perms and permission.value in group_perms:
            return True
    
    return False




def _role_global_permissions(user: User) -> set:
    """The global permissions the role carries before any group grant."""
    if holds_every_global_permission(user):
        return {p.value for p in GLOBAL_PERMISSIONS}
    if user.role == UserRole.READ_ONLY_ADMIN:
        return {p.value for p in GLOBAL_PERMISSIONS if _is_read_permission(p)}
    return set()


async def _group_grants(user_ids, db: AsyncSession) -> dict:
    """user id -> union of the global permissions their groups grant."""
    held: dict = {uid: set() for uid in user_ids}
    if not held:
        return held
    result = await db.execute(
        select(user_groups.c.user_id, GroupPermissions.permissions)
        .join(GroupPermissions, GroupPermissions.group_id == user_groups.c.group_id)
        .where(user_groups.c.user_id.in_(list(held)))
    )
    for uid, perms in result.all():
        held[uid].update(perms or [])
    return held


async def users_with_global_permission(permission: Permission, db: AsyncSession) -> list[str]:
    """Ids of the active users who hold a global permission (role or group
    grant): who to notify for a library's review queue, say."""
    users = (await db.execute(select(User).where(User.is_active.is_(True)))).scalars().all()
    grants = await _group_grants([u.id for u in users], db)
    return [u.id for u in users
            if permission.value in _role_global_permissions(u) or permission.value in grants[u.id]]


async def global_permission_set(user: User, db: AsyncSession) -> set:
    """Every global permission value the user effectively holds — the set
    form of has_global_permission, for subset ("ceiling") checks."""
    if holds_every_global_permission(user):
        return _role_global_permissions(user)
    grants = (await _group_grants([user.id], db))[user.id]
    return (_role_global_permissions(user) | grants) & {p.value for p in GLOBAL_PERMISSIONS}


async def engagement_permission_ceiling(user: User, db: AsyncSession) -> set:
    """The engagement permissions a user may put on (or take off) an
    engagement role: everything for ADMIN and TEAM_LEAD (both bypass
    engagement permissions everywhere), otherwise the union of what they
    hold in any engagement they're assigned to, plus the view permissions
    their role / VIEW_ALL_ENGAGEMENTS grant. Roles are global templates, so
    "held somewhere" is the only meaningful comparison."""
    every = {p.value for p in ENGAGEMENT_PERMISSIONS}
    if writes_every_engagement(user):
        return every
    held = set()
    if sees_every_engagement(user):
        held = {p.value for p in ENGAGEMENT_PERMISSIONS if _is_read_permission(p)}
    if Permission.VIEW_ALL_ENGAGEMENTS.value in await global_permission_set(user, db):
        # The one definition of what view-all holds (no vault_view: stored
        # credentials still need an engagement role). A local copy here
        # had vault_view, so a role manager with only view-all could put
        # it on a role.
        from models.permission import VIEW_ALL_ENGAGEMENT_GRANTS
        held.update(VIEW_ALL_ENGAGEMENT_GRANTS)
    result = await db.execute(
        select(EngagementRolePermissions.permissions)
        .join(EngagementAssignment, EngagementRolePermissions.role_id == EngagementAssignment.role_id)
        .where(EngagementAssignment.user_id == user.id)
    )
    for perms in result.scalars().all():
        held.update(perms or [])
    return held & every


async def group_permission_set(group_ids, db: AsyncSession) -> set:
    """Union of the global permissions granted by the given groups."""
    if not group_ids:
        return set()
    result = await db.execute(
        select(GroupPermissions.permissions).where(GroupPermissions.group_id.in_(list(group_ids)))
    )
    held = set()
    for perms in result.scalars().all():
        held.update(perms or [])
    return held


async def require_global_permission(
    permission: Permission,
    user: User,
    db: AsyncSession,
    action: str = "do this",
) -> None:
    """403 (``permission_denied``, naming the permission) unless the user holds
    the global ``permission``. ``action`` completes the message: "...need the
    'manage_clients' permission to <action>."."""
    if not await has_global_permission(user, permission, db):
        raise permission_denied(permission, action)


def is_auditor(user: User) -> bool:
    """The read-only admin: reads every admin surface, writes nothing. The one
    place the auditor-read rule names the role."""
    return user.role == UserRole.READ_ONLY_ADMIN


async def has_global_permission_or_auditor(user: User, permission: Permission, db: AsyncSession) -> bool:
    """For reading an admin surface: the auditor, or a holder of ``permission``
    (typically the surface's manage permission)."""
    return is_auditor(user) or await has_global_permission(user, permission, db)


async def require_global_permission_or_auditor(
    permission: Permission, user: User, db: AsyncSession, action: str = "do this",
) -> None:
    """Raising form of ``has_global_permission_or_auditor``: the read-only
    admin passes, everyone else needs ``permission``."""
    if is_auditor(user):
        return
    await require_global_permission(permission, user, db, action)


# Roles a delegated (non-ADMIN) user manager may hand out or act on: the
# ordinary ones, plus their own role. ADMIN / READ_ONLY_ADMIN / TEAM_LEAD
# all carry role-level bypasses, so granting one is an escalation.
_ORDINARY_ROLES = {UserRole.OPERATOR, UserRole.READ_ONLY}


async def guard_user_admin_action(
    actor: User,
    db: AsyncSession,
    *,
    target: Optional[User] = None,
    new_role: Optional[UserRole] = None,
    added_group_ids=None,
) -> None:
    """Least-privilege ceiling for MANAGE_USERS holders (mirrors the group
    permission ceiling in routers/permissions.py). A non-ADMIN user manager
    may not assign a role above their own, may not act on an account that
    holds a role or global permissions they don't (resetting its password
    or editing its groups would hand them that access), and may only add
    users to groups whose permissions they already hold."""
    if holds_every_global_permission(actor):
        return
    allowed_roles = _ORDINARY_ROLES | {actor.role}
    if new_role is not None and new_role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only an admin can assign the {new_role.value} role",
        )
    actor_perms = None
    if target is not None:
        if target.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Only an admin can manage a {target.role.value} account",
            )
        actor_perms = await global_permission_set(actor, db)
        if not await global_permission_set(target, db) <= actor_perms:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot manage an account that holds permissions you do not",
            )
    if added_group_ids:
        if actor_perms is None:
            actor_perms = await global_permission_set(actor, db)
        if not await group_permission_set(added_group_ids, db) <= actor_perms:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot add a user to a group that grants permissions you do not hold",
            )


async def manageable_user_ids(actor: User, users, db: AsyncSession) -> set:
    """Which of ``users`` the actor may act on: the target half of
    guard_user_admin_action for a whole list, in one query, so a list can
    show an account's actions only where the API will allow them. (The
    caller still checks the manage permission itself.)"""
    if holds_every_global_permission(actor):
        return {u.id for u in users}
    allowed_roles = _ORDINARY_ROLES | {actor.role}
    candidates = [u for u in users if u.role in allowed_roles]
    if not candidates:
        return set()
    actor_perms = await global_permission_set(actor, db)
    every = {p.value for p in GLOBAL_PERMISSIONS}
    grants = await _group_grants([u.id for u in candidates], db)
    return {u.id for u in candidates
            if ((_role_global_permissions(u) | grants[u.id]) & every) <= actor_perms}
