"""Template revision history, "where used" and "changed since".

A *revision* is a published version of a finding template, test case
template or runbook (models.template_revision). ``record_revision`` is called
when a template is published and after a published template is edited; it
writes a row only when the content differs from the latest revision, so
re-publishing an unchanged template, archiving or unarchiving add nothing.
Revisions are kept for the template's lifetime (no cap: a snapshot is a few
KB of text and only published content is snapshotted) and deleted with it.

Records made from a template (Finding / TestCase ``source_template_id``)
remember the revision that was current then (``source_template_revision``);
``drift`` compares that with the template's latest revision.

Helpers here add / flush and leave the commit to the caller.
"""

from __future__ import annotations

import enum
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import Text, cast, delete, exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models.template_revision import TemplateRevision

#: The content fields a snapshot holds, per library, in display order.
SNAPSHOT_FIELDS: dict[str, tuple[str, ...]] = {
    "finding": ("title", "category", "description", "impact", "mitigations", "fix_verification", "references",
                "internal_notes",
                "attack_technique_ids", "default_severity", "default_cvss_score", "default_cvss_vector",
                "default_score_model", "default_score_inputs", "default_tags"),
    "testcase": ("title", "category", "description", "steps", "expected_result", "internal_notes",
                 "attack_technique_ids"),
    "runbook": ("name", "description", "runbook_type", "items"),
}

_PLAIN = {
    "finding": SNAPSHOT_FIELDS["finding"][:-1],  # default_tags is resolved to names
    "testcase": SNAPSHOT_FIELDS["testcase"],
    "runbook": ("name", "description", "runbook_type"),
}


def _plain(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, list):
        return list(value)
    return value


async def _tag_names(db: AsyncSession, tag_ids: Optional[list]) -> list[str]:
    from models.finding import Tag
    ids = [t for t in (tag_ids or []) if t]
    if not ids:
        return []
    names = dict((await db.execute(select(Tag.id, Tag.name).where(Tag.id.in_(ids)))).all())
    return [names[t] for t in ids if t in names]


async def _runbook_outline(db: AsyncSession, runbook_id: str) -> str:
    """The runbook's item tree as an indented list of test case titles (the
    frozen copy when there is one), so a diff shows added / moved items."""
    from sqlalchemy.orm import selectinload
    from models.runbook import RunbookItem
    items = (await db.execute(
        select(RunbookItem).where(RunbookItem.runbook_id == runbook_id)
        .options(selectinload(RunbookItem.template))
        .execution_options(populate_existing=True)
    )).scalars().all()
    by_parent: dict[Optional[str], list] = {}
    ids = {i.id for i in items}
    for i in items:
        by_parent.setdefault(i.parent_id if i.parent_id in ids else None, []).append(i)
    lines: list[str] = []

    def walk(parent: Optional[str], depth: int) -> None:
        for i in sorted(by_parent.get(parent, []), key=lambda x: (x.sort_order, x.id)):
            title = i.frozen_title or (i.template.title if i.template else "(deleted template)")
            lines.append("  " * depth + "- " + title)
            if depth < 50:
                walk(i.id, depth + 1)
    walk(None, 0)
    return "\n".join(lines)


async def snapshot(db: AsyncSession, kind: str, obj: Any) -> dict:
    """The content of a template as a JSON-able dict (SNAPSHOT_FIELDS)."""
    snap = {f: _plain(getattr(obj, f, None)) for f in _PLAIN[kind]}
    if kind == "finding":
        snap["default_tags"] = await _tag_names(db, obj.default_tag_ids)
    elif kind == "runbook":
        snap["items"] = await _runbook_outline(db, obj.id)
    return snap


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def changed_fields(kind: str, before: Optional[dict], after: dict) -> list[str]:
    """Fields whose value differs (an empty string, list and null are the same)."""
    before = before or {}
    out = []
    for f in SNAPSHOT_FIELDS[kind]:
        a, b = before.get(f), after.get(f)
        if _empty(a) and _empty(b):
            continue
        if a != b:
            out.append(f)
    return out


def diff(kind: str, before: Optional[dict], after: dict) -> list[dict]:
    """Field-level changes between two snapshots, in display order."""
    before = before or {}
    return [{"field": f, "before": before.get(f), "after": after.get(f)}
            for f in changed_fields(kind, before, after)]


async def latest_revision(db: AsyncSession, kind: str, template_id: str) -> Optional[TemplateRevision]:
    return (await db.execute(
        select(TemplateRevision)
        .where(TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id)
        .order_by(TemplateRevision.revision.desc()).limit(1)
    )).scalar_one_or_none()


async def current_revision_number(db: AsyncSession, kind: str, template_id: Optional[str],
                                  at: Optional[datetime] = None) -> Optional[int]:
    """The template's latest revision number (None: never published since
    revisions exist), or the latest one written by ``at``. Stamped on a
    record made from the template."""
    if not template_id:
        return None
    q = select(func.max(TemplateRevision.revision)).where(
        TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id)
    if at is not None:
        q = q.where(TemplateRevision.created_at <= at)
    return (await db.execute(q)).scalar_one_or_none()


