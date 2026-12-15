from typing import Optional

from schemas.base import ResponseModel

from models.template_status import TemplateStatus


class CoverageTemplateRef(ResponseModel):
    id: str
    title: str
    category: Optional[str] = None
    status: TemplateStatus


class TechniqueTemplates(ResponseModel):
    testcase_templates: list[CoverageTemplateRef] = []
    finding_templates: list[CoverageTemplateRef] = []


class TemplateAttackCoverage(ResponseModel):
    """ATT&CK techniques the template library covers, from the templates the
    caller can see. Techniques absent from ``techniques`` have no template."""
    techniques: dict[str, TechniqueTemplates]
    testcase_templates_total: int
    testcase_templates_mapped: int
    finding_templates_total: int
    finding_templates_mapped: int
