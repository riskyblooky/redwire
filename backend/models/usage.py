"""Anonymous feature-usage counts (Admin → Usage).

One row per UTC day, feature key and kind. The browser reports page views
and tagged clicks by fixed feature name (see utils/usage_analytics.py);
nothing here records who did anything. ``users_*`` are how many different
people used the feature, counted in Redis HyperLogLogs over anonymised
hashes and copied here as plain numbers; NULL means unknown (Redis was
down).

No AuditMixin and no created_by on purpose: a per-row author would undo
the anonymity.
"""
import uuid

from sqlalchemy import BigInteger, Column, Date, Index, Integer, String, UniqueConstraint

from database import Base


class UsageDaily(Base):
    __tablename__ = "usage_daily"
    __table_args__ = (
        UniqueConstraint("day", "feature_key", "kind", name="uq_usage_daily_day_key_kind"),
        Index("ix_usage_daily_key_day", "feature_key", "day"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    day = Column(Date, nullable=False, index=True)
    feature_key = Column(String(64), nullable=False)
    kind = Column(String(8), nullable=False)  # VIEW | CLICK | ACTIVE (the "anyone active" baseline)
    events = Column(BigInteger, nullable=False, default=0, server_default="0")
    users_1d = Column(Integer, nullable=True)
    users_7d = Column(Integer, nullable=True)   # distinct people in the 7 days ending on `day`
    users_30d = Column(Integer, nullable=True)  # ... and in the 30 days ending on `day`
