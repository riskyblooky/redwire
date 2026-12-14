"""Infrastructure lifecycle: domains, the servers they point at, and which
engagement used a server or domain when (Ghostwriter-style usage history).

Domains are global like infra items (``infra_*`` global permissions). An
assignment ties one server *or* one domain to an engagement for a date
range; the history is what answers "was this domain burned / used against
this client before?".
"""
import enum
import uuid

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, text,
)
from sqlalchemy.orm import relationship

from database import AuditMixin, Base
from models.infra_item import monthly_cost


class InfraDomainStatus(str, enum.Enum):
    AVAILABLE = "AVAILABLE"
    IN_USE = "IN_USE"
    BURNED = "BURNED"
    EXPIRED = "EXPIRED"
    RETIRED = "RETIRED"


class InfraDomainServer(Base):
    """Which servers (infra items) a domain points at."""
    __tablename__ = "infra_domain_servers"

    domain_id = Column(String, ForeignKey("infra_domains.id", ondelete="CASCADE"), primary_key=True)
    infra_item_id = Column(String, ForeignKey("infra_items.id", ondelete="CASCADE"), primary_key=True, index=True)


class InfraDomain(Base, AuditMixin):
    __tablename__ = "infra_domains"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # Lowercased, IDNA-encoded hostname (schemas.infra_domain normalizes it).
    name = Column(String(255), nullable=False, unique=True, index=True)
    registrar = Column(String(100), nullable=True)
    purchased_on = Column(Date, nullable=True)
    expires_on = Column(Date, nullable=True, index=True)
    auto_renew = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    status = Column(String(20), nullable=False, default=InfraDomainStatus.AVAILABLE.value,
                    server_default=InfraDomainStatus.AVAILABLE.value)
    burned_on = Column(Date, nullable=True)
    burned_reason = Column(Text, nullable=True)
    # Vendor categorisation notes, entered by hand (no lookups).
    categorisation = Column(Text, nullable=True)
    health_notes = Column(Text, nullable=True)
    dns_provider = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    last_dns_check_at = Column(DateTime, nullable=True)
    last_dns_check_result = Column(JSON, nullable=True)
    # The smallest expiry threshold (30 / 14 / 3 days, 0 = expired) already
    # notified, so the daily job never repeats one. Reset when expires_on changes.
    last_expiry_notice_days = Column(Integer, nullable=True)
    # Cost in the org currency, recurring per cost_period (models.infra_item.CostPeriod).
    cost_amount = Column(Numeric(12, 2), nullable=True)
    cost_period = Column(String(10), nullable=True)

    servers = relationship("InfraItem", secondary="infra_domain_servers", lazy="raise")

    @property
    def monthly_cost(self):
        return monthly_cost(self.cost_amount, self.cost_period)


class InfraAssignment(Base, AuditMixin):
    """One server or domain used by one engagement from started_on to
    ended_on (open-ended while ended_on is NULL)."""
    __tablename__ = "infra_assignments"
    __table_args__ = (
        CheckConstraint(
            "(infra_item_id IS NULL) <> (domain_id IS NULL)",
            name="ck_infra_assignments_one_target",
        ),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    infra_item_id = Column(String, ForeignKey("infra_items.id", ondelete="CASCADE"), nullable=True, index=True)
    domain_id = Column(String, ForeignKey("infra_domains.id", ondelete="CASCADE"), nullable=True, index=True)
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    # A configured infra type (canonical name) or free text.
    purpose = Column(String(20), nullable=True)
    started_on = Column(Date, nullable=False)
    ended_on = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
