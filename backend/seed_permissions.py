"""
Seed default groups and engagement roles with appropriate permissions.
This should be run on application startup.
"""
import logging

from sqlalchemy import select
from database import AsyncSessionLocal
from models.group import Group
from models.engagement_role import EngagementRole
from models.permission import (
    Permission,
    GroupPermissions,
    EngagementRolePermissions
)

logger = logging.getLogger(__name__)


async def seed_default_groups_and_roles():
    """Seed default groups and roles if they don't exist."""
    
    async with AsyncSessionLocal() as db:
        # ============ Define Default Groups ============
        default_groups = [
            {
                "name": "Team Leads",
                "description": "Project leads who can create and manage engagements",
                "is_system": False,
                "is_default": False,
                "permissions": [
                    # Main-nav pages (the tab is hidden without these).
                    Permission.STATS_VIEW.value,
                    Permission.REMEDIATION_VIEW.value,
                    Permission.TEMPLATE_VIEW.value,
                    Permission.TAG_VIEW.value,
                    Permission.CLIENT_VIEW.value,
                    Permission.PLANNING_VIEW.value,
                    Permission.VIEW_ALL_USERS.value,
                    Permission.VIEW_ALL_ENGAGEMENTS.value,
                    Permission.CREATE_ENGAGEMENT.value,
                    Permission.MANAGE_FINDING_TEMPLATES.value,
                    Permission.MANAGE_TESTCASE_TEMPLATES.value,
                    Permission.MANAGE_REPORT_LAYOUT_TEMPLATES.value,
                    Permission.MANAGE_REPORT_THEMES.value,
                    Permission.CALENDAR_VIEW.value,
                    Permission.CALENDAR_CREATE.value,
                    Permission.CALENDAR_EDIT.value,
                    Permission.CALENDAR_DELETE.value,
                    Permission.AUTOMATION_VIEW.value,
                    Permission.AUTOMATION_CREATE.value,
                    Permission.AUTOMATION_EDIT.value,
                    Permission.AUTOMATION_DELETE.value,
                    Permission.OVERRIDE_ENGAGEMENT_WORKFLOW.value,
                    Permission.INTEL_VIEW.value,
                    Permission.INTEL_CREATE.value,
                    Permission.INTEL_EDIT.value,
                    Permission.INTEL_DELETE.value,
                    Permission.INTEL_MANAGE_FEEDS.value,
                    Permission.INFRA_VIEW.value,
                    Permission.INFRA_CREATE.value,
                    Permission.INFRA_EDIT.value,
                    Permission.INFRA_DELETE.value,
                    Permission.SKILL_VIEW.value,
                    Permission.SKILL_CREATE.value,
                    Permission.SKILL_EDIT.value,
                    Permission.SKILL_DELETE.value,
                    Permission.SKILL_MANAGE_CATEGORIES.value,
                    Permission.RUNBOOK_EDIT.value,
                    Permission.RUNBOOK_DELETE.value,
                    Permission.MANAGE_DASHBOARD_WIDGETS.value,
                    # Marking/classification profiles were previously lead-accessible.
                    Permission.MANAGE_MARKING_PROFILES.value,
                ]
            },
            {
                "name": "Default",
                "description": "Default group for all new users",
                "is_system": True,
                "is_default": True,
                "permissions": [
                    # VIEW_ALL_ENGAGEMENTS deliberately NOT granted here: it grants
                    # platform-wide view of every engagement's findings/assets/vault/
                    # etc. (via the override map) plus proposed engagements. New users
                    # see only engagements they're assigned to (need-to-know); grant
                    # VIEW_ALL_ENGAGEMENTS via the Team Leads group or explicitly.
                    Permission.VIEW_ALL_USERS.value,
                    Permission.CALENDAR_VIEW.value,
                    Permission.CALENDAR_CREATE.value,
                    Permission.CALENDAR_EDIT.value,
                    Permission.CALENDAR_DELETE.value,
                    Permission.INTEL_VIEW.value,
                    Permission.INFRA_VIEW.value,
                    Permission.SKILL_VIEW.value,
                    # Main-nav pages (the tab is hidden without these).
                    Permission.STATS_VIEW.value,
                    Permission.REMEDIATION_VIEW.value,
                    Permission.TEMPLATE_VIEW.value,
                    Permission.TAG_VIEW.value,
                ]
            },
            {
                "name": "Read-Only Users",
                "description": "Users with view-only access to engagements they're assigned to",
                "is_system": False,
                "is_default": False,
                "permissions": [
                    Permission.VIEW_ALL_USERS.value,
                    Permission.CALENDAR_VIEW.value,
                    Permission.INTEL_VIEW.value,
                    Permission.INFRA_VIEW.value,
                    Permission.SKILL_VIEW.value,
                    # Main-nav pages (the tab is hidden without these).
                    Permission.STATS_VIEW.value,
                    Permission.REMEDIATION_VIEW.value,
                    Permission.TEMPLATE_VIEW.value,
                    Permission.TAG_VIEW.value,
                ]
            },
        ]
        
        # ============ Define Default Engagement Roles ============
        default_engagement_roles = [
            {
                "name": "Engagement Lead",
                "description": "Full control over engagement including member management",
                "permissions": [
                    # All engagement permissions
                    Permission.ENGAGEMENT_VIEW.value,
                    Permission.ENGAGEMENT_EDIT.value,
                    Permission.ENGAGEMENT_DELETE.value,
                    Permission.ENGAGEMENT_MANAGE_MEMBERS.value,
                    Permission.FINDING_VIEW.value,
                    Permission.FINDING_CREATE.value,
                    Permission.FINDING_EDIT.value,
                    Permission.FINDING_DELETE.value,
                    Permission.FINDING_EDIT_ANY.value,
                    Permission.FINDING_DELETE_ANY.value,
                    Permission.ASSET_VIEW.value,
                    Permission.ASSET_CREATE.value,
                    Permission.ASSET_EDIT.value,
                    Permission.ASSET_DELETE.value,
                    Permission.ASSET_EDIT_ANY.value,
                    Permission.ASSET_DELETE_ANY.value,
                    Permission.TESTCASE_VIEW.value,
                    Permission.TESTCASE_CREATE.value,
                    Permission.TESTCASE_EDIT.value,
                    Permission.TESTCASE_DELETE.value,
                    Permission.TESTCASE_EDIT_ANY.value,
                    Permission.TESTCASE_DELETE_ANY.value,
                    Permission.EVIDENCE_VIEW.value,
                    Permission.EVIDENCE_CREATE.value,
                    Permission.EVIDENCE_EDIT.value,
                    Permission.EVIDENCE_EDIT_ANY.value,
                    Permission.EVIDENCE_DELETE.value,
                    Permission.EVIDENCE_DELETE_ANY.value,
                    Permission.VAULT_VIEW.value,
                    Permission.VAULT_CREATE.value,
                    Permission.VAULT_EDIT.value,
                    Permission.VAULT_DELETE.value,
                    Permission.VAULT_EDIT_ANY.value,
                    Permission.VAULT_DELETE_ANY.value,
                    Permission.DISCUSSION_VIEW.value,
                    Permission.DISCUSSION_CREATE.value,
                    Permission.DISCUSSION_EDIT.value,
                    Permission.DISCUSSION_DELETE.value,
                    Permission.DISCUSSION_EDIT_ANY.value,
                    Permission.DISCUSSION_DELETE_ANY.value,
                    Permission.REPORT_VIEW.value,
                    Permission.REPORT_GENERATE.value,
                    Permission.REPORT_FINALIZE.value,
                    Permission.NOTE_VIEW.value,
                    Permission.NOTE_CREATE.value,
                    Permission.NOTE_EDIT.value,
                    Permission.NOTE_DELETE.value,
                    Permission.NOTE_EDIT_ANY.value,
                    Permission.NOTE_DELETE_ANY.value,
                    Permission.CLEANUP_VIEW.value,
                    Permission.CLEANUP_CREATE.value,
                    Permission.CLEANUP_EDIT.value,
                    Permission.CLEANUP_DELETE.value,
                    Permission.CLEANUP_EDIT_ANY.value,
                    Permission.CLEANUP_DELETE_ANY.value,
                ]
            },
            {
                "name": "Operator",
                "description": "Standard operator with create/edit/delete on own resources",
                "permissions": [
                    Permission.ENGAGEMENT_VIEW.value,
                    Permission.FINDING_VIEW.value,
                    Permission.FINDING_CREATE.value,
                    Permission.FINDING_EDIT.value,
                    Permission.FINDING_DELETE.value,
                    Permission.ASSET_VIEW.value,
                    Permission.ASSET_CREATE.value,
                    Permission.ASSET_EDIT.value,
                    Permission.ASSET_DELETE.value,
                    Permission.TESTCASE_VIEW.value,
                    Permission.TESTCASE_CREATE.value,
                    Permission.TESTCASE_EDIT.value,
                    Permission.TESTCASE_DELETE.value,
                    Permission.EVIDENCE_VIEW.value,
                    Permission.EVIDENCE_CREATE.value,
                    Permission.EVIDENCE_EDIT.value,
                    Permission.EVIDENCE_DELETE.value,
                    Permission.VAULT_VIEW.value,
                    Permission.VAULT_CREATE.value,
                    Permission.VAULT_EDIT.value,
                    Permission.VAULT_DELETE.value,
                    Permission.DISCUSSION_VIEW.value,
                    Permission.DISCUSSION_CREATE.value,
                    Permission.DISCUSSION_EDIT.value,
                    Permission.DISCUSSION_DELETE.value,
                    Permission.REPORT_VIEW.value,
                    Permission.NOTE_VIEW.value,
                    Permission.NOTE_CREATE.value,
                    Permission.NOTE_EDIT.value,
                    Permission.NOTE_DELETE.value,
                    Permission.CLEANUP_VIEW.value,
                    Permission.CLEANUP_CREATE.value,
                    Permission.CLEANUP_EDIT.value,
                    Permission.CLEANUP_DELETE.value,
                ]
            },
            {
                "name": "Observer",
                "description": "View-only access to engagement resources",
                "permissions": [
                    Permission.ENGAGEMENT_VIEW.value,
                    Permission.FINDING_VIEW.value,
                    Permission.ASSET_VIEW.value,
                    Permission.TESTCASE_VIEW.value,
                    Permission.EVIDENCE_VIEW.value,
                    Permission.VAULT_VIEW.value,
                    Permission.DISCUSSION_VIEW.value,
                    Permission.REPORT_VIEW.value,
                    Permission.NOTE_VIEW.value,
                    Permission.CLEANUP_VIEW.value,
                ]
            },
        ]
        
        # ============ Seed Groups ============
        # Non-system defaults are created at most once (see utils/seed_ledger):
        # one an admin deleted used to come back on the next restart. System
        # groups (e.g. "Default") are always ensured.
        from utils.seed_ledger import SeedLedger
        group_ledger = await SeedLedger.open(db, "groups", Group)
        role_ledger = await SeedLedger.open(db, "engagement_roles", EngagementRole)
        for group_data in default_groups:
            # Check if group exists
            result = await db.execute(
                select(Group).where(Group.name == group_data["name"])
            )
            existing_group = result.scalars().first()
            wanted = group_data.get("is_system", False) or group_ledger.should_create(group_data["name"])
            group_ledger.mark(group_data["name"])

            if not existing_group and not wanted:
                continue
            if not existing_group:
                # Create group
                # A renamed default group isn't found by name above; don't
                # plant a second default next to it (one default at most).
                make_default = group_data.get("is_default", False) and (await db.execute(
                    select(Group.id).where(Group.is_default == True).limit(1)  # noqa: E712
                )).scalar_one_or_none() is None
                new_group = Group(
                    name=group_data["name"],
                    description=group_data["description"],
                    is_system=group_data.get("is_system", False),
                    is_default=make_default,
                )
                db.add(new_group)
                await db.flush()
                
                # Create permissions
                group_perms = GroupPermissions(
                    group_id=new_group.id,
                    permissions=group_data["permissions"]
                )
                db.add(group_perms)
                logger.info(f"Created group: {group_data['name']}")
            else:
                # GHSA-28f5-4wcg-9pwv: leave existing groups untouched on
                # restart. The previous behaviour set-unioned the hard-coded
                # seed list back into the DB row on every boot and force-set
                # is_default=True, which silently re-granted permissions an
                # administrator had deliberately revoked and re-defaulted
                # groups the admin had un-defaulted. New permission constants
                # introduced by an upgrade no longer auto-land here — the
                # admin must add them via the admin UI, or a release ships
                # them as a SEED_REVISIONS entry (applied once, additively).
                #
                # The one remaining mutation: backfill the permissions row if
                # it's missing entirely (group row present but no
                # GroupPermissions). That isn't a revoke-revert; it's repair
                # for a deployment whose seed never finished.
                result = await db.execute(
                    select(GroupPermissions).where(GroupPermissions.group_id == existing_group.id)
                )
                existing_perms = result.scalar_one_or_none()
                if existing_perms:
                    logger.debug(
                        "seed_default_groups_and_roles: group %r exists, leaving permissions untouched",
                        group_data["name"],
                    )
                else:
                    group_perms = GroupPermissions(
                        group_id=existing_group.id,
                        permissions=group_data["permissions"]
                    )
                    db.add(group_perms)
                    logger.info(f"Created missing permissions for group: {group_data['name']}")
        
        # ============ Seed Engagement Roles ============
        for role_data in default_engagement_roles:
            # Check if role exists
            result = await db.execute(
                select(EngagementRole).where(EngagementRole.name == role_data["name"])
            )
            existing_role = result.scalars().first()
            wanted = role_ledger.should_create(role_data["name"])
            role_ledger.mark(role_data["name"])

            if not existing_role and not wanted:
                continue
            if not existing_role:
                # Create role
                new_role = EngagementRole(
                    name=role_data["name"],
                    description=role_data["description"]
                )
                db.add(new_role)
                await db.flush()
                
                # Create permissions
                role_perms = EngagementRolePermissions(
                    role_id=new_role.id,
                    permissions=role_data["permissions"]
                )
                db.add(role_perms)
                logger.info(f"Created engagement role: {role_data['name']}")
            else:
                # GHSA-28f5-4wcg-9pwv: same "no auto-merge into existing rows"
                # rule as the groups path above. Only backfill a missing
                # permissions row.
                result = await db.execute(
                    select(EngagementRolePermissions).where(EngagementRolePermissions.role_id == existing_role.id)
                )
                existing_perms = result.scalar_one_or_none()
                if existing_perms:
                    logger.debug(
                        "seed_default_groups_and_roles: engagement role %r exists, leaving permissions untouched",
                        role_data["name"],
                    )
                else:
                    role_perms = EngagementRolePermissions(
                        role_id=existing_role.id,
                        permissions=role_data["permissions"]
                    )
                    db.add(role_perms)
                    logger.info(f"Created missing permissions for role: {role_data['name']}")
        
        await group_ledger.save()
        await role_ledger.save()
        await apply_seed_revisions(db)

        await db.commit()
        logger.info("Default groups and roles seeded/verified")


