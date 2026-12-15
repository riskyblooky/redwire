"""Template library ATT&CK coverage: which techniques the test case and
finding template libraries cover, and with which templates.

Counts only the templates the caller can list (the same visibility as each
library's list: published to everyone, drafts to their author, submissions
to the author and that library's reviewers; archived templates are retired
and left out).
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.permissions import has_global_permission_or_auditor
from database import get_db
from models.finding_template import FindingTemplate
from models.permission import Permission
from models.testcase_template import TestCaseTemplate
from models.user import User
from schemas.template_coverage import TemplateAttackCoverage
from utils.template_workflow import visible_statuses_clause

router = APIRouter(prefix="/template-library", tags=["template-library"])


@router.get("/attack-coverage", response_model=TemplateAttackCoverage)
async def get_template_attack_coverage(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """ATT&CK techniques with at least one test case or finding template,
    each with the templates covering it, plus per-library totals."""
    techniques: dict[str, dict[str, list]] = {}
    totals: dict[str, tuple[int, int]] = {}
    for model, perm, key in (
        (TestCaseTemplate, Permission.MANAGE_TESTCASE_TEMPLATES, "testcase_templates"),
        (FindingTemplate, Permission.MANAGE_FINDING_TEMPLATES, "finding_templates"),
    ):
        can_review = await has_global_permission_or_auditor(current_user, perm, db)
        rows = (await db.execute(
            select(model.id, model.title, model.category, model.status, model.attack_technique_ids)
            .where(visible_statuses_clause(model, current_user.id, can_review, None))
            .order_by(model.title, model.id)
        )).all()
        mapped = 0
        for tid, title, category, status, technique_ids in rows:
            ids = [t for t in dict.fromkeys(technique_ids or []) if isinstance(t, str) and t]
            if ids:
                mapped += 1
            for technique in ids:
                entry = techniques.setdefault(technique, {"testcase_templates": [], "finding_templates": []})
                entry[key].append({"id": tid, "title": title, "category": category, "status": status})
        totals[key] = (len(rows), mapped)
    return {
        "techniques": techniques,
        "testcase_templates_total": totals["testcase_templates"][0],
        "testcase_templates_mapped": totals["testcase_templates"][1],
        "finding_templates_total": totals["finding_templates"][0],
        "finding_templates_mapped": totals["finding_templates"][1],
    }
