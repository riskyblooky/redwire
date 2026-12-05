"""Engagement status transitions and who may bypass them."""

from __future__ import annotations
import uuid
from models.engagement import Engagement, EngagementStatus
from utils.engagement_status import transition_allowed


S = EngagementStatus

async def _engagement(db, owner, status=S.IN_PROGRESS):
    eng = Engagement(id=str(uuid.uuid4()), name="Status Test", client_name="ACME",
                     engagement_type="external_pentest", status=status, created_by=owner.id)
    db.add(eng)
    await db.flush()
    return eng


def test_transition_matrix():
    assert transition_allowed(S.PROPOSED, S.REPORTING)          # forward, any distance
    assert not transition_allowed(S.PROPOSED, S.COMPLETED)      # COMPLETED only from REPORTING
    assert transition_allowed(S.REPORTING, S.COMPLETED)
    assert transition_allowed(S.REPORTING, S.IN_PROGRESS)       # back one
    assert not transition_allowed(S.REPORTING, S.PLANNING)      # back two
    assert transition_allowed(S.SCOPING, S.ON_HOLD)
    assert transition_allowed(S.ON_HOLD, S.PROPOSED)
    assert not transition_allowed(S.ON_HOLD, S.COMPLETED)
    assert not transition_allowed(S.COMPLETED, S.REPORTING)
    assert transition_allowed(S.PLANNING, S.PLANNING)


async def test_non_admin_cannot_skip_to_completed(client, db_session, make_user, authenticate_as, monkeypatch):
    import auth.rbac as rbac
    import routers.engagements as eng_router

    async def _allow(*_a, **_k):
        return True
    monkeypatch.setattr(rbac, "check_engagement_permission", _allow)
    monkeypatch.setattr(eng_router, "check_engagement_permission", _allow, raising=False)

    op = await make_user(role="operator", username=f"st_op_{uuid.uuid4().hex[:6]}")
    eng = await _engagement(db_session, op, S.IN_PROGRESS)
    authenticate_as(op)

    bad = await client.put(f"/engagements/{eng.id}", json={"status": "COMPLETED"})
    assert bad.status_code == 409, bad.text
    assert "REPORTING" in bad.json()["detail"]

    ok = await client.put(f"/engagements/{eng.id}", json={"status": "REPORTING"})
    assert ok.status_code == 200, ok.text


async def test_admin_bypasses_transition_rules(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin", username=f"st_ad_{uuid.uuid4().hex[:6]}")
    eng = await _engagement(db_session, admin, S.PROPOSED)
    authenticate_as(admin)
    resp = await client.put(f"/engagements/{eng.id}", json={"status": "COMPLETED"})
    assert resp.status_code == 200, resp.text
