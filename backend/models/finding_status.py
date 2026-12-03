"""Admin-configurable finding statuses (docs/configurable-statuses.md).

A status has an immutable ``key`` (what findings, automation conditions,
widget configs and version history store) and an editable label, colour and
order. Behaviour binds to ``roles`` — never to a key — so renaming a status
changes nothing but its label, and moving e.g. the peer-review gate to another
status is a role change. utils/status_roles.py reads these rows and enforces
the invariants (exactly one initial status, security roles always bound, ...).
"""

import uuid

from sqlalchemy import JSON, Column, Integer, String

from database import AuditMixin, Base


class FindingStatusDef(Base, AuditMixin):
    __tablename__ = "finding_statuses"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    key = Column(String(50), nullable=False, unique=True)
    label = Column(String(100), nullable=False)
    color = Column(String(7), nullable=False, default="#64748b")
    sort_order = Column(Integer, nullable=False, default=0)
    # Role names from utils/status_roles.FINDING_ROLES.
    roles = Column(JSON, nullable=False, default=list)
    # The report's status group: open / progress / remediated / accepted.
    report_group = Column(String(20), nullable=False, default="open")
