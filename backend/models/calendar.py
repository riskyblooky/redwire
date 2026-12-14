from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Boolean, text
from sqlalchemy.orm import relationship
from database import Base, AuditMixin
from datetime import datetime
import uuid

class CalendarEvent(Base, AuditMixin):
    __tablename__ = "calendar_events"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(255), nullable=False)
    description = Column(Text)
    start_time = Column(DateTime, nullable=False, index=True)
    end_time = Column(DateTime, nullable=False)
    location = Column(String(255))
    is_all_day = Column(Boolean, default=False)
    event_type = Column(String(20), default="EVENT", nullable=False)  # EVENT or OOO

    # Relationships
    created_by_user = relationship("User", back_populates="calendar_events", foreign_keys="[CalendarEvent.created_by]")
    updated_by_user = relationship("User", foreign_keys="[CalendarEvent.updated_by]")


class CalendarFeedToken(Base, AuditMixin):
    """A user's secret iCal subscribe-feed token (GET /calendar/feed/{token}.ics).

    One per user. Only the SHA-256 of the token is stored, as for API
    tokens: the raw value is shown once, at create/regenerate, and can't be
    read back. Regenerating replaces the hash in place (the old URL stops
    working at once); revoking deletes the row. The feed re-checks the
    owner on every fetch (active, still holds calendar_view), so disabling
    the account turns the feed off without touching this row.
    """
    __tablename__ = "calendar_feed_tokens"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    # Engagement titles in the feed say "Name" instead of "Name (Client)".
    hide_client_names = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    issued_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)
