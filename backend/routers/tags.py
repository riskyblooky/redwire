from fastapi import APIRouter, Depends, HTTPException, Response, status, Query
from auth.rbac import permission_denied
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete as sa_delete, update as sa_update
from typing import Iterable, Optional
from database import get_db

from models.user import User
from models.finding import Tag
from models.permission import Permission
from schemas.tag import TagCreate, TagUpdate, TagResponse, TagMerge, TagUsage
from auth.dependencies import get_current_user
from auth.permissions import has_global_permission
from utils.collaboration import create_activity_log


router = APIRouter(prefix="/tags", tags=["tags"])


def tag_key(name: str) -> str:
    """Case- and separator-insensitive form of a tag name: "SQLi" / "sqli",
    and "SQL Injection" / "sql-injection" / "SQL_INJECTION", share one key
    (the configurable types' rule, utils.asset_types.type_key)."""
    from utils.asset_types import type_key
    return type_key(name)


async def _check_similar_name(db: AsyncSession, name: str, entity_type: str,
                              exclude_id: Optional[str] = None) -> None:
    """409 when another tag of the same scope differs from ``name`` only in
    case or separators: two such tags split the same records between them.
    A tag may be recased itself (``exclude_id``)."""
    key = tag_key(name)
    rows = await db.execute(select(Tag.id, Tag.name).where(Tag.entity_type == entity_type))
    clash = next((n for i, n in rows.all() if i != exclude_id and tag_key(n) == key), None)
    if clash is not None:
        raise HTTPException(
            status_code=409,
            detail=f"'{name}' is the same tag as the existing '{clash}' (names are compared ignoring case "
                   f"and separators); use it, or merge the two",
        )


async def _visible_usage(db: AsyncSession, user: User, tag_ids: Iterable[str]) -> dict[str, TagUsage]:
    """Per tag, how many findings, test cases and engagements carry it,
    counting only records the caller can see: findings / test cases in
    engagements where they hold finding_view / testcase_view (the global
    lists' scope_filter), engagements the engagements list would show
    them (every one with the admin roles or view_all_engagements, else
    their assignments; proposed engagements only with view_all_engagements,
    which is what the list's include_proposed needs). Never a total from
    an engagement they can't open."""
    from auth.rbac import scope_filter, sees_every_engagement
    from models.associations import EngagementAssignment, EngagementTag, FindingTag, TestCaseTag
    from models.engagement import Engagement
    from models.finding import Finding
    from models.testcase import TestCase
    from utils import status_roles

    ids = list(tag_ids)
    usage = {i: TagUsage() for i in ids}
    if not ids:
        return usage

    async def _count(tag_col, query, attr: str) -> None:
        for tid, n in (await db.execute(query.where(tag_col.in_(ids)).group_by(tag_col))).all():
            setattr(usage[tid], attr, n)

    q = select(FindingTag.tag_id, func.count()).join(Finding, Finding.id == FindingTag.finding_id)
    if (clause := scope_filter(user, Finding.engagement_id, Permission.FINDING_VIEW)) is not None:
        q = q.where(clause)
    await _count(FindingTag.tag_id, q, "findings")

    q = select(TestCaseTag.tag_id, func.count()).join(TestCase, TestCase.id == TestCaseTag.testcase_id)
    if (clause := scope_filter(user, TestCase.engagement_id, Permission.TESTCASE_VIEW)) is not None:
        q = q.where(clause)
    await _count(TestCaseTag.tag_id, q, "testcases")

    view_all_perm = await has_global_permission(user, Permission.VIEW_ALL_ENGAGEMENTS, db)
    q = select(EngagementTag.tag_id, func.count()).join(Engagement, Engagement.id == EngagementTag.engagement_id)
    if not (view_all_perm or sees_every_engagement(user)):
        q = q.where(Engagement.id.in_(
            select(EngagementAssignment.engagement_id).where(EngagementAssignment.user_id == user.id)))
    if not view_all_perm:
        q = q.where(Engagement.status != status_roles.ENGAGEMENT_PIPELINE)
    await _count(EngagementTag.tag_id, q, "engagements")

    for u in usage.values():
        u.total = u.findings + u.testcases + u.engagements
    return usage


