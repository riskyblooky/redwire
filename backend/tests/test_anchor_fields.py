"""Every collaborative (live-edited) text field can carry an anchored
comment: test case actual_result could be edited together but not
highlighted for review."""

from __future__ import annotations


def test_collab_fields_are_anchorable():
    from routers.discussions import _ANCHOR_FIELDS, _validate_anchor_field
    from schemas.discussion import ThreadAnchor
    from utils.collab_fields import COLLAB_FIELDS
    for rt, anchorable in _ANCHOR_FIELDS.items():
        assert COLLAB_FIELDS.get(rt, set()) <= anchorable, rt
    _validate_anchor_field("testcase", ThreadAnchor(field="actual_result", quote="q"))
