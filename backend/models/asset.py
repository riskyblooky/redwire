from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Boolean, JSON, Index, text
from sqlalchemy.orm import relationship, backref
from database import Base, AuditMixin
from datetime import datetime
import uuid


class Asset(Base, AuditMixin):
    __tablename__ = "assets"
    # One row per host per engagement, whatever the case or surrounding
    # spaces (see utils/asset_identity.py).
    __table_args__ = (
        Index("uq_assets_engagement_identifier_ci", "engagement_id", text("lower(btrim(identifier))"), unique=True),
        # The same host across engagements (GET /assets/{id}/seen-before).
        Index("ix_assets_identifier_key", text("lower(btrim(identifier))")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False, index=True)
    asset_type = Column(String(100), nullable=False)

    identifier = Column(String(500), nullable=False)  # IP, domain, URL, etc.
    description = Column(Text)
    notes = Column(Text)
    is_pwned = Column(Boolean, default=False, nullable=False)
    is_scanned = Column(Boolean, default=False, nullable=False)
    in_scope = Column(Boolean, default=True, nullable=False)

    # Admin-defined custom field values, keyed by CustomFieldDefinition.field_key.
    custom_fields = Column(JSON, nullable=True, default=dict)

    # The scanner import that created this asset (null for hand-made assets,
    # assets from before provenance tracking, and after the import record is
    # deleted). Merges into an existing asset don't set it. See
    # utils/import_undo.py.
    import_id = Column(String, ForeignKey("scan_imports.id", ondelete="SET NULL", name="fk_assets_import_id"),
                       nullable=True, index=True)

    # Relationships
    engagement = relationship("Engagement", back_populates="assets")
    ports = relationship("AssetPort", back_populates="asset", cascade="all, delete-orphan", lazy="raise")
    created_by_user = relationship("User", foreign_keys="Asset.created_by")
    updated_by_user = relationship("User", foreign_keys="Asset.updated_by")
    # Explicit lazy=selectin for findings (Finding.assets back_populates="findings")
    # vault_items, testcases, cleanup_artifacts already provided by their model backrefs with lazy=selectin
    findings = relationship("Finding", secondary="finding_assets", back_populates="assets", lazy="raise")
