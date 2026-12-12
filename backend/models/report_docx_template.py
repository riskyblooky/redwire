import uuid

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import relationship

from database import AuditMixin, Base


class ReportDocxTemplate(Base, AuditMixin):
    """A customer Word (.docx) report template rendered with docxtpl / Jinja.

    A global library: any engagement can use any template. ``client_id``
    links a template to a client, so generating for that client's
    engagements lists it first. The file lives in the object store under
    ``storage_key``; ``validation_error`` holds the last sample render's
    problem (a warning — templates that don't parse are never stored).
    """
    __tablename__ = "report_docx_templates"
    __table_args__ = (
        # At most one global default.
        Index("uq_report_docx_templates_default", "is_default", unique=True,
              postgresql_where=text("is_default")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    client_id = Column(String, ForeignKey("clients.id", ondelete="SET NULL"), nullable=True, index=True)

    storage_key = Column(String(512), nullable=False)
    original_filename = Column(String(255), nullable=False)
    file_size = Column(BigInteger, nullable=False)
    sha256 = Column(String(64), nullable=False)

    is_default = Column(Boolean, nullable=False, default=False, server_default="false")
    last_validated_at = Column(DateTime, nullable=True)
    validation_error = Column(Text, nullable=True)

    client = relationship("Client", lazy="raise")
