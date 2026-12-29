"""Model factories shared by the test modules: an engagement, an engagement
role with given permissions, an assignment, a finding. Test files import
these from here, not from one another."""

from __future__ import annotations

import uuid

from models.associations import EngagementAssignment
from models.engagement import Engagement, EngagementStatus
from models.engagement_role import EngagementRole
from models.finding import Finding, Severity
from models.testcase import TestCase
from models.permission import EngagementRolePermissions, Permission


async def _make_engagement(db_session, **overrides) -> Engagement:
    """Insert a minimal valid Engagement row (name/client_name/engagement_type
    are the NOT NULL columns without a default; status defaults)."""
    fields = dict(
        id=str(uuid.uuid4()),
        name=f"Eng {uuid.uuid4().hex[:8]}",
        client_name="Acme Corp",
        engagement_type="Red Team",
        status=EngagementStatus.IN_PROGRESS,
    )
    fields.update(overrides)
    eng = Engagement(**fields)
    db_session.add(eng)
    await db_session.flush()
    return eng


async def _make_engagement_role(db_session, permissions: list[str]) -> EngagementRole:
    """Create an EngagementRole plus its EngagementRolePermissions row.

    ``check_engagement_permission`` joins EngagementRolePermissions →
    EngagementRole → EngagementAssignment on ``role_id`` and looks up the
    required permission in the JSON ``permissions`` list, so a member is only
    authorized when their assignment points at a role carrying the permission.
    """
    role = EngagementRole(
        id=str(uuid.uuid4()),
        name=f"role_{uuid.uuid4().hex[:8]}",
        description="test engagement role",
    )
    db_session.add(role)
    await db_session.flush()
    db_session.add(
        EngagementRolePermissions(role_id=role.id, permissions=list(permissions))
    )
    await db_session.flush()
    return role


async def _assign(db_session, user, engagement, role) -> EngagementAssignment:
    """Make ``user`` a member of ``engagement`` with ``role``."""
    assignment = EngagementAssignment(
        user_id=user.id,
        engagement_id=engagement.id,
        role_id=role.id,
    )
    db_session.add(assignment)
    await db_session.flush()
    return assignment


async def _make_finding(db_session, engagement, **overrides) -> Finding:
    fields = dict(
        id=str(uuid.uuid4()),
        engagement_id=engagement.id,
        title="Seeded finding",
        description="A finding for the IDOR boundary test.",
        severity=Severity.HIGH,
    )
    fields.update(overrides)
    finding = Finding(**fields)
    db_session.add(finding)
    await db_session.flush()
    return finding


async def _make_testcase(db, engagement_id, title="Exploit") -> TestCase:
    tc = TestCase(
        id=str(uuid.uuid4()), engagement_id=engagement_id, title=title,
        category="web", description="d",
    )
    db.add(tc)
    await db.flush()
    return tc


async def _grant(db, user, *perms):
    from models.group import Group, user_groups
    from models.permission import GroupPermissions
    g = Group(id=str(uuid.uuid4()), name=f"sec_{uuid.uuid4().hex[:6]}")
    db.add(g)
    await db.flush()
    db.add(GroupPermissions(group_id=g.id, permissions=list(perms)))
    await db.execute(user_groups.insert().values(user_id=user.id, group_id=g.id))
    await db.flush()


async def _join(db, user, group):
    from models.group import user_groups
    await db.execute(user_groups.insert().values(user_id=user.id, group_id=group.id))
    await db.flush()


async def _group(db, *perms):
    from models.group import Group
    from models.permission import GroupPermissions
    g = Group(id=str(uuid.uuid4()), name=f"g_{uuid.uuid4().hex[:6]}")
    db.add(g)
    await db.flush()
    db.add(GroupPermissions(group_id=g.id, permissions=list(perms)))
    await db.flush()
    return g


async def _view_all_user(db_session, make_user):
    from models.group import Group, user_groups
    from models.permission import GroupPermissions
    u = await make_user()
    g = Group(id=str(uuid.uuid4()), name=f"view-all {uuid.uuid4().hex[:6]}")
    db_session.add(g)
    await db_session.flush()
    db_session.add(GroupPermissions(group_id=g.id, permissions=[Permission.VIEW_ALL_ENGAGEMENTS.value]))
    await db_session.execute(user_groups.insert().values(user_id=u.id, group_id=g.id))
    await db_session.flush()
    return u


async def _save_generated(client, engagement_id, body: bytes, filename="Report.pdf", *, settings=None,
                          label=None, pin=False):
    """Save ``body`` as a report RedWire generated with ``settings``, as a
    render job does (no route takes a report's bytes from a client), for the
    user ``authenticate_as`` set. Answers like the route would: a response
    with ``status_code`` and ``json()``."""
    import json

    import httpx
    from fastapi import HTTPException

    import main
    from models.engagement import Engagement
    from routers.reports import store_generated_report
    from utils.storage_tx import settle
    db = client.db_session
    try:
        saved = await store_generated_report(
            db, await db.get(Engagement, engagement_id), body, filename,
            settings=None if settings is None else json.dumps(settings), label=label, pin=pin,
            user=main.app.state.test_user)
        return httpx.Response(201, json=saved)
    except HTTPException as exc:
        return httpx.Response(exc.status_code, json={"detail": exc.detail})
    finally:
        await settle(db)
