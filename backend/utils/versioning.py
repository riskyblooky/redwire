"""Versioning utilities for snapshotting entity state on updates."""
import logging
from datetime import datetime
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# GHSA-7x2f-ff7r-h388 #12 (CWE-362): retry cap on the read-MAX +
# insert path. The composite unique index on VersionHistory
# (entity_type, entity_id, version) — restored by the 199be698dd4a
# Alembic revision — will reject an INSERT that collides with a
# concurrent writer that beat us to version N+1. On collision we
# re-read MAX and try again; five attempts is well past any
# realistic concurrent-write burst (auto-save + explicit save on
# the same finding would produce at most two contenders).
_VERSION_INSERT_MAX_RETRIES = 5

# Fields tracked per entity type
FINDING_VERSIONED_FIELDS = [
    "title", "category", "description", "severity", "status",
    "cvss_score", "cvss_vector", "impact", "technical_details",
    "steps_to_reproduce", "mitigations", "fix_verification", "references",
    # The calculator state behind cvss_score / cvss_vector — versioned with
    # them so a restore can't leave the inputs disagreeing with the score.
    "score_model", "score_inputs",
]

TESTCASE_VERSIONED_FIELDS = [
    "title", "category", "description", "steps", "expected_result",
    "actual_result", "is_executed", "is_successful", "detection_result", "notes",
]

NOTE_VERSIONED_FIELDS = ["title", "content"]

ASSET_VERSIONED_FIELDS = [
    "name", "asset_type", "identifier", "description", "notes", "is_pwned", "in_scope",
]

_VERSIONED_FIELDS_BY_TYPE = {
    "finding": FINDING_VERSIONED_FIELDS,
    "testcase": TESTCASE_VERSIONED_FIELDS,
    "note": NOTE_VERSIONED_FIELDS,
    "asset": ASSET_VERSIONED_FIELDS,
}


def _snapshot_entity(entity, fields: list[str]) -> dict:
    """Build a JSON-serialisable dict of the entity's current field values."""
    snap = {}
    for f in fields:
        val = getattr(entity, f, None)
        # Enums → their string value
        if hasattr(val, "value"):
            val = val.value
        snap[f] = val
    return snap


def _detect_changed_fields(snapshot: dict, update_data: dict) -> list[str]:
    """Return list of field names whose value will change."""
    changed = []
    for field, new_val in update_data.items():
        if field not in snapshot:
            continue
        old_val = snapshot[field]
        # Normalise enum values for comparison
        if hasattr(new_val, "value"):
            new_val = new_val.value
        if old_val != new_val:
            changed.append(field)
    return changed


async def create_version_snapshot(
    db: AsyncSession,
    entity,
    entity_type: str,
    update_data: dict,
    changed_by: str | None,
) -> None:
    """Snapshot current state of *entity* before an update is applied.

    Parameters
    ----------
    db : AsyncSession
    entity : Finding | TestCase  (the SQLAlchemy model instance)
    entity_type : "finding" | "testcase"
    update_data : dict of field→new_value that will be applied
    changed_by : user id
    """
    from models.version_history import VersionHistory

    fields = _VERSIONED_FIELDS_BY_TYPE.get(entity_type, TESTCASE_VERSIONED_FIELDS)

    snapshot = _snapshot_entity(entity, fields)
    changed = _detect_changed_fields(snapshot, update_data)

    if not changed:
        return  # nothing actually changed — skip

    # GHSA-7x2f-ff7r-h388 #12: retry-on-collision loop. Read MAX,
    # attempt INSERT; if the DB's unique constraint rejects, another
    # writer beat us to that slot — refresh MAX and try again. Uses
    # a nested SAVEPOINT (`db.begin_nested()`) so a rejected INSERT
    # only rolls back the version-history write, not the caller's
    # main entity update in the outer transaction.
    for attempt in range(_VERSION_INSERT_MAX_RETRIES):
        result = await db.execute(
            select(func.coalesce(func.max(VersionHistory.version), 0))
            .where(VersionHistory.entity_type == entity_type)
            .where(VersionHistory.entity_id == entity.id)
        )
        next_version = result.scalar() + 1
        version = VersionHistory(
            entity_type=entity_type,
            entity_id=entity.id,
            version=next_version,
            snapshot=snapshot,
            changed_fields=changed,
            changed_by=changed_by,
            created_at=datetime.utcnow(),
        )
        try:
            async with db.begin_nested():
                db.add(version)
            # Nested commit worked — the row is in and the unique
            # constraint accepted it. Done.
            logger.info(
                "Created %s version %d for %s (attempt %d)",
                entity_type, next_version, entity.id, attempt + 1,
            )
            return
        except IntegrityError:
            # Another writer got there first. `begin_nested()` already
            # rolled back the SAVEPOINT so the outer transaction is
            # unaffected — just loop and re-read MAX.
            logger.info(
                "Version-history collision for %s %s at version %d; retrying "
                "(attempt %d of %d)",
                entity_type, entity.id, next_version,
                attempt + 1, _VERSION_INSERT_MAX_RETRIES,
            )

    # If we exhausted the retry budget, something unusual is going
    # on (write storm on a single entity). Log and give up on the
    # version snapshot rather than fail the caller's main update —
    # the audit trail loses one entry, the operator keeps their
    # update.
    logger.warning(
        "Version-history INSERT for %s %s failed after %d retries; "
        "dropping the snapshot but continuing the update.",
        entity_type, entity.id, _VERSION_INSERT_MAX_RETRIES,
    )


