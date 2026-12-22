"""The report block registry (docs/report-engine-weasyprint.md 9.2, 9.6).

``GET /report-blocks`` lists every block kind a layout section can be: its
label and description, the records it uses, the formats that print it, and
the JSON Schema of its options with their defaults, so the layout editor can
build each block's form from the schema rather than hard-coding it.
"""
from typing import List

from fastapi import APIRouter, Depends

from auth.dependencies import get_current_user
from models.user import User
from schemas.report_block import ReportBlockKindResponse
from utils.reports import blocks

router = APIRouter(prefix="/report-blocks", tags=["report-blocks"])


@router.get("", response_model=List[ReportBlockKindResponse])
async def list_report_blocks(current_user: User = Depends(get_current_user)):
    """Every block kind, in the order the editor offers them. Static: the
    same for every user (no engagement data)."""
    return blocks.catalogue()
