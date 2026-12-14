from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, text,
)
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime
import uuid
import enum


class InfraType(str, enum.Enum):
    VPS = "VPS"
    C2 = "C2"
    REDIRECTOR = "REDIRECTOR"
    PROXY = "PROXY"
    PHISHING = "PHISHING"
    JUMPBOX = "JUMPBOX"
    OTHER = "OTHER"


class InfraStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    DECOMMISSIONED = "DECOMMISSIONED"
    STANDBY = "STANDBY"
    BURNED = "BURNED"
    EXPIRED = "EXPIRED"


class CostPeriod(str, enum.Enum):
    """How often a server's / domain's cost recurs (stored as these strings)."""
    MONTHLY = "MONTHLY"
    YEARLY = "YEARLY"
    ONE_TIME = "ONE_TIME"


def monthly_cost(amount, period) -> Optional[Decimal]:
    """The monthly equivalent of a cost: monthly as is, yearly / 12, a
    one-time cost (or none) adds nothing to the monthly run rate (None)."""
    if amount is None:
        return None
    amount = Decimal(amount)
    if period == CostPeriod.YEARLY.value:
        return (amount / 12).quantize(Decimal("0.01"))
    if period == CostPeriod.ONE_TIME.value:
        return None
    return amount  # MONTHLY, or a cost with no period recorded


class InfraItem(Base):
    __tablename__ = "infra_items"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False, index=True)
    infra_type = Column(String(20), default=InfraType.OTHER.value, nullable=False)
    status = Column(String(20), default=InfraStatus.ACTIVE.value, nullable=False)
    ip_address = Column(String(45), nullable=True)
    internal_ip = Column(String(45), nullable=True)
    hostname = Column(String(255), nullable=True)
    provider = Column(String(100), nullable=True)
    region = Column(String(100), nullable=True)
    os = Column(String(100), nullable=True)
    point_of_presence = Column(String(255), nullable=True)
    notes = Column(Text, nullable=True)
    # Lifecycle (as on infra_domains): renewal / expiry date, burned state and
    # the smallest expiry threshold already notified by the daily job.
    expires_on = Column(Date, nullable=True, index=True)
    auto_renew = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    burned_on = Column(Date, nullable=True)
    burned_reason = Column(Text, nullable=True)
    last_expiry_notice_days = Column(Integer, nullable=True)
    # Cost in the org currency (infra settings), recurring per cost_period.
    cost_amount = Column(Numeric(12, 2), nullable=True)
    cost_period = Column(String(10), nullable=True)
    # Real FK to users.id — was a bare string before (GHSA-jw3p follow-up).
    # SET NULL on user delete: the infra item survives the operator leaving,
    # attribution becomes anonymous — matches how wordlist_meta.uploaded_by
    # and every AuditMixin-based model handle the same shape.
    created_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships via association tables
    findings = relationship("Finding", secondary="infra_item_findings", lazy="raise")
    testcases = relationship("TestCase", secondary="infra_item_testcases", lazy="raise")
    notes_rel = relationship("Note", secondary="infra_item_notes", lazy="raise")

    @property
    def monthly_cost(self) -> Optional[Decimal]:
        return monthly_cost(self.cost_amount, self.cost_period)
