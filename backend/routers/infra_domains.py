"""Infrastructure lifecycle: domains, engagement usage history
(assignments), the opt-in DNS check and the infra site settings.

Domains are global like infra items, behind the same global permissions
(infra_view / infra_create / infra_edit / infra_delete). An assignment ties a
server or a domain to an engagement; writing one also needs engagement_view
on that engagement (404 when it's not one the caller can see, as linking to
a record does), and assignment lists only show the engagements the caller
can view.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from auth.rbac import has_engagement_perm, require_engagement_perm, scope_filter
from database import get_db
from models.client import Client
from models.engagement import Engagement
from models.infra_domain import InfraAssignment, InfraDomain, InfraDomainStatus
from models.infra_item import InfraItem
from models.permission import Permission
from models.user import User
from routers.infra import _notify_infra_change
from schemas.infra_domain import (
    DnsCheckResponse, EngagementInfrastructureResponse, InfraAssignmentCreate, InfraAssignmentEnd,
    InfraAssignmentResponse, InfraDomainCreate, InfraDomainResponse, InfraDomainUpdate,
    InfraSettingsResponse, InfraSettingsUpdate,
)
from schemas.page import Page
from utils import listing
from utils import infra_lifecycle as L
from utils.collaboration import compute_changes_dict, create_activity_log

router = APIRouter(prefix="/infra", tags=["infrastructure"])

_BURNED = InfraDomainStatus.BURNED.value


def _jsonable_changes(changes: dict) -> dict:
    """Dates as ISO strings: the changes ride in the automation context,
    which webhook actions serialize."""
    def conv(v):
        return v.isoformat() if isinstance(v, (date, datetime)) else v
    return {k: {kk: conv(vv) for kk, vv in v.items()} for k, v in changes.items()}


async def _load_domain(db: AsyncSession, domain_id: str) -> InfraDomain:
    d = (await db.execute(
        select(InfraDomain).options(selectinload(InfraDomain.servers)).where(InfraDomain.id == domain_id)
    )).scalar_one_or_none()
    if d is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    return d


async def _servers_for(db: AsyncSession, server_ids: List[str]) -> List[InfraItem]:
    ids = list(dict.fromkeys(server_ids))
    if not ids:
        return []
    rows = (await db.execute(select(InfraItem).where(InfraItem.id.in_(ids)))).scalars().all()
    missing = set(ids) - {r.id for r in rows}
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown server id(s): {', '.join(sorted(missing))}")
    return list(rows)


async def _name_taken(db: AsyncSession, name: str, exclude_id: Optional[str] = None) -> bool:
    q = select(InfraDomain.id).where(InfraDomain.name == name)
    if exclude_id:
        q = q.where(InfraDomain.id != exclude_id)
    return (await db.execute(q)).first() is not None


# ── Settings ─────────────────────────────────────────────────────

@router.get("/settings", response_model=InfraSettingsResponse)
async def read_infra_settings(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Infrastructure site settings (whether the DNS check is turned on)."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    return InfraSettingsResponse(dns_check_enabled=await L.dns_check_enabled(db))


@router.put("/settings", response_model=InfraSettingsResponse)
async def update_infra_settings(
    payload: InfraSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Turn the on-demand domain DNS check on or off (manage_site_settings)."""
    await require_global_permission(Permission.MANAGE_SITE_SETTINGS, current_user, db)
    from models.auth_settings import set_auth_setting
    before = await L.dns_check_enabled(db)
    await set_auth_setting(db, L.INFRA_DNS_CHECK_KEY, "true" if payload.dns_check_enabled else "false",
                           current_user.id)
    await db.commit()
    if before != payload.dns_check_enabled:
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_setting",
            resource_type="auth_setting", resource_id=L.INFRA_DNS_CHECK_KEY,
            resource_name="Infrastructure DNS check",
            details=f"Domain DNS check {'enabled' if payload.dns_check_enabled else 'disabled'}",
        )
    return InfraSettingsResponse(dns_check_enabled=payload.dns_check_enabled)


# ── Domains ──────────────────────────────────────────────────────

