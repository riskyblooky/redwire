"""Variables in finding / test case / runbook template text.

- ``GET /template-variables``: the variables a template can use (for the
  editors' Insert variable menu and the help).
- ``POST /engagements/{engagement_id}/template-variables/resolve``: fill
  them in for an engagement: the new finding / test case page calls it when
  a template is applied, and the template editors' preview. Runbook apply
  resolves server side with the same code (``utils/template_variables``).

Resolution is a whitelist token replace, never template evaluation; see
``utils/template_variables.py``.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm
from database import get_db
from models.asset import Asset
from models.engagement import Engagement
from models.permission import Permission
from models.user import User
from schemas._field_limits import DESCRIPTION, LONG_TEXT, TITLE
from schemas.template_variables import (
    TemplateVariableResponse,
    TemplateVariablesResolve,
    TemplateVariablesResolveResponse,
)
from utils import template_variables as tv

router = APIRouter(tags=["template-variables"])

_TEXT_FIELDS = ("title", "description", "impact", "mitigations", "fix_verification", "references", "steps",
                "expected_result")
# What the resolved text may grow to: the finding / test case create limits,
# so escaping never pushes a field past what the create accepts.
_MAX_LENS = {k: LONG_TEXT for k in _TEXT_FIELDS} | {"title": TITLE, "references": DESCRIPTION}


@router.get("/template-variables", response_model=list[TemplateVariableResponse])
async def list_template_variables(current_user: User = Depends(get_current_user)):
    """Every variable template text can use, with a description and example."""
    return tv.catalogue()


@router.post("/engagements/{engagement_id}/template-variables/resolve",
             response_model=TemplateVariablesResolveResponse)
async def resolve_template_variables(
    engagement_id: str,
    body: TemplateVariablesResolve,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fill the variables in the given template text with this engagement's
    values. Needs engagement_view there; ``asset_ids`` must be assets of this
    engagement and need asset_view. Unknown ``{{ … }}`` and variables
    without a value are left as written and listed. Nothing is saved."""
    if await db.get(Engagement, engagement_id) is None:
        raise HTTPException(status_code=404, detail="Engagement not found")
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db,
                                  action="use this engagement's values")
    asset_ids = list(dict.fromkeys(body.asset_ids))
    if asset_ids:
        await require_engagement_perm(current_user, engagement_id, Permission.ASSET_VIEW, db,
                                      action="use this engagement's assets")
        found = set((await db.execute(
            select(Asset.id).where(Asset.id.in_(asset_ids), Asset.engagement_id == engagement_id)
        )).scalars().all())
        if found != set(asset_ids):
            raise HTTPException(status_code=404, detail="Asset not found in this engagement")

    values = await tv.build_values(db, current_user, engagement_id, asset_ids=asset_ids)
    sent = {k: getattr(body, k) for k in _TEXT_FIELDS if k in body.model_fields_set}
    fields, unknown, unavailable = tv.resolve_fields(sent, values, max_lens=_MAX_LENS)
    return {"fields": fields, "unknown": unknown, "unavailable": unavailable}
