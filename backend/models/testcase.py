from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Boolean, JSON
from sqlalchemy.orm import relationship, backref
from database import Base, AuditMixin
from datetime import datetime
import uuid


class TestCase(Base, AuditMixin):
    __tablename__ = "testcases"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), index=True)
    parent_id = Column(String, ForeignKey("testcases.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(500), nullable=False, index=True)
    category = Column(String(100), nullable=False)
    description = Column(Text, nullable=False)
    steps = Column(Text)  # Step-by-step instructions
    expected_result = Column(Text)
    actual_result = Column(Text)
    is_executed = Column(Boolean, default=False)
    is_successful = Column(Boolean)
    # Whether the blue team caught it (a detection_results key). The server
    # default means every create path starts "not assessed" without knowing.
    detection_result = Column(String(50), ForeignKey("detection_results.key", ondelete="RESTRICT",
                                                     name="fk_testcases_detection_result"),
                              nullable=False, server_default="NOT_ASSESSED", index=True)
    notes = Column(Text)
    # When a result was first recorded (executed, or a detection verdict
    # given); stamped by utils.record_lifecycle, cleared only if the test
    # case goes back to having no result at all.
    executed_at = Column(DateTime, nullable=True)

    # Portion marking — null level means inherit (report/engagement default).
    classification_level = Column(String(20), nullable=True)
    classification_suffix = Column(String(120), nullable=True)

    # Admin-defined custom field values, keyed by CustomFieldDefinition.field_key.
    custom_fields = Column(JSON, nullable=True, default=dict)

    # Relationships
    engagement = relationship("Engagement", back_populates="testcases")
    parent = relationship("TestCase", remote_side=[id], backref=backref("children", lazy="raise"))
    assets = relationship("Asset", secondary="testcase_assets", backref=backref("testcases", lazy="raise"), lazy="raise")
    tags = relationship("Tag", secondary="testcase_tags", backref=backref("testcases", lazy="raise"), lazy="raise")
    evidence = relationship("Evidence", back_populates="testcase", lazy="raise")
    attack_techniques = relationship("TestCaseAttackTechnique", cascade="all, delete-orphan", lazy="raise")
    created_by_user = relationship("User", foreign_keys="TestCase.created_by")
    updated_by_user = relationship("User", foreign_keys="TestCase.updated_by")
