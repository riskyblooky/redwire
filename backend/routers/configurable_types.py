from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select, func
from typing import List

from database import get_db
from models.configurable_type import ConfigurableType
from models.user import User
from schemas.configurable_type import (
    ConfigurableTypeResponse, ConfigurableTypeCreate, ConfigurableTypeUpdate
)
from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from models.permission import Permission



VALID_CATEGORIES = {"asset", "testcase", "finding", "vault", "cleanup", "intel", "infra", "runbook",
                    "engagement", "client"}

# Who may write a category's types: client types belong to whoever manages
# clients; every other category to the type administrators.
_WRITE_PERMISSION = {"client": Permission.MANAGE_CLIENTS}


async def _require_write(category: str, user: User, db: AsyncSession) -> None:
    perm = _WRITE_PERMISSION.get(category, Permission.MANAGE_CONFIGURABLE_TYPES)
    await require_global_permission(perm, user, db)

router = APIRouter(
    prefix="/configurable-types",
    tags=["configurable-types"],
)


def _validate_category(category: str) -> str:
    if category not in VALID_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid category '{category}'. Must be one of: {', '.join(sorted(VALID_CATEGORIES))}"
        )
    return category


@router.get("/{category}", response_model=List[ConfigurableTypeResponse])
async def list_types(
    category: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all configurable types for a given category, ordered by sort_order."""
    _validate_category(category)
    result = await db.execute(
        select(ConfigurableType)
        .where(ConfigurableType.category == category)
        .order_by(ConfigurableType.sort_order, ConfigurableType.name)
    )
    return result.scalars().all()


@router.post(
    "/{category}",
    response_model=ConfigurableTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_type(
    category: str,
    data: ConfigurableTypeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new configurable type."""
    _validate_category(category)
    await _require_write(category, current_user, db)

    await _check_similar_name(db, category, data.name)
    _check_name_length(category, data.name)

    # Get max sort_order for this category
    max_result = await db.execute(
        select(func.max(ConfigurableType.sort_order))
        .where(ConfigurableType.category == category)
    )
    max_order = max_result.scalar() or 0

    new_type = ConfigurableType(
        category=category,
        name=data.name,
        description=data.description,
        color=data.color or "#6366f1",
        sort_order=max_order + 1,
    )
    db.add(new_type)
    try:
        await db.commit()
        await db.refresh(new_type)
    except IntegrityError as e:
        # Only a duplicate is a conflict; anything else (an outage, a bad
        # reference) goes to the global handler with its real status.
        await db.rollback()
        if "duplicate key" not in str(e.orig):
            raise
        raise HTTPException(status_code=409, detail=f"Type name '{data.name}' already exists in category '{category}'")
    return new_type


@router.put(
    "/{category}/{type_id}",
    response_model=ConfigurableTypeResponse,
)
async def update_type(
    category: str,
    type_id: str,
    data: ConfigurableTypeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a configurable type."""
    _validate_category(category)
    await _require_write(category, current_user, db)
    result = await db.execute(
        select(ConfigurableType)
        .where(ConfigurableType.id == type_id, ConfigurableType.category == category)
    )
    ct = result.scalar_one_or_none()
    if not ct:
        raise HTTPException(status_code=404, detail="Type not found")

    updates = data.model_dump(exclude_unset=True)
    if updates.get("name"):
        await _check_similar_name(db, category, updates["name"], exclude_id=ct.id)
        _check_name_length(category, updates["name"])
        if updates["name"] != ct.name:
            await _carry_rename(db, category, ct.name, updates["name"])
    for key, value in updates.items():
        setattr(ct, key, value)

    try:
        await db.commit()
        await db.refresh(ct)
    except IntegrityError as e:
        # Only a duplicate is a conflict; anything else (an outage, a bad
        # reference) goes to the global handler with its real status.
        await db.rollback()
        if "duplicate key" not in str(e.orig):
            raise
        raise HTTPException(status_code=409, detail="Type name must be unique within category")
    return ct


@router.delete(
    "/{category}/{type_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_type(
    category: str,
    type_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a configurable type (blocked if system type or in use)."""
    _validate_category(category)
    await _require_write(category, current_user, db)
    result = await db.execute(
        select(ConfigurableType)
        .where(ConfigurableType.id == type_id, ConfigurableType.category == category)
    )
    ct = result.scalar_one_or_none()
    if not ct:
        raise HTTPException(status_code=404, detail="Type not found")

    if ct.is_system:
        raise HTTPException(status_code=400, detail="Cannot delete a system type")

    # Check if any entities reference this type
    usage_check = await _check_usage(db, category, ct)
    if usage_check:
        raise HTTPException(status_code=400, detail=f"Cannot delete — {usage_check}")

    await db.delete(ct)
    await db.commit()
    return None


async def _check_similar_name(db: AsyncSession, category: str, name: str, exclude_id: str | None = None) -> None:
    """409 when another type in the category differs from ``name`` only in
    case or separators ("Jumpbox" / "JUMPBOX", "Post Exploitation" /
    "Post-Exploitation"): records match types that way, so two such types
    would both claim the same records."""
    from utils.asset_types import type_key
    rows = await db.execute(
        select(ConfigurableType.id, ConfigurableType.name).where(ConfigurableType.category == category))
    key = type_key(name)
    clash = next((n for i, n in rows.all() if i != exclude_id and type_key(n) == key), None)
    if clash is not None:
        raise HTTPException(status_code=409, detail=f"'{name}' is the same type as the existing '{clash}' in '{category}'")


# Categories whose records store the type's name in a short column.
_NAME_COLUMN_LENGTH = {"infra": 20}


def _check_name_length(category: str, name: str) -> None:
    cap = _NAME_COLUMN_LENGTH.get(category)
    if cap and len(name) > cap:
        raise HTTPException(status_code=400, detail=f"A {category} type name can be at most {cap} characters")


async def _carry_rename(db: AsyncSession, category: str, old: str, new: str) -> None:
    """Infrastructure records hold their type by name and are checked
    against the configured types on every save, so a rename moves them
    along (servers' type, domain / server assignments' purpose); otherwise
    they couldn't be saved until re-typed. Committed with the rename."""
    if category != "infra":
        return
    from sqlalchemy import update
    from models.infra_domain import InfraAssignment
    from models.infra_item import InfraItem
    await db.execute(update(InfraItem).where(InfraItem.infra_type == old).values(infra_type=new)
                     .execution_options(synchronize_session=False))
    await db.execute(update(InfraAssignment).where(InfraAssignment.purpose == old).values(purpose=new)
                     .execution_options(synchronize_session=False))


async def _check_usage(db: AsyncSession, category: str, ct: ConfigurableType) -> str | None:
    """Check if a type is in use by any entity. Returns an error message or None."""
    name = ct.name
    if category == "engagement":
        from models.engagement import Engagement
        result = await db.execute(select(Engagement.id).where(Engagement.engagement_type == name).limit(1))
        if result.scalar_one_or_none():
            return "engagements are using this type"
    elif category == "client":
        from models.client import Client
        # Clients reference their type by id, not by name.
        result = await db.execute(select(Client.id).where(Client.client_type_id == ct.id).limit(1))
        if result.scalar_one_or_none():
            return "clients are using this type; reassign them first"
    elif category == "asset":
        from models.asset import Asset
        result = await db.execute(select(Asset).where(Asset.asset_type == name).limit(1))
        if result.scalar_one_or_none():
            return "assets are using this type"
    elif category == "testcase":
        from models.testcase import TestCase
        result = await db.execute(select(TestCase).where(TestCase.category == name).limit(1))
        if result.scalar_one_or_none():
            return "test cases are using this category"
    elif category == "finding":
        from models.finding import Finding
        result = await db.execute(select(Finding).where(Finding.category == name).limit(1))
        if result.scalar_one_or_none():
            return "findings are using this category"
    elif category == "vault":
        from models.vault import VaultItem
        result = await db.execute(select(VaultItem).where(VaultItem.item_type == name).limit(1))
        if result.scalar_one_or_none():
            return "vault items are using this type"
    elif category == "cleanup":
        from models.cleanup_artifact import CleanupArtifact
        result = await db.execute(select(CleanupArtifact).where(CleanupArtifact.artifact_type == name).limit(1))
        if result.scalar_one_or_none():
            return "cleanup items are using this type"
    elif category == "infra":
        from models.infra_item import InfraItem
        result = await db.execute(select(InfraItem.id).where(InfraItem.infra_type == name).limit(1))
        if result.scalar_one_or_none():
            return "infrastructure items are using this type; re-type them first"
    elif category == "runbook":
        from models.runbook import Runbook
        result = await db.execute(select(Runbook).where(Runbook.runbook_type == name).limit(1))
        if result.scalar_one_or_none():
            return "runbooks are using this type"
    return None
