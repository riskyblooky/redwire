from sqlalchemy import JSON, Column, String, Text, Integer, Boolean, ForeignKey, Enum as SAEnum, Index, text
from sqlalchemy.orm import relationship
from database import Base, AuditMixin
import uuid
import enum


class SectionType(str, enum.Enum):
    """The four section kinds before blocks. Still written for the blocks
    that are one of them (``utils/reports/blocks/legacy.SECTION_TYPE_OF``)
    until the Classic PDF engine is deleted; null for every other block."""
    TEXT = "text"
    FINDINGS = "findings"
    TESTCASES = "testcases"
    CLEANUP_ARTIFACTS = "cleanup_artifacts"


# section_type → the block a row written without block_type becomes (a
# findings row is one block; layouts written through the API or migrated get
# a findings_summary + finding_details pair, see blocks/legacy.py).
_DEFAULT_BLOCK = {"text": "text", "findings": "finding_details", "testcases": "test_cases",
                  "cleanup_artifacts": "cleanup"}


def default_block_type(context) -> str:
    """Column default for ``block_type`` on rows created without one (code
    and tests that still build sections by section_type)."""
    st = context.get_current_parameters().get("section_type")
    return _DEFAULT_BLOCK.get(str(getattr(st, "value", st) or "text"), "text")


_SECTION_TYPE_OF = {"text": "text", "findings_summary": "findings", "finding_details": "findings",
                    "test_cases": "testcases", "cleanup": "cleanup_artifacts"}


def default_section_type(context):
    """Column default for ``section_type``: the old kind of the row's block
    (None for kinds that are not one)."""
    bt = context.get_current_parameters().get("block_type")
    st = _SECTION_TYPE_OF.get(str(bt or "text"))
    return SectionType(st) if st else None


class ReportLayout(Base, AuditMixin):
    __tablename__ = "report_layouts"
    # One default layout per engagement.
    __table_args__ = (Index("uq_report_layouts_one_default", "engagement_id", unique=True,
                            postgresql_where=text("is_default")),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(500), nullable=False, index=True)
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    is_default = Column(Boolean, default=False, nullable=False)
    # Layout-wide choices (schemas.report_layout.LayoutSettings): kind
    # (report / letter), number_headings, default_theme_id.
    settings = Column(JSON, nullable=True)

    # Relationships
    sections = relationship(
        "ReportSection",
        back_populates="report_layout",
        cascade="all, delete-orphan",
        order_by="ReportSection.sort_order",
        lazy="raise",
    )
    engagement = relationship("Engagement")
    created_by_user = relationship("User", foreign_keys="ReportLayout.created_by")
    updated_by_user = relationship("User", foreign_keys="ReportLayout.updated_by")


class ReportSection(Base):
    __tablename__ = "report_sections"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    report_layout_id = Column(String, ForeignKey("report_layouts.id", ondelete="CASCADE"), nullable=False, index=True)
    # A block (docs/report-engine-weasyprint.md 9.1): a kind from the registry
    # (utils/reports/blocks; a string, so a new kind needs no ALTER TYPE) and
    # its options (validated by the kind's model on write).
    block_type = Column(String(40), nullable=False, server_default="text", default=default_block_type)
    options = Column(JSON, nullable=True)
    # A text block linked to the content library prints the item's text.
    content_ref_id = Column(String, ForeignKey("report_content_items.id", ondelete="SET NULL"), nullable=True,
                            index=True)
    section_type = Column(SAEnum(SectionType, values_callable=lambda e: [x.value for x in e]), nullable=True,
                          default=default_section_type)
    title = Column(String(500), nullable=False)
    content = Column(Text, nullable=True, default="")
    sort_order = Column(Integer, default=0, nullable=False)

    # Portion marking — null level means inherit the report/engagement default.
    classification_level = Column(String(20), nullable=True)
    classification_suffix = Column(String(120), nullable=True)

    # Layout: force a page break before this section when rendering.
    page_break_before = Column(Boolean, nullable=True)

    # Relationships
    report_layout = relationship("ReportLayout", back_populates="sections")
