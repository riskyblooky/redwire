from fastapi import APIRouter, Depends, HTTPException, status, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from typing import List, Optional
from utils import listing
from datetime import datetime

from database import get_db
from models.user import User
from models.cleanup_artifact import CleanupArtifact, CleanupArtifactStatus
from models.finding import Finding
from models.testcase import TestCase
from models.asset import Asset
from schemas.cleanup_artifact import CleanupArtifactCreate, CleanupArtifactUpdate, CleanupArtifactResponse
from utils.link_visibility import hide_unviewable_links
from auth.dependencies import get_current_user
from auth.rbac import check_engagement_permission, require_engagement_perm, sees_every_engagement, writes_every_engagement
from models.permission import Permission
from utils.collaboration import create_activity_log, build_change_summary, compute_changes_dict
from sqlalchemy.orm import selectinload
from models.loaders import load, options

router = APIRouter(prefix="/cleanup-artifacts", tags=["cleanup-artifacts"])


# ── Engagement-scoping guards (GHSA-6r9w-whxr-3gvr) ─────────────────────

# READ_ONLY_ADMIN views everything but only writes with an explicit grant.
_is_admin = sees_every_engagement
_is_write_admin = writes_every_engagement


async def _require_artifact_view(
    artifact: CleanupArtifact, current_user: User, db: AsyncSession
) -> None:
    if _is_admin(current_user):
        return
    if not await check_engagement_permission(
        current_user.id, artifact.engagement_id, Permission.CLEANUP_VIEW.value, db
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions. You need the 'cleanup_view' permission.",
        )


async def _require_artifact_edit(
    artifact: CleanupArtifact, current_user: User, db: AsyncSession
) -> None:
    """Owner -> CLEANUP_EDIT, otherwise CLEANUP_EDIT_ANY (matches PATCH/DELETE)."""
    if _is_write_admin(current_user):
        return
    perm = (
        Permission.CLEANUP_EDIT.value
        if artifact.created_by == current_user.id
        else Permission.CLEANUP_EDIT_ANY.value
    )
    if not await check_engagement_permission(
        current_user.id, artifact.engagement_id, perm, db
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Insufficient permissions. You need the '{perm}' permission.",
        )


# ============ CRUD ============