# version_history is polymorphic (no FK to the entity), so deleting an
# entity leaves its versions behind unless they're swept with it — as
# sweep_threads does for discussions. Neither helper commits; the caller's
# delete/commit covers it.

async def sweep_versions(db: AsyncSession, entity_type: str, entity_ids) -> None:
    """Delete the version history of ``entity_ids`` (one id or a list)."""
    from sqlalchemy import delete as sa_delete
    from models.version_history import VersionHistory
    if isinstance(entity_ids, str):
        entity_ids = [entity_ids]
    ids = [i for i in entity_ids if i]
    if not ids:
        return
    await db.execute(sa_delete(VersionHistory).where(
        VersionHistory.entity_type == entity_type, VersionHistory.entity_id.in_(ids),
    ))


async def sweep_engagement_versions(db: AsyncSession, engagement_id: str) -> None:
    """Delete the version history of every versioned entity in an
    engagement, ahead of deleting the engagement (its findings, test
    cases, assets and notes go with it; their versions wouldn't)."""
    from sqlalchemy import delete as sa_delete
    from models.asset import Asset
    from models.version_history import VersionHistory
    from models.finding import Finding
    from models.note import Note
    from models.testcase import TestCase
    for entity_type, model in (("finding", Finding), ("testcase", TestCase), ("asset", Asset), ("note", Note)):
        await db.execute(sa_delete(VersionHistory).where(
            VersionHistory.entity_type == entity_type,
            VersionHistory.entity_id.in_(select(model.id).where(model.engagement_id == engagement_id)),
        ))


# ── reading history (one implementation for every versioned entity) ─────

async def load_version(db: AsyncSession, entity_type: str, entity_id: str, version_id: str):
    """The VersionHistory row, or a 404 (also when it belongs to another record)."""
    from fastapi import HTTPException
    from models.version_history import VersionHistory
    v = (await db.execute(select(VersionHistory).where(
        VersionHistory.id == version_id,
        VersionHistory.entity_type == entity_type,
        VersionHistory.entity_id == entity_id,
    ))).scalar_one_or_none()
    if v is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return v


def _version_dict(v, user, snapshot: bool) -> dict:
    from schemas.user_ref import user_ref
    out = {
        "id": v.id,
        "version": v.version,
        "changed_fields": v.changed_fields or [],
        **user_ref("changed_by", user, v.changed_by),
        "created_at": v.created_at,
    }
    if snapshot:
        out["snapshot"] = v.snapshot or {}
    return out


async def list_versions(db: AsyncSession, entity_type: str, entity_id: str) -> list[dict]:
    """Every version of a record, newest first (``schemas.version.VersionSummary``).
    The caller has already checked the record's view permission."""
    from models.user import User
    from models.version_history import VersionHistory
    rows = (await db.execute(
        select(VersionHistory, User)
        .outerjoin(User, VersionHistory.changed_by == User.id)
        .where(VersionHistory.entity_type == entity_type, VersionHistory.entity_id == entity_id)
        .order_by(VersionHistory.version.desc())
    )).all()
    return [_version_dict(v, u, snapshot=False) for v, u in rows]


async def get_version(db: AsyncSession, entity_type: str, entity_id: str, version_id: str) -> dict:
    """One version with its snapshot (``schemas.version.VersionDetail``), or a 404."""
    from models.user import User
    v = await load_version(db, entity_type, entity_id, version_id)
    user = await db.get(User, v.changed_by) if v.changed_by else None
    return _version_dict(v, user, snapshot=True)