@router.get("", response_model=Page[TagResponse])
async def get_tags(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    entity_type: Optional[str] = Query(None, description="Filter to one scope: finding | testcase | engagement"),
    with_usage: bool = Query(False, description="Add each tag's usage: how many findings, test cases and "
                                                "engagements carry it, counting only records the caller can view."),
    page: listing.ListParams = Depends(listing.list_params()),
):
    """Get tags, optionally filtered to a single entity-type scope (every
    one when no limit is sent; the total is in X-Total-Count).

    ``with_usage=true`` adds ``usage`` to each tag. The counts are scoped
    to the caller: records in engagements they can't view are left out."""
    filters = [Tag.entity_type == entity_type] if entity_type else []
    if page.q:
        filters.append(listing.search_clause(page.q, [Tag.name]))
    sortable = {"name": func.lower(Tag.name), "entity_type": Tag.entity_type}
    rank = listing.search_rank(page.q, [Tag.name]) if page.q else None
    order = listing.order_keys(page, sortable, default="name", default_descending=False, pk=Tag.id, rank=rank)
    rows = await listing.count_and_page(db, response, select(Tag).where(*filters), page,
                                        count_from=Tag, filters=filters, order=order)
    tags = [r[0] for r in rows]
    if not with_usage:
        return listing.page(tags, page)
    usage = await _visible_usage(db, current_user, (t.id for t in tags))
    items = [TagResponse.model_validate(t).model_copy(update={"usage": usage[t.id]}) for t in tags]
    return listing.page(items, page)


@router.post("", response_model=TagResponse, status_code=status.HTTP_201_CREATED)
async def create_tag(
    tag_data: TagCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new tag. Requires manage_tags permission.

    Names are unique per scope ignoring case and separators: "sqli" next
    to an existing "SQLi" finding tag is a 409 naming the existing one."""
    if not await has_global_permission(current_user, Permission.MANAGE_TAGS, db):
        raise permission_denied(Permission.MANAGE_TAGS, "create tags")

    # Uniqueness is per (name, entity_type) — the same name may exist for a
    # different scope (e.g. "critical" as both a finding and engagement tag).
    await _check_similar_name(db, tag_data.name, tag_data.entity_type)

    new_tag = Tag(**tag_data.model_dump())
    db.add(new_tag)
    await db.commit()
    await db.refresh(new_tag)
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="created_tag",
        resource_type="tag", resource_id=new_tag.id, resource_name=new_tag.name,
        details=f"Created {new_tag.entity_type} tag '{new_tag.name}'",
    )
    return new_tag


@router.put("/{tag_id}", response_model=TagResponse)
async def update_tag(
    tag_id: str,
    tag_data: TagUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a tag. Requires manage_tags permission. A rename onto another
    tag of the scope (ignoring case and separators) is a 409: merge instead."""
    if not await has_global_permission(current_user, Permission.MANAGE_TAGS, db):
        raise permission_denied(Permission.MANAGE_TAGS, "edit tags")

    result = await db.execute(select(Tag).where(Tag.id == tag_id))
    tag = result.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    update_fields = tag_data.model_dump(exclude_unset=True)
    old_name = tag.name

    # If renaming, check uniqueness within the tag's own scope.
    if update_fields.get("name") and update_fields["name"] != tag.name:
        await _check_similar_name(db, update_fields["name"], tag.entity_type, exclude_id=tag.id)

    for field, value in update_fields.items():
        setattr(tag, field, value)

    await db.commit()
    await db.refresh(tag)
    changes = []
    if tag.name != old_name:
        changes.append(f"renamed from '{old_name}'")
    if "color" in update_fields:
        changes.append("color changed")
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="updated_tag",
        resource_type="tag", resource_id=tag.id, resource_name=tag.name,
        details=f"Updated tag '{tag.name}'" + (f": {', '.join(changes)}" if changes else ""),
    )
    return tag


def _trigger_entity(trigger_type: str) -> Optional[str]:
    """The tag kind a trigger's ``tags`` condition reads (None: any)."""
    for kind in ("finding", "testcase", "engagement"):
        if kind in (trigger_type or ""):
            return kind
    return None


def _rename_in_tag_condition(value, old_name: str, new_name: str):
    """A ``tags`` condition value with ``old_name`` swapped for ``new_name``
    (matched as the engine does: trimmed, case-insensitive), once each;
    None when it doesn't name ``old_name``. Keeps the value's shape (a list,
    or a comma-separated string)."""
    items = [str(v) for v in value] if isinstance(value, (list, tuple)) else \
        ([] if value is None else str(value).split(","))
    old_key = old_name.strip().lower()
    if not any(v.strip().lower() == old_key for v in items):
        return None
    out, seen = [], set()
    for v in items:
        v = new_name if v.strip().lower() == old_key else v.strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out if isinstance(value, (list, tuple)) else ", ".join(out)


