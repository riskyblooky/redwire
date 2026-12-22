from sqlalchemy import JSON, Boolean, Column, String, Text, Integer, ForeignKey, Enum as SAEnum
from sqlalchemy.orm import relationship
from database import Base, AuditMixin
from models.report_layout import SectionType, default_block_type, default_section_type
import uuid


class ReportLayoutTemplate(Base, AuditMixin):
    __tablename__ = "report_layout_templates"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(500), nullable=False, index=True)
    description = Column(Text, nullable=True)
    # Layout-wide choices, carried to layouts made from the template.
    settings = Column(JSON, nullable=True)
    # Seeded starting layouts are found (and repaired) by slug; a system
    # template can't be deleted (routers/report_layout_templates.py).
    slug = Column(String(60), nullable=True, unique=True)
    is_system = Column(Boolean, nullable=False, default=False, server_default="false")
    # Engagement types this template is the starting layout for.
    engagement_types = Column(JSON, nullable=True)

    # Relationships
    sections = relationship(
        "ReportLayoutTemplateSection",
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="ReportLayoutTemplateSection.sort_order",
        lazy="raise",
    )
    created_by_user = relationship("User", foreign_keys="ReportLayoutTemplate.created_by")
    updated_by_user = relationship("User", foreign_keys="ReportLayoutTemplate.updated_by")


class ReportLayoutTemplateSection(Base):
    __tablename__ = "report_layout_template_sections"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    template_id = Column(String, ForeignKey("report_layout_templates.id", ondelete="CASCADE"), nullable=False, index=True)
    block_type = Column(String(40), nullable=False, server_default="text", default=default_block_type)
    options = Column(JSON, nullable=True)
    content_ref_id = Column(String, ForeignKey("report_content_items.id", ondelete="SET NULL"), nullable=True,
                            index=True)
    section_type = Column(SAEnum(SectionType, values_callable=lambda e: [x.value for x in e]), nullable=True,
                          default=default_section_type)
    title = Column(String(500), nullable=False)
    content = Column(Text, nullable=True, default="")
    sort_order = Column(Integer, default=0, nullable=False)
    # Marking and page break, as on a layout's sections (templates used to
    # drop them).
    classification_level = Column(String(20), nullable=True)
    classification_suffix = Column(String(120), nullable=True)
    page_break_before = Column(Boolean, nullable=True)

    # Relationships
    template = relationship("ReportLayoutTemplate", back_populates="sections")
