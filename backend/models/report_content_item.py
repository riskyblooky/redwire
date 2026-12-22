"""The reusable report content library (docs/report-engine-weasyprint.md 9.5).

Text maintained once (methodology, disclaimers, severity definitions, the
legal paragraph) that text blocks link to (``report_sections.content_ref_id``,
``ON DELETE SET NULL``): a linked block prints the item's current text at
generation. The table and the render path exist from M7; the library's API
and page, the seeded system items and copy-on-delete are M8.
"""
import uuid

from sqlalchemy import JSON, Boolean, Column, String, Text

from database import AuditMixin, Base


class ReportContentItem(Base, AuditMixin):
    __tablename__ = "report_content_items"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    content = Column(Text, nullable=False, default="", server_default="")   # markdown
    tags = Column(JSON, nullable=True)
    is_system = Column(Boolean, nullable=False, default=False, server_default="false")