async def _repoint_automation_rules(db: AsyncSession, source: Tag, target: Tag) -> int:
    """Point automation rules at ``target`` instead of the merged ``source``:
    add_tags actions (by tag id) and ``tags`` conditions (by tag name) of
    rules whose trigger reads that kind of tag. Runs in the merge's
    transaction. Returns the number of rules changed."""
    from models.automation import AutomationRule
    changed = 0
    for rule in (await db.execute(select(AutomationRule).with_for_update())).scalars().all():
        touched = False
        actions = []
        for action in rule.actions or []:
            ids = action.get("tag_ids") if isinstance(action, dict) and action.get("type") == "add_tags" else None
            if isinstance(ids, list) and source.id in ids:
                new_ids = list(dict.fromkeys(target.id if i == source.id else i for i in ids))
                action = {**action, "tag_ids": new_ids}
                touched = True
            actions.append(action)
        conditions = []
        entity = _trigger_entity(rule.trigger_type)
        for cond in rule.conditions or []:
            if isinstance(cond, dict) and cond.get("field") == "tags" and entity in (None, source.entity_type):
                new_value = _rename_in_tag_condition(cond.get("value"), source.name, target.name)
                if new_value is not None:
                    cond = {**cond, "value": new_value}
                    touched = True
            conditions.append(cond)
        if touched:
            # Fresh lists so SQLAlchemy sees the JSON columns change.
            rule.actions = actions
            rule.conditions = conditions
            changed += 1
    return changed


@router.post("/{tag_id}/merge", response_model=TagResponse)
async def merge_tag(
    tag_id: str,
    body: TagMerge,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Merge this tag into another of the same scope: every finding, test
    case and engagement carrying it carries the target instead (once, if it
    already had both), automation rules that add it or test for it use the
    target, and this tag is deleted, in one transaction.

    Requires manage_tags, the permission that already edits and deletes a
    tag on every record: like a delete, a merge reaches records in
    engagements the caller can't view. Returns the target tag."""
    if not await has_global_permission(current_user, Permission.MANAGE_TAGS, db):
        raise permission_denied(Permission.MANAGE_TAGS, "merge tags")
    if body.into_tag_id == tag_id:
        raise HTTPException(status_code=400, detail="A tag can't be merged into itself")

    from models.associations import EngagementTag, FindingTag, TestCaseTag

    rows = (await db.execute(
        select(Tag).where(Tag.id.in_([tag_id, body.into_tag_id])).with_for_update()
    )).scalars().all()
    by_id = {t.id: t for t in rows}
    source, target = by_id.get(tag_id), by_id.get(body.into_tag_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    if target is None:
        raise HTTPException(status_code=404, detail="Target tag not found")
    if source.entity_type != target.entity_type:
        raise HTTPException(
            status_code=400,
            detail=f"'{source.name}' is a {source.entity_type} tag and '{target.name}' a "
                   f"{target.entity_type} tag; only tags of the same kind can be merged",
        )

    source_name, target_name, target_id = source.name, target.name, target.id
    for table, record_col in ((FindingTag, FindingTag.finding_id), (TestCaseTag, TestCaseTag.testcase_id),
                              (EngagementTag, EngagementTag.engagement_id)):
        # Move the source's links that the target doesn't already have; the
        # rest (records carrying both) go with the source below.
        already = select(record_col).where(table.tag_id == target_id)
        await db.execute(
            sa_update(table)
            .where(table.tag_id == tag_id, record_col.not_in(already))
            .values(tag_id=target_id)
            .execution_options(synchronize_session=False)
        )
        await db.execute(sa_delete(table).where(table.tag_id == tag_id).execution_options(synchronize_session=False))
    from utils.template_revisions import replace_default_tag
    await replace_default_tag(db, tag_id, target_id)  # finding templates' default tags
    rules_updated = await _repoint_automation_rules(db, source, target)
    await db.execute(sa_delete(Tag).where(Tag.id == tag_id).execution_options(synchronize_session=False))
    await db.commit()

    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="merged_tag",
        resource_type="tag", resource_id=target_id, resource_name=target_name,
        details=f"Merged tag '{source_name}' into '{target_name}'"
                + (f"; {rules_updated} automation rule(s) now use '{target_name}'" if rules_updated else ""),
        extra_context={"merged_tag_id": tag_id, "merged_tag_name": source_name},
    )
    result = await db.execute(select(Tag).where(Tag.id == target_id))
    return result.scalar_one()


@router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tag(
    tag_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a tag. Requires manage_tags permission. Removes it from every
    record carrying it, in every engagement."""
    if not await has_global_permission(current_user, Permission.MANAGE_TAGS, db):
        raise permission_denied(Permission.MANAGE_TAGS, "delete tags")

    result = await db.execute(select(Tag).where(Tag.id == tag_id))
    tag = result.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    name, entity_type = tag.name, tag.entity_type
    from utils.template_revisions import replace_default_tag
    await replace_default_tag(db, tag.id, None)  # finding templates' default tags
    await db.delete(tag)
    await db.commit()
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="deleted_tag",
        resource_type="tag", resource_id=tag_id, resource_name=name,
        details=f"Deleted {entity_type} tag '{name}'",
    )
    return None
