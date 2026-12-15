from sqlalchemy import Column, String, Integer, JSON, Index, UniqueConstraint
from database import Base, AuditMixin
import uuid


class TemplateRevision(Base, AuditMixin):
    """A published version of a template (finding template, test case
    template or runbook).

    A row is written when a template is published and when a published
    template's content is edited (utils/template_revisions.record_revision);
    an action that leaves the content as it was (re-publishing an unchanged
    template, archiving) writes none. ``snapshot`` holds the content fields
    the diff view compares; ``changed_fields`` lists the ones that differ
    from the previous revision. Revisions are append-only and kept for the
    template's lifetime (no cap); deleting the template deletes them.

    ``template_type`` is one of utils.template_workflow.LIBRARIES
    ("finding", "testcase", "runbook"); ``template_id`` is not a foreign
    key because it points into one of three tables.
    """
    __tablename__ = "template_revisions"
    __table_args__ = (
        UniqueConstraint("template_type", "template_id", "revision", name="uq_template_revisions_revision"),
        Index("ix_template_revisions_template", "template_type", "template_id"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    template_type = Column(String(20), nullable=False)
    template_id = Column(String, nullable=False)
    revision = Column(Integer, nullable=False)  # 1, 2, ... per template
    # "published" | "edited" | "baseline" (the migration's starting point).
    event = Column(String(20), nullable=False)
    snapshot = Column(JSON, nullable=False)
    changed_fields = Column(JSON, nullable=False, default=list, server_default='[]')
