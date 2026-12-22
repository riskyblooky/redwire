"""The reusable report content library (docs/report-engine-weasyprint.md 9.5).

Text maintained once (methodology, disclaimers, severity definitions, the
legal paragraph) that text blocks link to (``report_sections.content_ref_id``,
``ON DELETE SET NULL``): a linked block prints the item's current text at
generation. API: ``routers/report_content.py`` (read: any user; write:
``manage_report_layout_templates``). Deleting an item first copies its text
into every block that links it (layouts and layout templates), so no layout
loses content. System items (``is_system``) are seeded by ``slug``
(``seed_defaults.py``): editable by managers, not deletable.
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
    # Seeded system items are found by slug (renaming one is fine); null for
    # the items users make. Not writable through the API.
    slug = Column(String(60), nullable=True, unique=True)
