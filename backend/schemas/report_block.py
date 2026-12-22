"""Response schema for the report block registry (GET /report-blocks)."""
from typing import Any, Dict, List

from pydantic import BaseModel


class ReportBlockKindResponse(BaseModel):
    kind: str
    label: str
    description: str
    # Records the block uses: findings, testcases, cleanup, chain, assets, team, reports.
    needs: List[str]
    # Formats that print it: pdf (the new engine), pdf_classic, docx, html, markdown.
    formats: List[str]
    options_schema: Dict[str, Any]
    default_options: Dict[str, Any]
