"""Draft with AI summarises an engagement's findings as the report does:
findings in an 'excluded' status (Withdrawn) are left out (relapse review D13)."""

from __future__ import annotations

from models.finding import FindingStatus
from tests.factories import _make_engagement, _make_finding


async def test_findings_summary_leaves_out_withdrawn(db_session):
    from utils.ai_draft import DraftContext, _findings_summary
    eng = await _make_engagement(db_session)
    await _make_finding(db_session, eng, title="Kept finding")
    await _make_finding(db_session, eng, title="Withdrawn finding", status=FindingStatus.WITHDRAWN)
    ctx = DraftContext(resource_type="engagement", field="executive_summary", field_label="Executive summary")
    await _findings_summary(ctx, eng.id, db_session)
    text = "\n".join(p.body for p in ctx.parts)
    assert "Total: 1" in text
    assert "Kept finding" in text and "Withdrawn finding" not in text and "WITHDRAWN" not in text