async def revision_numbers(db: AsyncSession, kind: str, wanted) -> dict:
    """current_revision_number for many ``(template_id, at)`` pairs in one
    query: {(template_id, at): revision or None}."""
    wanted = list(dict.fromkeys(w for w in wanted if w[0]))
    ids = list({tid for tid, _ in wanted})
    rows = (await db.execute(
        select(TemplateRevision.template_id, TemplateRevision.revision, TemplateRevision.created_at).where(
            TemplateRevision.template_type == kind, TemplateRevision.template_id.in_(ids)))).all() if ids else []
    by_id: dict = {}
    for tid, rev, created in rows:
        by_id.setdefault(tid, []).append((rev, created))
    out = {}
    for tid, at in wanted:
        revs = [r for r, c in by_id.get(tid, []) if at is None or (c is not None and c <= at)]
        out[(tid, at)] = max(revs) if revs else None
    return out


async def record_revision(db: AsyncSession, kind: str, obj: Any, user_id: Optional[str],
                          event: str) -> Optional[TemplateRevision]:
    """Snapshot a published template as its next revision, unless its content
    equals the latest revision's. ``event`` is "published" or "edited".
    Flushes the pending changes first; leaves the commit to the caller."""
    await db.flush()
    snap = await snapshot(db, kind, obj)
    for _attempt in range(3):
        latest = await latest_revision(db, kind, obj.id)
        if latest is not None and not changed_fields(kind, latest.snapshot, snap):
            return None
        rev = TemplateRevision(
            template_type=kind, template_id=obj.id,
            revision=(latest.revision + 1) if latest else 1,
            event=event, snapshot=snap,
            changed_fields=changed_fields(kind, latest.snapshot if latest else None, snap),
            created_by=user_id, updated_by=user_id,
        )
        try:
            # A concurrent writer that took the same number loses the
            # unique index and re-reads the latest revision.
            async with db.begin_nested():
                db.add(rev)
                await db.flush()
            return rev
        except IntegrityError:
            continue
    return None


async def delete_revisions(db: AsyncSession, kind: str, template_id: str) -> None:
    await db.execute(delete(TemplateRevision).where(
        TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id))


async def drift(db: AsyncSession, kind: str, record: Any) -> dict:
    """Whether the template a record was made from has changed since.

    The baseline is the record's ``source_template_revision``; a record from
    before revisions existed falls back to the last revision written before
    the record was created. Returns the fields of TemplateDrift that don't
    need the template row."""
    template_id = record.source_template_id
    base = record.source_template_revision
    latest = await latest_revision(db, kind, template_id) if template_id else None
    if template_id and base is None and record.created_at is not None:
        base = (await db.execute(
            select(func.max(TemplateRevision.revision)).where(
                TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id,
                TemplateRevision.created_at <= record.created_at)
        )).scalar_one_or_none()
    changed = latest is not None and (base is None or latest.revision > base)
    fields: list[str] = []
    if changed and base is not None:
        base_row = (await db.execute(select(TemplateRevision).where(
            TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id,
            TemplateRevision.revision == base))).scalar_one_or_none()
        fields = changed_fields(kind, base_row.snapshot if base_row else None, latest.snapshot)
        changed = bool(fields)
    return {
        "template_id": template_id,
        "created_from_revision": base,
        "current_revision": latest.revision if latest else None,
        "changed": changed,
        "changed_fields": fields,
    }


# ── list filters ──────────────────────────────────────────────────────────

#: "Not updated in 12 months".
STALE_AFTER = timedelta(days=365)


def library_filters(template_model: Any, record_link: Any, unused: bool, stale: bool) -> list:
    """WHERE clauses for a template library's "never used" / "not updated in
    12 months" filters. ``record_link`` is the column on the records made
    from it that points back (Finding.source_template_id, ...). "Never used"
    is a template never applied and with no record made from it in any
    engagement (the usage counter is global too, so this shows no record)."""
    out = []
    if unused:
        out.append(template_model.usage_count == 0)
        out.append(~exists().where(record_link == template_model.id))
    if stale:
        out.append(template_model.updated_at < datetime.utcnow() - STALE_AFTER)
    return out


# ── tag defaults on finding templates ─────────────────────────────────────

async def replace_default_tag(db: AsyncSession, old_tag_id: str, new_tag_id: Optional[str]) -> None:
    """A tag merge (new_tag_id) or delete (None) carried to finding
    templates' default tags. Doesn't touch updated_at: not an edit."""
    from models.finding_template import FindingTemplate
    rows = (await db.execute(
        select(FindingTemplate.id, FindingTemplate.default_tag_ids)
        .where(cast(FindingTemplate.default_tag_ids, Text).contains(old_tag_id))
    )).all()
    for tid, ids in rows:
        ids = list(ids or [])
        if old_tag_id not in ids:
            continue
        out: list[str] = []
        for t in ids:
            t = new_tag_id if t == old_tag_id else t
            if t and t not in out:
                out.append(t)
        await db.execute(
            update(FindingTemplate).where(FindingTemplate.id == tid)
            .values(default_tag_ids=out, updated_at=FindingTemplate.updated_at)
            .execution_options(synchronize_session=False)
        )