# ============ Seed revisions ============
# Existing groups/roles are never re-merged with the seed lists above
# (GHSA-28f5), so a permission a release adds to a default group would only
# reach fresh installs. Each SEED_REVISIONS entry is a one-shot, additive
# grant to the named default group / engagement role, applied once per
# deployment and tracked by the watermark in auth_settings. A grant an admin
# later revokes stays revoked: the revision never runs again.
#
# To ship a new default permission: add it to the seed list above AND append
# a new revision here. Never edit or renumber a released revision.
SEED_REVISIONS: list[dict] = [
    {
        # Permissions added to the seed lists after GHSA-28f5 (1.3.x–1.5.x)
        # that never reached existing deployments.
        "revision": 1,
        "groups": {
            "Team Leads": [Permission.MANAGE_MARKING_PROFILES.value],
        },
        "roles": {
            "Engagement Lead": [Permission.EVIDENCE_EDIT.value, Permission.EVIDENCE_EDIT_ANY.value],
            "Operator": [Permission.EVIDENCE_EDIT.value],
        },
    },
    {
        # "All engagement permissions" lacked the asset / test case / vault
        # _ANY pairs (1.9.5), so a lead who isn't a team lead couldn't edit,
        # delete or (since links follow the owner rule) re-link a colleague's.
        "revision": 2,
        "groups": {},
        "roles": {
            "Engagement Lead": [
                Permission.ASSET_EDIT_ANY.value, Permission.ASSET_DELETE_ANY.value,
                Permission.TESTCASE_EDIT_ANY.value, Permission.TESTCASE_DELETE_ANY.value,
                Permission.VAULT_EDIT_ANY.value, Permission.VAULT_DELETE_ANY.value,
            ],
        },
    },
    {
        # 1.9.8: team leads could edit automations but not delete them; the
        # workflow bypass (COMPLETED lock, status matrix, two-person rule)
        # moved from the team-lead role to a grantable permission.
        "revision": 3,
        "groups": {
            "Team Leads": [Permission.AUTOMATION_DELETE.value, Permission.OVERRIDE_ENGAGEMENT_WORKFLOW.value],
        },
        "roles": {},
    },
    {
        # 2.9: issuing a final report version needs report_finalize. The
        # Engagement Lead role holds every engagement permission; nobody
        # else gets it by default (team leads and admins bypass).
        "revision": 4,
        "groups": {},
        "roles": {"Engagement Lead": [Permission.REPORT_FINALIZE.value]},
    },
]

