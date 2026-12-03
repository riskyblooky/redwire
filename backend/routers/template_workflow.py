"""Template workflow settings (docs/configurable-statuses.md §4): what the
four template statuses are called and coloured, and whether each library
(finding templates, test case templates, runbooks) needs a reviewer.

Everyone signed in reads it (the template pages need the labels); writes
need manage_site_settings, like the peer-review policy, and are audit-logged.
"""

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user, require_global_perm
from database import get_db
from models.permission import Permission
from models.user import User
from schemas.template_workflow_settings import TemplateWorkflowResponse, TemplateWorkflowUpdate
from utils import template_workflow as W
from utils.collaboration import create_activity_log

router = APIRouter(prefix="/template-workflow", tags=["template-workflow"])


@router.get("", response_model=TemplateWorkflowResponse)
async def read_template_workflow(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Template status labels / colours and the per-library review policy."""
    return await W.template_workflow_settings(db)


@router.put("", response_model=TemplateWorkflowResponse,
            dependencies=[Depends(require_global_perm(Permission.MANAGE_SITE_SETTINGS))])
async def update_template_workflow(
    payload: TemplateWorkflowUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename / recolour template statuses and turn review on or off per
    library. Only the fields sent change; the workflow itself is fixed."""
    from models.auth_settings import set_auth_setting
    current = await W.template_workflow_settings(db)
    changes = []
    if payload.statuses:
        unknown = set(payload.statuses) - set(W.TEMPLATE_STATUS_DEFAULTS)
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown template status: {', '.join(sorted(unknown))}")
        statuses = current["statuses"]
        for key, d in payload.statuses.items():
            for field in ("label", "color"):
                v = getattr(d, field)
                if v is not None and v != statuses[key][field]:
                    changes.append(f"{key} {field} '{statuses[key][field]}' → '{v}'")
                    statuses[key][field] = v
        await set_auth_setting(db, W.DISPLAY_KEY, json.dumps(statuses), current_user.id)
    if payload.require_review:
        unknown = set(payload.require_review) - set(W.LIBRARIES)
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown library: {', '.join(sorted(unknown))}")
        for lib, on in payload.require_review.items():
            if on != current["require_review"][lib]:
                changes.append(f"{lib} review {'required' if on else 'not required'}")
            await set_auth_setting(db, W.REVIEW_KEY.format(lib.upper()), "true" if on else "false", current_user.id)
    await db.commit()
    if changes:
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_template_workflow",
            resource_type="template_workflow", resource_id="settings", resource_name="Template workflow",
            details="Template workflow: " + "; ".join(changes),
        )
    return await W.template_workflow_settings(db)
