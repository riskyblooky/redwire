"""Cross-engagement remediation (the Remediation page before an engagement
is picked). The per-engagement view is GET /findings/remediation-summary."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from database import get_db
from models.permission import Permission
from models.user import User
from schemas.work_queue import RemediationQueue
from utils.work_queue import remediation_queue

router = APIRouter(prefix="/remediation", tags=["remediation"])


@router.get("/queue", response_model=RemediationQueue)
async def get_remediation_queue(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remediation progress of every engagement the caller can view that has
    findings: remediation % (fixed ÷ non-excluded, as the client analytics
    count it), open criticals / highs, outstanding cleanup artifacts and the
    age of the oldest open finding.

    Needs remediation_view (the page's permission). Rows are limited to
    engagements where the caller holds engagement_view and finding_view;
    the cleanup count is null where they lack cleanup_view."""
    await require_global_permission(Permission.REMEDIATION_VIEW, current_user, db, action="view remediation")
    return {"items": await remediation_queue(db, current_user)}
