from sqlalchemy import Column, String, DateTime, Boolean, ForeignKey, Text
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime
import uuid


class IntelFeed(Base):
    __tablename__ = "intel_feeds"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    url = Column(String(1000), nullable=False)
    feed_type = Column(String(20), default="RSS")  # RSS, ATOM, JSON
    enabled = Column(Boolean, default=True, nullable=False)
    # Per-feed TLS cert verification. Default on; an admin can turn it off for a
    # single internal / self-signed feed without weakening the rest (mirrors the
    # LDAP/SMTP tls_verify escape hatch). SSRF validation still runs regardless.
    verify_tls = Column(Boolean, default=True, nullable=False)
    # Health, written by utils.intel_refresh on every fetch attempt.
    # last_fetched_at is the last *successful* fetch (its meaning since the
    # start); last_error / last_error_at are the most recent failure and stay
    # after a later success, so the UI can say "failing" only while the error
    # is newer than the last success.
    last_fetched_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    last_error_at = Column(DateTime, nullable=True)
    created_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    author = relationship("User", foreign_keys=[created_by])
    items = relationship("IntelItem", back_populates="feed", cascade="all, delete-orphan", lazy="raise")
