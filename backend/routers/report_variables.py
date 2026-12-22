"""``GET /report-variables``: the variables report text can use
(docs/report-engine-weasyprint.md 9.4), for the layout editor's Insert
variable menu: name, group, description and an example. Static: the same
for every user (no engagement data). Resolution happens when a report is
generated (``utils/reports/variables.py``)."""
from typing import List

from fastapi import APIRouter, Depends

from auth.dependencies import get_current_user
from models.user import User
from schemas.report_content import ReportVariableResponse
from utils.reports import variables

router = APIRouter(prefix="/report-variables", tags=["report-variables"])


@router.get("", response_model=List[ReportVariableResponse])
async def list_report_variables(current_user: User = Depends(get_current_user)):
    """The report variables, by group, each with a description and an example."""
    return variables.catalogue()
