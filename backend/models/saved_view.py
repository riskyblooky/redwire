"""Saved view: a named filter set for one of the global record lists
(findings, test cases, assets, engagements), personal to its owner.

The view stores the list's URL query string as the list page writes it
(``severity=CRITICAL&client_id=...``), so opening a view is navigating to
``/<list>?<query>``; the page's own URL parsing validates it, and a value
that no longer resolves (a deleted tag) is dropped there.
"""

import uuid

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, UniqueConstraint, text

from database import AuditMixin, Base

# The lists a view can belong to (the URL path of each list page).
SAVED_VIEW_RESOURCES = ("findings", "testcases", "assets", "engagements")

SAVED_VIEW_NAME_MAX = 100
SAVED_VIEW_QUERY_MAX = 2000


class SavedView(Base, AuditMixin):
    __tablename__ = "saved_views"
    __table_args__ = (
        UniqueConstraint("user_id", "resource", "name", name="uq_saved_views_user_resource_name"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    resource = Column(String(20), nullable=False)
    name = Column(String(SAVED_VIEW_NAME_MAX), nullable=False)
    query = Column(String(SAVED_VIEW_QUERY_MAX), nullable=False, default="", server_default="")
    pinned = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    sort_order = Column(Integer, nullable=False, default=0, server_default=text("0"))