SEED_REVISION_KEY = "seed_permissions_revision"


async def apply_seed_revisions(db) -> int:
    """Apply SEED_REVISIONS above the stored watermark; returns the new watermark.
    Groups/roles that were renamed or deleted are skipped (nothing to grant to).
    """
    from models.auth_settings import AuthSetting

    setting = await db.get(AuthSetting, SEED_REVISION_KEY)
    try:
        current = int(setting.value) if setting and setting.value else 0
    except ValueError:
        current = 0
    pending = sorted((r for r in SEED_REVISIONS if r["revision"] > current), key=lambda r: r["revision"])
    if not pending:
        return current

    async def _grant(model, perms_model, fk, name, perms):
        row = (await db.execute(select(model).where(model.name == name))).scalar_one_or_none()
        if row is None:
            return
        pr = (await db.execute(select(perms_model).where(getattr(perms_model, fk) == row.id))).scalar_one_or_none()
        if pr is None:
            return
        have = list(pr.permissions or [])
        added = [p for p in perms if p not in have]
        if added:
            pr.permissions = have + added  # reassign so the JSON column is flagged dirty
            logger.info(f"Seed revision: granted {', '.join(added)} to {name}")

    for rev in pending:
        for name, perms in rev.get("groups", {}).items():
            await _grant(Group, GroupPermissions, "group_id", name, perms)
        for name, perms in rev.get("roles", {}).items():
            await _grant(EngagementRole, EngagementRolePermissions, "role_id", name, perms)

    latest = pending[-1]["revision"]
    if setting is None:
        db.add(AuthSetting(key=SEED_REVISION_KEY, value=str(latest), is_encrypted=False))
    else:
        setting.value = str(latest)
    return latest
