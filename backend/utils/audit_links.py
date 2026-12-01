"""Activity-log entries for links between engagement records.

A link (finding <-> vault item, note <-> asset, ...) can be made from either
record's page; each side's route logs through here, so the audit trail is the
same whichever side it came from."""

from __future__ import annotations

from utils.collaboration import create_activity_log

_OTHER_LABEL = {
    "finding": "finding", "asset": "asset", "testcase": "test case",
    "vault_item": "vault item", "cleanup_artifact": "cleanup artifact", "note": "note",
}


async def log_link_change(db, user, subject, subject_type: str, *, linked: bool,
                          other_type: str, other_id: str) -> None:
    """Log ``linked_<other>`` / ``unlinked_<other>`` on ``subject`` (after the commit)."""
    verb = "linked" if linked else "unlinked"
    name = getattr(subject, "title", None) or getattr(subject, "name", None)
    await create_activity_log(
        db, engagement_id=subject.engagement_id, user_id=user.id,
        action=f"{verb}_{other_type}", resource_type=subject_type,
        resource_id=subject.id, resource_name=name,
        details=f"{verb.capitalize()} {_OTHER_LABEL.get(other_type, other_type)} {other_id}",
    )
