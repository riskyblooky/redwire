"""Admin-configurable test case detection results (docs/configurable-statuses.md §3).

Whether the blue team caught a test, separate from whether the attack worked
(is_executed / is_successful). Same shape as finding statuses: an immutable
``key`` (what test cases store) plus an editable label, colour and order.
What a result *means* for stats is its ``outcome``: detected, partial, missed
or not_assessed. NOT_ASSESSED is the column's database default and can't be
deleted.
"""

import uuid

from sqlalchemy import Column, Integer, String

from database import AuditMixin, Base


class DetectionResultDef(Base, AuditMixin):
    __tablename__ = "detection_results"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    key = Column(String(50), nullable=False, unique=True)
    label = Column(String(100), nullable=False)
    color = Column(String(7), nullable=False, default="#64748b")
    sort_order = Column(Integer, nullable=False, default=0)
    outcome = Column(String(20), nullable=False, default="not_assessed")
