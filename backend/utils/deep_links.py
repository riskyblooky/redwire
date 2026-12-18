"""One place that turns a record into the frontend URL that opens it.

Notifications (comments, automation rules) and global search link here;
detail pages exist for findings, test cases, assets and evidence (under its
engagement), and the rest open their engagement tab (``noteId`` selects the
note there). Mirrored by the frontend's
``lib/resource-link.ts``; keep the two in step."""

from __future__ import annotations

from typing import Optional


def resource_link(resource_type: Optional[str], resource_id: Optional[str],
                  engagement_id: Optional[str]) -> Optional[str]:
    """The URL for this record, else its engagement's overview, else None."""
    rt = (resource_type or "").lower()
    rid, eid = resource_id, engagement_id
    if rid:
        if rt in ("finding", "testcase", "asset"):
            return f"/{rt}s/{rid}" + (f"?engagementId={eid}" if eid else "")
        if rt == "engagement":
            return f"/engagements/{rid}"
    if eid:
        if rt == "note":
            return f"/engagements/{eid}?tab=notes" + (f"&noteId={rid}" if rid else "")
        if rt in ("vault_item", "vault"):  # "vault": pre-rename rows (see models.discussion.LEGACY_RESOURCE_TYPES)
            return f"/engagements/{eid}?tab=vault"
        if rt in ("cleanup", "cleanup_artifact"):
            return f"/engagements/{eid}?tab=cleanup"
        if rt == "evidence":  # its detail page when the item is known
            return f"/engagements/{eid}/evidence/{rid}" if rid else f"/engagements/{eid}?tab=evidence"
        if rt in ("report_layout", "engagement_report"):
            return f"/engagements/{eid}?tab=reporting"
        if rt == "report_section":
            return f"/engagements/{eid}?tab=reporting" + (f"&sectionId={rid}" if rid else "")
        return f"/engagements/{eid}?tab=overview"
    return None