@router.get("/domains", response_model=Page[InfraDomainResponse])
async def list_domains(
    response: Response,
    status_filter: Optional[List[InfraDomainStatus]] = Query(None, alias="status"),
    expiring_within: Optional[int] = Query(None, ge=0, le=3650,
                                           description="Only domains expiring within this many days "
                                                       "(or already past expiry), excluding expired / retired"),
    page: listing.ListParams = Depends(listing.list_params(default_limit=50, max_limit=200)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List domains with optional status / expiring-soon filters; the total
    is in the body and X-Total-Count."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    search_cols = [InfraDomain.name, InfraDomain.registrar, InfraDomain.dns_provider, InfraDomain.notes]
    filters = []
    if page.q:
        filters.append(listing.search_clause(page.q, search_cols))
    if status_filter:
        filters.append(InfraDomain.status.in_([s.value for s in status_filter]))
    if expiring_within is not None:
        horizon = date.fromordinal(datetime.utcnow().date().toordinal() + expiring_within)
        filters.append(InfraDomain.expires_on.isnot(None))
        filters.append(InfraDomain.expires_on <= horizon)
        filters.append(InfraDomain.status.notin_([InfraDomainStatus.EXPIRED.value,
                                                  InfraDomainStatus.RETIRED.value]))
    sortable = {"created_at": InfraDomain.created_at, "name": InfraDomain.name,
                "status": InfraDomain.status, "expires_on": InfraDomain.expires_on,
                "registrar": func.lower(InfraDomain.registrar)}
    rank = listing.search_rank(page.q, [InfraDomain.name, InfraDomain.registrar]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=InfraDomain.id, rank=rank)
    query = select(InfraDomain).options(selectinload(InfraDomain.servers)).where(*filters)
    rows = await listing.count_and_page(db, response, query, page, count_from=InfraDomain,
                                        filters=filters, order=order)
    return listing.page([InfraDomainResponse.model_validate(r[0]) for r in rows], page)


@router.post("/domains", response_model=InfraDomainResponse, status_code=status.HTTP_201_CREATED)
async def create_domain(
    data: InfraDomainCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Register a domain (name is normalized to lowercase)."""
    await require_global_permission(Permission.INFRA_CREATE, current_user, db)
    if await _name_taken(db, data.name):
        raise HTTPException(status_code=409, detail=f"Domain {data.name} already exists")
    fields = data.model_dump(exclude={"server_ids"})
    if fields["status"] == _BURNED and not fields.get("burned_on"):
        fields["burned_on"] = datetime.utcnow().date()
    d = InfraDomain(**fields, created_by=current_user.id, updated_by=current_user.id)
    d.servers = await _servers_for(db, data.server_ids or [])
    db.add(d)
    try:
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        if "duplicate key" not in str(e.orig):
            raise
        raise HTTPException(status_code=409, detail=f"Domain {data.name} already exists")
    d = await _load_domain(db, d.id)
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="created_infra_domain",
        resource_type="infra_domain", resource_id=d.id, resource_name=d.name,
        extra_context={"status": d.status},
    )
    await _notify_infra_change()
    return InfraDomainResponse.model_validate(d)


@router.get("/domains/{domain_id}", response_model=InfraDomainResponse)
async def get_domain(
    domain_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One domain with the servers it points at."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    return InfraDomainResponse.model_validate(await _load_domain(db, domain_id))


@router.put("/domains/{domain_id}", response_model=InfraDomainResponse)
async def update_domain(
    domain_id: str,
    data: InfraDomainUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a domain: only the fields sent change. Marking it BURNED
    stamps burned_on (today) unless one is given; changing expires_on
    re-arms the expiry notices."""
    await require_global_permission(Permission.INFRA_EDIT, current_user, db)
    d = await _load_domain(db, domain_id)
    updates = data.model_dump(exclude_unset=True, exclude={"server_ids"})
    if "name" in updates and updates["name"] != d.name and await _name_taken(db, updates["name"], d.id):
        raise HTTPException(status_code=409, detail=f"Domain {updates['name']} already exists")
    if updates.get("status") == _BURNED and d.status != _BURNED and not updates.get("burned_on") and not d.burned_on:
        updates["burned_on"] = datetime.utcnow().date()
    changes = compute_changes_dict(d, updates)
    if "expires_on" in changes:
        d.last_expiry_notice_days = None
    for field, value in updates.items():
        setattr(d, field, value)
    if data.server_ids is not None:
        new_servers = await _servers_for(db, data.server_ids)
        if {s.id for s in new_servers} != {s.id for s in d.servers}:
            changes["servers"] = {"old": sorted(s.name for s in d.servers),
                                  "new": sorted(s.name for s in new_servers)}
        d.servers = new_servers
    d.updated_by = current_user.id
    d.updated_at = datetime.utcnow()
    try:
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        if "duplicate key" not in str(e.orig):
            raise
        raise HTTPException(status_code=409, detail="A domain with that name already exists")
    d = await _load_domain(db, domain_id)
    if changes:
        await create_activity_log(
            db=db, engagement_id=None, user_id=current_user.id, action="updated_infra_domain",
            resource_type="infra_domain", resource_id=d.id, resource_name=d.name,
            details="Changed: " + ", ".join(sorted(changes)),
            extra_context={"changes": _jsonable_changes(changes), "status": d.status},
        )
    await _notify_infra_change()
    return InfraDomainResponse.model_validate(d)


@router.delete("/domains/{domain_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_domain(
    domain_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a domain, its server links and its usage history."""
    await require_global_permission(Permission.INFRA_DELETE, current_user, db)
    d = await _load_domain(db, domain_id)
    name = d.name
    await db.delete(d)
    await db.commit()
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="deleted_infra_domain",
        resource_type="infra_domain", resource_id=domain_id, resource_name=name,
    )
    await _notify_infra_change()


@router.post("/domains/{domain_id}/dns-check", response_model=DnsCheckResponse)
async def dns_check_domain(
    domain_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Resolve the domain's A / AAAA / CNAME records now and compare them
    with the linked servers' IP addresses. Only when an admin has turned the
    DNS check on (Admin → Settings → Infrastructure); stores the result."""
    await require_global_permission(Permission.INFRA_EDIT, current_user, db)
    if not await L.dns_check_enabled(db):
        raise HTTPException(
            status_code=403,
            detail="The domain DNS check is turned off. An admin can enable it under Admin → Settings.",
        )
    d = await _load_domain(db, domain_id)
    result = await L.check_domain_dns(d.name, [s.ip_address for s in d.servers])
    checked_at = datetime.utcnow()
    d.last_dns_check_at = checked_at
    d.last_dns_check_result = {**result, "checked_at": checked_at.isoformat() + "Z"}
    await db.commit()
    await _notify_infra_change()
    return DnsCheckResponse(**result, checked_at=checked_at)


# ── Assignments (engagement usage history) ───────────────────────

def _assignment_query():
    return (
        select(InfraAssignment, Engagement.name, Engagement.client_id, Client.name,
               InfraItem.name, InfraItem.infra_type, InfraDomain.name, InfraDomain.status)
        .join(Engagement, Engagement.id == InfraAssignment.engagement_id)
        .outerjoin(Client, Client.id == Engagement.client_id)
        .outerjoin(InfraItem, InfraItem.id == InfraAssignment.infra_item_id)
        .outerjoin(InfraDomain, InfraDomain.id == InfraAssignment.domain_id)
    )


def _assignment_out(row) -> InfraAssignmentResponse:
    a, eng_name, client_id, client_name, item_name, item_type, dom_name, dom_status = row
    is_server = a.infra_item_id is not None
    today = datetime.utcnow().date()
    return InfraAssignmentResponse(
        id=a.id, infra_item_id=a.infra_item_id, domain_id=a.domain_id,
        kind="server" if is_server else "domain",
        target_name=(item_name if is_server else dom_name) or "",
        target_type=item_type if is_server else dom_status,
        engagement_id=a.engagement_id, engagement_name=eng_name,
        client_id=client_id, client_name=client_name,
        purpose=a.purpose, started_on=a.started_on, ended_on=a.ended_on,
        is_active=a.started_on <= today and (a.ended_on is None or a.ended_on >= today),
        notes=a.notes, created_at=a.created_at, updated_at=a.updated_at, created_by=a.created_by,
    )


async def _visible_assignments(db: AsyncSession, user: User, *where) -> List[InfraAssignmentResponse]:
    """Assignments matching ``where`` on engagements the caller can view,
    newest first."""
    filters = list(where)
    clause = scope_filter(user, InfraAssignment.engagement_id, Permission.ENGAGEMENT_VIEW)
    if clause is not None:
        filters.append(clause)
    rows = (await db.execute(
        _assignment_query().where(*filters)
        .order_by(InfraAssignment.started_on.desc(), InfraAssignment.created_at.desc())
    )).all()
    return [_assignment_out(r) for r in rows]


async def _viewable_engagement(db: AsyncSession, user: User, engagement_id: str) -> Engagement:
    """The engagement, if the caller can view it; 404 otherwise (as linking
    to a record you can't see does, so its existence doesn't show)."""
    eng = await db.get(Engagement, engagement_id)
    if eng is None or not await has_engagement_perm(user, engagement_id, Permission.ENGAGEMENT_VIEW, db):
        raise HTTPException(status_code=404, detail="Engagement not found")
    return eng


async def _domain_warnings(db: AsyncSession, domain: InfraDomain, eng: Engagement) -> list[dict]:
    """Why assigning this domain to this engagement needs a confirm: it's
    burned, or an earlier assignment used it against the same client."""
    warnings = []
    if domain.status == _BURNED or domain.burned_on:
        when = f" on {domain.burned_on.isoformat()}" if domain.burned_on else ""
        reason = f": {domain.burned_reason}" if domain.burned_reason else ""
        warnings.append({"code": "domain_burned", "msg": f"{domain.name} was burned{when}{reason}."})
    if eng.client_id:
        same_client = Engagement.client_id == eng.client_id
    elif eng.client_name:
        same_client = (Engagement.client_id.is_(None)) & (func.lower(Engagement.client_name) == eng.client_name.lower())
    else:
        same_client = None
    if same_client is not None:
        prior = (await db.execute(
            select(func.count(func.distinct(InfraAssignment.engagement_id)))
            .join(Engagement, Engagement.id == InfraAssignment.engagement_id)
            .where(InfraAssignment.domain_id == domain.id, InfraAssignment.engagement_id != eng.id, same_client)
        )).scalar_one()
        if prior:
            warnings.append({
                "code": "domain_used_for_client",
                "msg": f"{domain.name} was already used against this client in {prior} other "
                       f"engagement{'s' if prior != 1 else ''}.",
                "engagement_count": prior,
            })
    return warnings


@router.get("/assignments", response_model=List[InfraAssignmentResponse])
async def list_assignments(
    engagement_id: Optional[str] = Query(None),
    infra_item_id: Optional[str] = Query(None),
    domain_id: Optional[str] = Query(None),
    kind: Optional[Literal["server", "domain"]] = Query(None),
    active: Optional[bool] = Query(None, description="Only current (true) or ended (false) assignments"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Usage history across engagements the caller can view (infra_view)."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    where = []
    if engagement_id:
        where.append(InfraAssignment.engagement_id == engagement_id)
    if infra_item_id:
        where.append(InfraAssignment.infra_item_id == infra_item_id)
    if domain_id:
        where.append(InfraAssignment.domain_id == domain_id)
    if kind == "server":
        where.append(InfraAssignment.infra_item_id.isnot(None))
    elif kind == "domain":
        where.append(InfraAssignment.domain_id.isnot(None))
    if active is not None:
        today = datetime.utcnow().date()
        current = (InfraAssignment.started_on <= today) & or_(
            InfraAssignment.ended_on.is_(None), InfraAssignment.ended_on >= today)
        where.append(current if active else ~current)
    return await _visible_assignments(db, current_user, *where)


@router.get("/items/{infra_item_id}/assignments", response_model=List[InfraAssignmentResponse])
async def server_history(
    infra_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Which engagements used this server, and when."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    if not await db.get(InfraItem, infra_item_id):
        raise HTTPException(status_code=404, detail="Infra item not found")
    return await _visible_assignments(db, current_user, InfraAssignment.infra_item_id == infra_item_id)


@router.get("/domains/{domain_id}/assignments", response_model=List[InfraAssignmentResponse])
async def domain_history(
    domain_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Which engagements used this domain, and when."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    if not await db.get(InfraDomain, domain_id):
        raise HTTPException(status_code=404, detail="Domain not found")
    return await _visible_assignments(db, current_user, InfraAssignment.domain_id == domain_id)


@router.get("/engagements/{engagement_id}", response_model=EngagementInfrastructureResponse)
async def engagement_infrastructure(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The servers and domains assigned to an engagement (infra_view plus
    engagement_view on it)."""
    await require_global_permission(Permission.INFRA_VIEW, current_user, db)
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db,
                                  action="view this engagement")
    if not await db.get(Engagement, engagement_id):
        raise HTTPException(status_code=404, detail="Engagement not found")
    rows = await _visible_assignments(db, current_user, InfraAssignment.engagement_id == engagement_id)
    return EngagementInfrastructureResponse(
        engagement_id=engagement_id,
        servers=[r for r in rows if r.kind == "server"],
        domains=[r for r in rows if r.kind == "domain"],
    )


async def _assignment_by_id(db: AsyncSession, assignment_id: str) -> InfraAssignmentResponse:
    row = (await db.execute(_assignment_query().where(InfraAssignment.id == assignment_id))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return _assignment_out(row)


@router.post("/assignments", response_model=InfraAssignmentResponse, status_code=status.HTTP_201_CREATED)
async def create_assignment(
    data: InfraAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record that an engagement uses a server or domain (infra_edit, and
    engagement_view on the engagement). A burned domain, or one already used
    against the same client, answers 409 ``confirm_required`` with the
    warnings until the request is resent with ``confirm: true``."""
    await require_global_permission(Permission.INFRA_EDIT, current_user, db)
    eng = await _viewable_engagement(db, current_user, data.engagement_id)
    if data.infra_item_id:
        target = await db.get(InfraItem, data.infra_item_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Infra item not found")
        kind = "Server"
    else:
        target = await db.get(InfraDomain, data.domain_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Domain not found")
        kind = "Domain"
        warnings = await _domain_warnings(db, target, eng)
        if warnings and not data.confirm:
            raise HTTPException(status_code=409, detail={
                "code": "confirm_required",
                "msg": " ".join(w["msg"] for w in warnings) + " Resend with confirm to assign it anyway.",
                "warnings": warnings,
            })

    a = InfraAssignment(
        infra_item_id=data.infra_item_id, domain_id=data.domain_id, engagement_id=eng.id,
        purpose=await L.normalize_purpose(data.purpose, db),
        started_on=data.started_on, ended_on=data.ended_on, notes=data.notes,
        created_by=current_user.id, updated_by=current_user.id,
    )
    db.add(a)
    await db.commit()
    # The engagement's activity log is visible to its engagement_view
    # holders, who may lack infra_view: name the kind, not the server/domain.
    await create_activity_log(
        db=db, engagement_id=eng.id, user_id=current_user.id, action="infra_assigned",
        resource_type="infra_assignment", resource_id=a.id, resource_name=f"{kind} assignment",
        details=f"{kind} assigned" + (f" as {a.purpose}" if a.purpose else "")
                + f" from {a.started_on.isoformat()}",
        extra_context={"kind": kind.lower(), "purpose": a.purpose},
    )
    await _notify_infra_change()
    return await _assignment_by_id(db, a.id)


async def _writable_assignment(db: AsyncSession, user: User, assignment_id: str) -> InfraAssignment:
    await require_global_permission(Permission.INFRA_EDIT, user, db)
    a = await db.get(InfraAssignment, assignment_id)
    if a is None or not await has_engagement_perm(user, a.engagement_id, Permission.ENGAGEMENT_VIEW, db):
        raise HTTPException(status_code=404, detail="Assignment not found")
    return a


@router.post("/assignments/{assignment_id}/end", response_model=InfraAssignmentResponse)
async def end_assignment(
    assignment_id: str,
    data: Optional[InfraAssignmentEnd] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the assignment's end date (today unless given)."""
    a = await _writable_assignment(db, current_user, assignment_id)
    ended_on = (data.ended_on if data else None) or datetime.utcnow().date()
    if ended_on < a.started_on:
        raise HTTPException(status_code=400, detail="The end date can't be before the start date")
    a.ended_on = ended_on
    a.updated_by = current_user.id
    a.updated_at = datetime.utcnow()
    kind = "Server" if a.infra_item_id else "Domain"
    await db.commit()
    await create_activity_log(
        db=db, engagement_id=a.engagement_id, user_id=current_user.id, action="ended_infra_assignment",
        resource_type="infra_assignment", resource_id=a.id, resource_name=f"{kind} assignment",
        details=f"{kind} assignment ended on {ended_on.isoformat()}",
    )
    await _notify_infra_change()
    return await _assignment_by_id(db, a.id)


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(
    assignment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove an assignment from the history (a mistaken entry)."""
    a = await _writable_assignment(db, current_user, assignment_id)
    engagement_id = a.engagement_id
    kind = "Server" if a.infra_item_id else "Domain"
    await db.delete(a)
    await db.commit()
    await create_activity_log(
        db=db, engagement_id=engagement_id, user_id=current_user.id, action="deleted_infra_assignment",
        resource_type="infra_assignment", resource_id=assignment_id, resource_name=f"{kind} assignment",
    )
    await _notify_infra_change()