@router.get("/facets")
async def get_cleanup_facets(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The engagement's cleanup artifact count, in all and by status (the
    tab's stat cards), whatever the list's page and filters."""
    await require_engagement_perm(current_user, engagement_id, Permission.CLEANUP_VIEW, db)
    rows = (await db.execute(
        select(CleanupArtifact.status, func.count()).where(CleanupArtifact.engagement_id == engagement_id)
        .group_by(CleanupArtifact.status)
    )).all()
    return {"total": sum(n for _, n in rows), "statuses": {st.value: n for st, n in rows}}


@router.get("", response_model=List[CleanupArtifactResponse])
@hide_unviewable_links(CleanupArtifactResponse)
async def get_cleanup_artifacts(
    engagement_id: str,
    response: Response,
    status_filter: Optional[List[CleanupArtifactStatus]] = Query(None, alias="status"),
    artifact_type: Optional[List[str]] = Query(None),
    page: listing.ListParams = Depends(listing.list_params()),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cleanup artifacts of an engagement, newest first; every one unless
    ``limit`` is given. The total matching is in ``X-Total-Count``. ``q``
    searches title, type, location and description. Sort by
    ``created_at``, ``updated_at``, ``title``, ``artifact_type``,
    ``status``, ``cleaned_at`` or ``created_by_username``."""
    await require_engagement_perm(current_user, engagement_id, Permission.CLEANUP_VIEW, db)

    filters = [CleanupArtifact.engagement_id == engagement_id]
    if status_filter:
        filters.append(CleanupArtifact.status.in_(status_filter))
    if artifact_type:
        filters.append(CleanupArtifact.artifact_type.in_(artifact_type))
    if page.q:
        filters.append(listing.search_clause(page.q, [CleanupArtifact.title, CleanupArtifact.artifact_type,
                                                      CleanupArtifact.location, CleanupArtifact.description]))
    query = (
        select(CleanupArtifact, User.username.label("creator_username"), User.full_name.label("creator_full_name"), User.profile_photo.label("creator_profile_photo"))
        .outerjoin(User, CleanupArtifact.created_by == User.id)
        .options(
            selectinload(CleanupArtifact.findings),
            selectinload(CleanupArtifact.testcases),
            selectinload(CleanupArtifact.assets),
            selectinload(CleanupArtifact.cleaned_by_user),
        )
        .where(*filters)
    )
    sortable = {
        "created_at": CleanupArtifact.created_at,
        "updated_at": CleanupArtifact.updated_at,
        "title": func.lower(CleanupArtifact.title),
        "artifact_type": CleanupArtifact.artifact_type,
        "status": CleanupArtifact.status,
        "cleaned_at": CleanupArtifact.cleaned_at,
        "created_by_username": func.lower(User.username),
    }
    rank = listing.search_rank(page.q, [CleanupArtifact.title, CleanupArtifact.location]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=CleanupArtifact.id, rank=rank)
    rows = await listing.count_and_page(db, response, query, page, count_from=CleanupArtifact,
                                        filters=filters, order=order)

    items = []
    for artifact, creator_username, creator_full_name, creator_profile_photo in rows:
        item_dict = CleanupArtifactResponse.model_validate(artifact).model_dump()
        item_dict["created_by_username"] = creator_username
        item_dict["created_by_full_name"] = creator_full_name
        item_dict["created_by_profile_photo"] = creator_profile_photo
        if artifact.cleaned_by_user:
            item_dict["cleaned_by_username"] = artifact.cleaned_by_user.username
        items.append(CleanupArtifactResponse(**item_dict))

    return items


@router.get("/{artifact_id}", response_model=CleanupArtifactResponse)
@hide_unviewable_links(CleanupArtifactResponse)
async def get_cleanup_artifact(
    artifact_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single cleanup artifact by ID."""
    result = await db.execute(
        select(CleanupArtifact, User.username.label("creator_username"), User.full_name.label("creator_full_name"), User.profile_photo.label("creator_profile_photo"))
        .outerjoin(User, CleanupArtifact.created_by == User.id)
        .options(
            selectinload(CleanupArtifact.findings),
            selectinload(CleanupArtifact.testcases),
            selectinload(CleanupArtifact.assets),
            selectinload(CleanupArtifact.cleaned_by_user),
        )
        .where(CleanupArtifact.id == artifact_id)
    )

    row = result.first()
    if not row:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")

    artifact, creator_username, creator_full_name, creator_profile_photo = row
    await _require_artifact_view(artifact, current_user, db)
    item_dict = CleanupArtifactResponse.model_validate(artifact).model_dump()
    item_dict["created_by_username"] = creator_username
    item_dict["created_by_full_name"] = creator_full_name
    item_dict["created_by_profile_photo"] = creator_profile_photo
    if artifact.cleaned_by_user:
        item_dict["cleaned_by_username"] = artifact.cleaned_by_user.username
    return CleanupArtifactResponse(**item_dict)


@router.post("", response_model=CleanupArtifactResponse, status_code=status.HTTP_201_CREATED)
@hide_unviewable_links(CleanupArtifactResponse)
async def create_cleanup_artifact(
    data: CleanupArtifactCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new cleanup artifact."""
    await require_engagement_perm(current_user, data.engagement_id, Permission.CLEANUP_CREATE, db)

    db_item = CleanupArtifact(
        **data.model_dump(),
        created_by=current_user.id,
    )
    if db_item.status == CleanupArtifactStatus.CLEANED:  # created already cleaned
        db_item.cleaned_at = datetime.utcnow()
        db_item.cleaned_by = current_user.id
    db.add(db_item)
    await db.commit()
    db_item = await load(db, CleanupArtifact, db_item.id)  # with the response's links

    await create_activity_log(
        db,
        engagement_id=db_item.engagement_id,
        user_id=current_user.id,
        action="created_cleanup_artifact",
        resource_type="cleanup_artifact",
        resource_id=db_item.id,
        resource_name=db_item.title,
        details=f"Created cleanup artifact: {db_item.title} ({db_item.artifact_type})",
    )

    return db_item


@router.patch("/{artifact_id}", response_model=CleanupArtifactResponse)
@hide_unviewable_links(CleanupArtifactResponse)
async def update_cleanup_artifact(
    artifact_id: str,
    data: CleanupArtifactUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a cleanup artifact."""
    result = await db.execute(
        select(CleanupArtifact)
        .options(selectinload(CleanupArtifact.findings), selectinload(CleanupArtifact.testcases), selectinload(CleanupArtifact.assets))
        .where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")

    is_admin = writes_every_engagement(current_user)
    is_owner = artifact.created_by == current_user.id

    if not is_admin:
        perm = Permission.CLEANUP_EDIT.value if is_owner else Permission.CLEANUP_EDIT_ANY.value
        has_permission = await check_engagement_permission(current_user.id, artifact.engagement_id, perm, db)
        if not has_permission:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. You need the '{perm}' permission.",
            )

    update_data = data.model_dump(exclude_unset=True)

    # Auto-set cleaned_at / cleaned_by when status transitions to CLEANED
    if "status" in update_data and update_data["status"] == CleanupArtifactStatus.CLEANED:
        if artifact.status != CleanupArtifactStatus.CLEANED:
            update_data["cleaned_at"] = datetime.utcnow()
            update_data["cleaned_by"] = current_user.id
    elif "status" in update_data and artifact.status == CleanupArtifactStatus.CLEANED:
        # Leaving CLEANED: it isn't cleaned any more, so don't keep showing
        # who cleaned it and when.
        update_data["cleaned_at"] = None
        update_data["cleaned_by"] = None

    change_details = build_change_summary(artifact, update_data, label=f"Updated cleanup artifact '{artifact.title}'")
    # Structured changes for automation matching (GHSA-88hm follow-up).
    changes = compute_changes_dict(artifact, update_data)

    for key, value in update_data.items():
        setattr(artifact, key, value)

    artifact.updated_by = current_user.id
    await db.commit()
    artifact = await load(db, CleanupArtifact, artifact.id)  # with the response's links

    await create_activity_log(
        db,
        engagement_id=artifact.engagement_id,
        user_id=current_user.id,
        action="updated_cleanup_artifact",
        resource_type="cleanup_artifact",
        resource_id=artifact.id,
        resource_name=artifact.title,
        details=change_details,
        extra_context={
            "status": artifact.status.value.lower() if artifact.status else None,
            "changes": changes,
        },
    )

    return artifact


@router.delete("/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cleanup_artifact(
    artifact_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a cleanup artifact."""
    result = await db.execute(select(CleanupArtifact).where(CleanupArtifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")

    is_admin = writes_every_engagement(current_user)
    is_owner = artifact.created_by == current_user.id

    if not is_admin:
        perm = Permission.CLEANUP_DELETE.value if is_owner else Permission.CLEANUP_DELETE_ANY.value
        has_permission = await check_engagement_permission(current_user.id, artifact.engagement_id, perm, db)
        if not has_permission:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. You need the '{perm}' permission.",
            )

    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, "cleanup_artifact", artifact.id)
    await db.delete(artifact)
    await db.commit()

    # Logged once the delete is committed (see create_activity_log).
    await create_activity_log(
        db,
        engagement_id=artifact.engagement_id,
        user_id=current_user.id,
        action="deleted_cleanup_artifact",
        resource_type="cleanup_artifact",
        resource_id=artifact.id,
        resource_name=artifact.title,
        details=f"Deleted cleanup artifact: {artifact.title}",
    )
    return None


# ============ Link / Unlink ============

@router.post("/{artifact_id}/findings/{finding_id}", status_code=status.HTTP_201_CREATED)
async def link_cleanup_to_finding(
    artifact_id: str,
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a cleanup artifact to a finding."""
    result = await db.execute(
        select(CleanupArtifact).options(selectinload(CleanupArtifact.findings)).where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    await _require_artifact_edit(artifact, current_user, db)

    result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = result.scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    if finding.engagement_id != artifact.engagement_id:
        raise HTTPException(status_code=400, detail="Finding belongs to a different engagement")

    if finding not in artifact.findings:
        artifact.findings.append(finding)
        await db.commit()

        await create_activity_log(
            db,
            engagement_id=artifact.engagement_id,
            user_id=current_user.id,
            action="linked_cleanup_artifact",
            resource_type="cleanup_artifact",
            resource_id=artifact.id,
            resource_name=artifact.title,
            details=f"Linked cleanup artifact '{artifact.title}' to finding '{finding.title}'",
        )

    return {"status": "linked"}


@router.delete("/{artifact_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_cleanup_from_finding(
    artifact_id: str,
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a cleanup artifact from a finding."""
    result = await db.execute(
        select(CleanupArtifact).options(selectinload(CleanupArtifact.findings)).where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    await _require_artifact_edit(artifact, current_user, db)

    result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = result.scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    if finding in artifact.findings:
        artifact.findings.remove(finding)
        await db.commit()

        await create_activity_log(
            db,
            engagement_id=artifact.engagement_id,
            user_id=current_user.id,
            action="unlinked_cleanup_artifact",
            resource_type="cleanup_artifact",
            resource_id=artifact.id,
            resource_name=artifact.title,
            details=f"Unlinked cleanup artifact '{artifact.title}' from finding '{finding.title}'",
        )

    return None


@router.post("/{artifact_id}/testcases/{testcase_id}", status_code=status.HTTP_201_CREATED)
async def link_cleanup_to_testcase(
    artifact_id: str,
    testcase_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a cleanup artifact to a test case."""
    result = await db.execute(
        select(CleanupArtifact).options(selectinload(CleanupArtifact.testcases)).where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    await _require_artifact_edit(artifact, current_user, db)

    result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    testcase = result.scalar_one_or_none()
    if not testcase:
        raise HTTPException(status_code=404, detail="Test case not found")
    if testcase.engagement_id != artifact.engagement_id:
        raise HTTPException(status_code=400, detail="Test case belongs to a different engagement")

    if testcase not in artifact.testcases:
        artifact.testcases.append(testcase)
        await db.commit()

        await create_activity_log(
            db,
            engagement_id=artifact.engagement_id,
            user_id=current_user.id,
            action="linked_cleanup_artifact",
            resource_type="cleanup_artifact",
            resource_id=artifact.id,
            resource_name=artifact.title,
            details=f"Linked cleanup artifact '{artifact.title}' to test case '{testcase.title}'",
        )

    return {"status": "linked"}


@router.delete("/{artifact_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_cleanup_from_testcase(
    artifact_id: str,
    testcase_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a cleanup artifact from a test case."""
    result = await db.execute(
        select(CleanupArtifact).options(selectinload(CleanupArtifact.testcases)).where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    await _require_artifact_edit(artifact, current_user, db)

    result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    testcase = result.scalar_one_or_none()
    if not testcase:
        raise HTTPException(status_code=404, detail="Test case not found")

    if testcase in artifact.testcases:
        artifact.testcases.remove(testcase)
        await db.commit()

        await create_activity_log(
            db,
            engagement_id=artifact.engagement_id,
            user_id=current_user.id,
            action="unlinked_cleanup_artifact",
            resource_type="cleanup_artifact",
            resource_id=artifact.id,
            resource_name=artifact.title,
            details=f"Unlinked cleanup artifact '{artifact.title}' from test case '{testcase.title}'",
        )

    return None


@router.post("/{artifact_id}/assets/{asset_id}", status_code=status.HTTP_201_CREATED)
async def link_cleanup_to_asset(
    artifact_id: str,
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a cleanup artifact to an asset."""
    result = await db.execute(
        select(CleanupArtifact).options(selectinload(CleanupArtifact.assets)).where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    await _require_artifact_edit(artifact, current_user, db)

    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset.engagement_id != artifact.engagement_id:
        raise HTTPException(status_code=400, detail="Asset belongs to a different engagement")

    if asset not in artifact.assets:
        artifact.assets.append(asset)
        await db.commit()

        await create_activity_log(
            db,
            engagement_id=artifact.engagement_id,
            user_id=current_user.id,
            action="linked_cleanup_artifact",
            resource_type="cleanup_artifact",
            resource_id=artifact.id,
            resource_name=artifact.title,
            details=f"Linked cleanup artifact '{artifact.title}' to asset '{asset.name}'",
        )

    return {"status": "linked"}


@router.delete("/{artifact_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_cleanup_from_asset(
    artifact_id: str,
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a cleanup artifact from an asset."""
    result = await db.execute(
        select(CleanupArtifact).options(selectinload(CleanupArtifact.assets)).where(CleanupArtifact.id == artifact_id)
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    await _require_artifact_edit(artifact, current_user, db)

    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    if asset in artifact.assets:
        artifact.assets.remove(asset)
        await db.commit()

        await create_activity_log(
            db,
            engagement_id=artifact.engagement_id,
            user_id=current_user.id,
            action="unlinked_cleanup_artifact",
            resource_type="cleanup_artifact",
            resource_id=artifact.id,
            resource_name=artifact.title,
            details=f"Unlinked cleanup artifact '{artifact.title}' from asset '{asset.name}'",
        )

    return None

