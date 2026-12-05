"""Finding peer review: author edits, self-attestation, withdrawn approvals."""

from __future__ import annotations
import uuid
from models.finding import FindingStatus
from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding


async def _author_with_edit(db_session, make_user, eng):
    author = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [
        Permission.ENGAGEMENT_VIEW.value, Permission.FINDING_VIEW.value, Permission.FINDING_EDIT.value,
    ])
    await _assign(db_session, author, eng, role)
    return author


async def test_author_can_edit_own_verified_finding_but_not_self_attest(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    author = await _author_with_edit(db_session, make_user, eng)
    verified = await _make_finding(db_session, eng, created_by=author.id, status=FindingStatus.VERIFIED)
    open_one = await _make_finding(db_session, eng, created_by=author.id, status=FindingStatus.OPEN)
    ids = (verified.id, open_one.id)
    db_session.expunge_all()  # the router must load them itself (seeded objects lack eager loads)
    authenticate_as(author)

    # The edit form resends the unchanged status: not a self-attestation.
    r = await client.put(f"/findings/{ids[0]}", json={"title": "Typo fixed", "status": "VERIFIED"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Typo fixed"

    r = await client.put(f"/findings/{ids[1]}", json={"status": "VERIFIED"})
    assert r.status_code == 403, r.text


async def test_content_edit_withdraws_peer_approvals(client, db_session, make_user, authenticate_as):
    from sqlalchemy import select
    from models.finding_review import FindingReview
    eng = await _make_engagement(db_session)
    author = await _author_with_edit(db_session, make_user, eng)
    finding = await _make_finding(db_session, eng, created_by=author.id)
    approver, critic = await make_user(), await make_user()
    db_session.add_all([
        FindingReview(id=str(uuid.uuid4()), finding_id=finding.id, reviewer_id=approver.id, status="APPROVED"),
        FindingReview(id=str(uuid.uuid4()), finding_id=finding.id, reviewer_id=critic.id, status="CHANGES_REQUESTED"),
    ])
    await db_session.flush()
    fid = finding.id
    db_session.expunge_all()
    authenticate_as(author)

    async def verdicts():
        rows = (await db_session.execute(
            select(FindingReview.status).where(FindingReview.finding_id == fid))).scalars().all()
        return sorted(rows)

    # A save that doesn't touch reviewed content keeps the approval.
    assert (await client.put(f"/findings/{fid}", json={"tag_ids": []})).status_code == 200
    assert await verdicts() == ["APPROVED", "CHANGES_REQUESTED"]

    r = await client.put(f"/findings/{fid}", json={"description": "Rewritten after review."})
    assert r.status_code == 200, r.text
    assert await verdicts() == ["CHANGES_REQUESTED"]
