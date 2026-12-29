"""Finding history across a client's engagements (docs/finding-history.md).

- Links: a finding of this engagement is the same issue as (or related to)
  a finding of an earlier engagement of the same client. Listed on the
  finding page with ranked suggestions.
- Review previous findings: the walk-through over the earlier engagements'
  findings that were not closed there. Each gets a link (still open,
  re-found, partially fixed; to an existing finding or a copy made here) or
  a verification (fixed, not tested).

Permissions: seeing a finding's links needs finding_view on its engagement;
the older finding is named only when the caller can open its engagement
(utils/finding_history.viewable_engagement_ids). Writing needs finding_edit
on the newer engagement and finding_view on the older one (an older finding
you can't see is "not found"). Copying the older finding into a new one
needs finding_create; marking it fixed needs the edit permission on the
older finding.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import has_engagement_perm, require_engagement_perm
from database import get_db
from models.engagement import Engagement
from models.finding import Finding, Severity
from models.finding_history import FindingLink, FindingVerification
from models.permission import Permission
from models.user import User
from schemas.finding_history import (
    FindingLinkCreate, FindingLinkResponse, FindingLinksResponse, FindingLinkUpdate, FindingSuggestionsResponse,
    FindingVerificationResponse, PreviousFindingRef, ReviewItemResponse, ReviewLinkedFinding, ReviewListResponse,
    ReviewRecord, ReviewRecordResponse,
)
from utils import finding_history as H
from utils import status_roles
from utils.collaboration import create_activity_log

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/finding-history", tags=["finding-history"])

_SEV_ORDER = case({s: i for i, s in enumerate(Severity)}, value=Finding.severity, else_=5)


def _v(x):
    return getattr(x, "value", x)


async def _finding_with_engagement(db: AsyncSession, finding_id: str) -> tuple[Finding, Engagement]:
    row = (await db.execute(select(Finding, Engagement).join(Engagement, Engagement.id == Finding.engagement_id)
                            .where(Finding.id == finding_id))).first()
    if not row:
        raise HTTPException(status_code=404, detail="Finding not found")
    return row[0], row[1]


async def _engagement(db: AsyncSession, engagement_id: str) -> Engagement:
    eng = await db.get(Engagement, engagement_id)
    if eng is None:
        raise HTTPException(status_code=404, detail="Engagement not found")
    return eng


class _Prev:
    """Older findings (and their engagements) for a batch of rows, with
    what the caller may see of them."""

    def __init__(self, findings: dict, engagements: dict, visible: set, local_engagements: set, statuses):
        self.findings, self.engagements, self.visible = findings, engagements, visible
        self.local_engagements, self.statuses = local_engagements, statuses

    @classmethod
    async def load(cls, db: AsyncSession, user, rows, newer: Engagement) -> "_Prev":
        ids = {r.previous_finding_id for r in rows if r.previous_finding_id}
        findings, engagements = {}, {}
        if ids:
            for f, e in (await db.execute(select(Finding, Engagement).join(Engagement, Engagement.id == Finding.engagement_id)
                                          .where(Finding.id.in_(list(ids))))).all():
                findings[f.id], engagements[e.id] = f, e
        # Snapshot-only rows: their engagement may still be on this server.
        snap_engs = {r.prev_engagement_id for r in rows if not r.previous_finding_id and r.prev_engagement_id}
        snap_engs -= set(engagements)
        if snap_engs:
            for e in (await db.execute(select(Engagement).where(Engagement.id.in_(list(snap_engs))))).scalars().all():
                engagements[e.id] = e
        visible = await H.viewable_engagement_ids(db, user, engagements.values(), newer.client_id)
        return cls(findings, engagements, visible, set(engagements), await status_roles.finding_statuses(db))

    def ref(self, row) -> PreviousFindingRef:
        f = self.findings.get(row.previous_finding_id) if row.previous_finding_id else None
        if f is not None:
            e = self.engagements[f.engagement_id]
            if e.id not in self.visible:
                return PreviousFindingRef(visible=False)
            return PreviousFindingRef(
                visible=True, finding_id=f.id, title=f.title, report_number=H.ref_of(f, e),
                severity=str(_v(f.severity)), status=_v(f.status), status_label=self.statuses.label(_v(f.status)),
                engagement_id=e.id, engagement_name=e.name, engagement_start=H.engagement_start(e))
        # Snapshot only: the older finding is gone. Its engagement, when it
        # is still on this server, keeps its visibility rule.
        eid = row.prev_engagement_id
        if eid and eid in self.local_engagements and eid not in self.visible:
            return PreviousFindingRef(visible=False, snapshot_only=True)
        return PreviousFindingRef(
            visible=True, snapshot_only=True, title=row.prev_title, report_number=row.prev_report_number,
            severity=row.prev_severity, engagement_id=eid if eid in self.local_engagements else None,
            engagement_name=row.prev_engagement_name, engagement_start=row.prev_engagement_date)


def _link_response(link: FindingLink, prev: _Prev) -> FindingLinkResponse:
    rel = _v(link.relation)
    ref = prev.ref(link)
    # The line as reports print it; to someone who can't open the older
    # engagement, without its number, name or date.
    line = (H.report_line(rel, link.prev_report_number, link.prev_engagement_name, link.prev_engagement_date)
            if ref.visible else H.report_line(rel, None, None, None))
    return FindingLinkResponse(
        id=link.id, finding_id=link.finding_id, relation=rel, relation_label=H.RELATION_LABELS[rel],
        note=link.note, previous=ref, report_line=line,
        created_at=link.created_at, created_by=link.created_by)


def _verification_response(v: FindingVerification, prev: _Prev) -> FindingVerificationResponse:
    out = _v(v.outcome)
    return FindingVerificationResponse(
        id=v.id, engagement_id=v.engagement_id, outcome=out, outcome_label=H.OUTCOME_LABELS[out], note=v.note,
        marked_fixed=bool(v.marked_fixed), previous=prev.ref(v), created_at=v.created_at, created_by=v.created_by)


async def _older_visible(db: AsyncSession, user, previous_finding_id: str, newer: Engagement) -> tuple[Finding, Engagement]:
    """The older finding, if the caller may see it; else 404 (so an id can't
    probe engagements the caller can't open)."""
    row = (await db.execute(select(Finding, Engagement).join(Engagement, Engagement.id == Finding.engagement_id)
                            .where(Finding.id == previous_finding_id))).first()
    if not row or row[1].id not in await H.viewable_engagement_ids(db, user, [row[1]], newer.client_id):
        raise HTTPException(status_code=404, detail="Previous finding not found")
    return row[0], row[1]


async def _check_rules(db: AsyncSession, newer: Engagement, older: Engagement) -> None:
    try:
        await H.check_pair(db, newer, older)
    except H.HistoryRuleError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


async def _log(db, *, engagement_id, user, action, finding_id, finding_title, details, resource_type="finding"):
    await create_activity_log(db, engagement_id=engagement_id, user_id=user.id, action=action,
                              resource_type=resource_type, resource_id=finding_id, resource_name=finding_title,
                              details=details)


# Activity entries are read by every member of the engagement they're
# written to, who may not be able to open the other engagement. So, like the
# report line, an entry names the other side only by its permanent report
# number, never its title or its engagement's name.
_EARLIER = "an earlier engagement"


_VERBS = {
    # action: (on the newer finding, on the older one)
    "linked_previous_finding": ("Linked to", "Linked from"),
    "updated_finding_link": ("Updated the link to", "Updated the link from"),
    "unlinked_previous_finding": ("Unlinked from", "Unlinked from"),
}


async def _log_link_change(db, user, action: str, newer_f: Finding, newer_e: Engagement, snap: dict,
                           older_id: Optional[str]):
    """On both engagements. ``snap``: relation and the older finding's
    snapshot. The older engagement's entry names nothing of the newer one
    (its members may not be able to open it)."""
    rel = H.RELATION_LABELS[snap["relation"]].lower()
    ref = snap.get("prev_report_number") or "a finding"
    to_newer, to_older = _VERBS[action]
    await _log(db, engagement_id=newer_e.id, user=user, action=action, finding_id=newer_f.id,
               finding_title=newer_f.title, details=f"{to_newer} {ref} in {_EARLIER} ({rel})")
    if older_id:
        older = await db.get(Finding, older_id)
        if older is not None and older.engagement_id != newer_e.id:
            await _log(db, engagement_id=older.engagement_id, user=user, action=action, finding_id=older.id,
                       finding_title=older.title, details=f"{to_older} a finding of a later engagement ({rel})")


def _snap(link: FindingLink) -> dict:
    return {"relation": _v(link.relation), "prev_report_number": link.prev_report_number,
            "prev_title": link.prev_title, "prev_engagement_name": link.prev_engagement_name}


# ── links on a finding ─────────────────────────────────────────────────────

@router.get("/findings/{finding_id}/links", response_model=FindingLinksResponse)
async def list_finding_links(
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The earlier findings this finding is linked to (at most
    MAX_LINKS_PER_FINDING). An older finding the caller can't open shows
    as not visible, with nothing that names it."""
    finding, eng = await _finding_with_engagement(db, finding_id)
    await require_engagement_perm(current_user, eng.id, Permission.FINDING_VIEW, db, action="view findings")
    links = (await db.execute(select(FindingLink).where(FindingLink.finding_id == finding_id)
                              .order_by(FindingLink.prev_engagement_date.desc().nullslast(), FindingLink.created_at,
                                        FindingLink.id).limit(H.MAX_LINKS_PER_FINDING))).scalars().all()
    prev = await _Prev.load(db, current_user, links, eng)
    return FindingLinksResponse(
        items=[_link_response(link, prev) for link in links], total=len(links), has_client=bool(eng.client_id),
        can_edit=await has_engagement_perm(current_user, eng.id, Permission.FINDING_EDIT, db))


@router.get("/findings/{finding_id}/suggestions", response_model=FindingSuggestionsResponse)
async def finding_suggestions(
    finding_id: str,
    limit: int = Query(8, ge=1, le=H.MAX_SUGGESTIONS),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Findings of the client's earlier engagements that look like this
    one, best first: same source template, same or similar title, shared
    affected assets. Already linked ones are left out."""
    finding, eng = await _finding_with_engagement(db, finding_id)
    await require_engagement_perm(current_user, eng.id, Permission.FINDING_VIEW, db, action="view findings")
    if not eng.client_id:
        return FindingSuggestionsResponse(items=[])
    linked = (await db.execute(select(FindingLink.previous_finding_id)
                               .where(FindingLink.finding_id == finding_id))).scalars().all()
    items = await H.suggest(db, current_user, eng, title=finding.title, template_id=finding.source_template_id,
                            asset_keys=await H.asset_keys_of(db, finding_id), exclude_ids=[i for i in linked if i],
                            limit=limit)
    return FindingSuggestionsResponse(items=items)


@router.get("/findings/{finding_id}/search", response_model=FindingSuggestionsResponse)
async def search_earlier_findings(
    finding_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(10, ge=1, le=H.MAX_SUGGESTIONS),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manual linking: findings of the client's earlier engagements whose
    title (or report number, "F04") matches ``q``. Already linked ones are
    left out."""
    finding, eng = await _finding_with_engagement(db, finding_id)
    await require_engagement_perm(current_user, eng.id, Permission.FINDING_VIEW, db, action="view findings")
    if not eng.client_id:
        return FindingSuggestionsResponse(items=[])
    linked = (await db.execute(select(FindingLink.previous_finding_id)
                               .where(FindingLink.finding_id == finding_id))).scalars().all()
    return FindingSuggestionsResponse(items=await H.search(db, current_user, eng, q,
                                                           exclude_ids=[i for i in linked if i], limit=limit))


@router.get("/engagements/{engagement_id}/suggestions", response_model=FindingSuggestionsResponse)
async def draft_suggestions(
    engagement_id: str,
    title: str = Query("", max_length=500),
    template_id: Optional[str] = Query(None, max_length=64),
    asset_ids: list[str] = Query(default_factory=list, max_length=100),
    limit: int = Query(3, ge=1, le=10),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The create-finding hint: earlier findings that look like the one
    being written ("This looks like F04 from the Q2 test")."""
    from models.asset import Asset
    from utils.asset_identity import host_key
    eng = await _engagement(db, engagement_id)
    await require_engagement_perm(current_user, eng.id, Permission.FINDING_CREATE, db, action="create findings")
    if not eng.client_id or not (title.strip() or template_id or asset_ids):
        return FindingSuggestionsResponse(items=[])
    keys = []
    if asset_ids:
        keys = [host_key(i) for i in (await db.execute(
            select(Asset.identifier).where(Asset.id.in_(asset_ids), Asset.engagement_id == eng.id))).scalars().all() if i]
    items = await H.suggest(db, current_user, eng, title=title, template_id=template_id, asset_keys=keys,
                            limit=limit)
    return FindingSuggestionsResponse(items=items)


async def _no_verification(db: AsyncSession, engagement_id: str, previous_finding_id: str) -> None:
    v = (await db.execute(select(FindingVerification.outcome).where(
        FindingVerification.engagement_id == engagement_id,
        FindingVerification.previous_finding_id == previous_finding_id))).scalar_one_or_none()
    if v is not None:
        raise HTTPException(status_code=409, detail=(
            f"This earlier finding is recorded as {H.OUTCOME_LABELS[_v(v)].lower()} in this engagement's review "
            f"of previous findings. Undo that first."))


async def _create_link(db: AsyncSession, user, newer_f: Finding, newer_e: Engagement, older_f: Finding,
                       older_e: Engagement, relation: str, note: Optional[str]) -> FindingLink:
    """Checks (rules, duplicates, the cap, an existing verification) and
    adds the link; the caller commits."""
    await _check_rules(db, newer_e, older_e)
    if (await db.execute(select(FindingLink.id).where(FindingLink.finding_id == newer_f.id,
                                                      FindingLink.previous_finding_id == older_f.id))).first():
        raise HTTPException(status_code=409, detail="These findings are already linked.")
    n = (await db.execute(select(func.count(FindingLink.id)).where(FindingLink.finding_id == newer_f.id))).scalar()
    if n >= H.MAX_LINKS_PER_FINDING:
        raise HTTPException(status_code=400, detail=f"A finding can be linked to at most {H.MAX_LINKS_PER_FINDING} earlier findings.")
    if relation != "RELATED":
        await _no_verification(db, newer_e.id, older_f.id)
    link = FindingLink(finding_id=newer_f.id, previous_finding_id=older_f.id, relation=relation,
                       note=(note or "").strip() or None, created_by=user.id, updated_by=user.id,
                       **H.snapshot(older_f, older_e))
    db.add(link)
    await db.flush()
    return link


@router.post("/links", response_model=FindingLinkResponse, status_code=status.HTTP_201_CREATED)
async def create_finding_link(
    payload: FindingLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a finding to the same (or a related) finding of an earlier
    engagement of the same client."""
    newer_f, newer_e = await _finding_with_engagement(db, payload.finding_id)
    await require_engagement_perm(current_user, newer_e.id, Permission.FINDING_EDIT, db,
                                  action="link findings to earlier engagements")
    older_f, older_e = await _older_visible(db, current_user, payload.previous_finding_id, newer_e)
    link = await _create_link(db, current_user, newer_f, newer_e, older_f, older_e, payload.relation, payload.note)
    await db.commit()
    await _log_link_change(db, current_user, "linked_previous_finding", newer_f, newer_e, _snap(link), older_f.id)
    prev = await _Prev.load(db, current_user, [link], newer_e)
    return _link_response(link, prev)


async def _link_for_edit(db: AsyncSession, user, link_id: str) -> tuple[FindingLink, Finding, Engagement]:
    link = await db.get(FindingLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Link not found")
    newer_f, newer_e = await _finding_with_engagement(db, link.finding_id)
    if not await has_engagement_perm(user, newer_e.id, Permission.FINDING_VIEW, db):
        raise HTTPException(status_code=404, detail="Link not found")
    await require_engagement_perm(user, newer_e.id, Permission.FINDING_EDIT, db,
                                  action="change links to earlier engagements")
    return link, newer_f, newer_e


@router.put("/links/{link_id}", response_model=FindingLinkResponse)
async def update_finding_link(
    link_id: str,
    payload: FindingLinkUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change a link's relation or note. The snapshot of the older finding
    is kept as it was (what reports print doesn't move)."""
    link, newer_f, newer_e = await _link_for_edit(db, current_user, link_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("relation") and data["relation"] != "RELATED" and _v(link.relation) == "RELATED" \
            and link.previous_finding_id:
        await _no_verification(db, newer_e.id, link.previous_finding_id)
    if data.get("relation"):
        link.relation = data["relation"]
    if "note" in data:
        link.note = (data["note"] or "").strip() or None
    link.updated_by = current_user.id
    await db.commit()
    await _log_link_change(db, current_user, "updated_finding_link", newer_f, newer_e, _snap(link),
                           link.previous_finding_id)
    prev = await _Prev.load(db, current_user, [link], newer_e)
    return _link_response(link, prev)


@router.delete("/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_finding_link(
    link_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a link. Reports stop printing its line."""
    link, newer_f, newer_e = await _link_for_edit(db, current_user, link_id)
    older_id = link.previous_finding_id
    snap = _snap(link)
    await db.delete(link)
    await db.commit()
    await _log_link_change(db, current_user, "unlinked_previous_finding", newer_f, newer_e, snap, older_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── review previous findings (the walk-through) ────────────────────────────

async def _review_items(db: AsyncSession, user, eng: Engagement, previous_ids: Optional[list] = None,
                        limit: Optional[int] = None) -> tuple[list[ReviewItemResponse], int, int, int, int]:
    """(items, total, reviewed, unreviewed, hidden engagements). The
    findings of the client's earlier engagements the caller can open that
    were not closed there, plus any this engagement already recorded
    something about (closed since, or closed by the review itself).
    ``previous_ids``: just these (one item after a write)."""
    statuses = await status_roles.finding_statuses(db)
    earlier = await H.earlier_engagements(db, eng)
    visible = await H.viewable_engagement_ids(db, user, earlier, eng.client_id)
    hidden = len(earlier) - len(visible)
    if not visible:
        return [], 0, 0, 0, hidden
    vis_ids = list(visible)
    eng_by_id = {e.id: e for e in earlier}

    links = (await db.execute(
        select(FindingLink, Finding.title, Finding.engagement_id)
        .join(Finding, Finding.id == FindingLink.finding_id)
        .where(Finding.engagement_id == eng.id, FindingLink.previous_finding_id.is_not(None))
        .order_by(FindingLink.created_at, FindingLink.id))).all()
    verifs = (await db.execute(select(FindingVerification).where(
        FindingVerification.engagement_id == eng.id,
        FindingVerification.previous_finding_id.is_not(None)))).scalars().all()
    recorded = {lk.previous_finding_id for lk, *_ in links if _v(lk.relation) != "RELATED"}
    recorded |= {v.previous_finding_id for v in verifs}

    closed = sorted(set(statuses.resolved) | set(statuses.excluded))
    cond = Finding.status.not_in(closed) if closed else True
    if recorded:
        cond = or_(cond, Finding.id.in_(list(recorded)))
    base = select(Finding).where(Finding.engagement_id.in_(vis_ids), cond)
    if previous_ids is not None:
        base = base.where(Finding.id.in_(previous_ids))
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar() or 0
    reviewed_n = (await db.execute(select(func.count()).select_from(
        base.where(Finding.id.in_(list(recorded))).subquery()))).scalar() if recorded else 0
    started = func.coalesce(Engagement.start_date, Engagement.created_at)
    q = (base.join(Engagement, Engagement.id == Finding.engagement_id)
         .order_by(started.desc(), Engagement.id, _SEV_ORDER, Finding.created_at, Finding.id))
    if limit is not None:
        q = q.limit(limit)
    findings = (await db.execute(q)).scalars().all()

    prev = _Prev({f.id: f for f in findings}, {**eng_by_id}, visible, set(eng_by_id), statuses)
    by_prev_links: dict = {}
    for lk, title, _e in links:
        by_prev_links.setdefault(lk.previous_finding_id, []).append((lk, title))
    by_prev_verif = {v.previous_finding_id: v for v in verifs}
    items = []
    for f in findings:
        lks = by_prev_links.get(f.id, [])
        ver = by_prev_verif.get(f.id)
        stub = SimpleNamespace(previous_finding_id=f.id)
        state = "verified" if ver else ("linked" if any(_v(lk.relation) != "RELATED" for lk, _t in lks)
                                         else "unreviewed")
        items.append(ReviewItemResponse(
            previous=prev.ref(stub), state=state,
            links=[ReviewLinkedFinding(link_id=lk.id, finding_id=lk.finding_id, title=t, relation=_v(lk.relation),
                                       relation_label=H.RELATION_LABELS[_v(lk.relation)]) for lk, t in lks],
            verification=_verification_response(ver, prev) if ver else None))
    return items, total, reviewed_n, total - reviewed_n, hidden


REVIEW_MAX = 200


@router.get("/engagements/{engagement_id}/review", response_model=ReviewListResponse)
async def review_previous_findings(
    engagement_id: str,
    limit: int = Query(REVIEW_MAX, ge=1, le=REVIEW_MAX),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The walk-through: every finding of the client's earlier engagements
    (that the caller can open) that was not closed there, newest engagement
    first, most severe first, with what this engagement recorded about it.
    The first ``limit`` (at most 200); ``total`` counts them all."""
    eng = await _engagement(db, engagement_id)
    await require_engagement_perm(current_user, eng.id, Permission.FINDING_VIEW, db, action="view findings")
    can_edit = await has_engagement_perm(current_user, eng.id, Permission.FINDING_EDIT, db)
    can_create = await has_engagement_perm(current_user, eng.id, Permission.FINDING_CREATE, db)
    if not eng.client_id:
        return ReviewListResponse(items=[], total=0, reviewed=0, unreviewed=0, hidden_engagements=0,
                                  has_client=False, can_edit=can_edit, can_create=can_create)
    items, total, reviewed, unreviewed, hidden = await _review_items(db, current_user, eng, limit=limit)
    return ReviewListResponse(items=items, total=total, reviewed=reviewed, unreviewed=unreviewed,
                              hidden_engagements=hidden, has_client=True, can_edit=can_edit, can_create=can_create)


_COPIED = ("title", "description", "severity", "impact", "mitigations", "fix_verification", "references",
           "category", "classification_level", "classification_suffix")


async def _copy_finding(db: AsyncSession, user, older: Finding, eng: Engagement) -> Finding:
    """A new finding here from the older one, as from a template: its
    write-up and severity, never its evidence, assets or status."""
    from utils.record_lifecycle import set_finding_status
    from utils.template_revisions import current_revision_number
    template_id = older.source_template_id
    new = Finding(engagement_id=eng.id, created_by=user.id, updated_by=user.id,
                  source_template_id=template_id,
                  source_template_revision=await current_revision_number(db, "finding", template_id),
                  **{k: getattr(older, k) for k in _COPIED})
    if not (new.description or "").strip():
        new.description = new.title
    statuses = await status_roles.finding_statuses(db)
    set_finding_status(new, statuses.initial, statuses, is_new=True)
    db.add(new)
    await db.flush()
    return new


async def _mark_previous_fixed(db: AsyncSession, user, older: Finding, eng: Engagement) -> None:
    """Move the older finding to its fixed status, as a status change on it
    (the edit permission on the older finding, the status rules, a version
    snapshot). The caller commits and logs."""
    from auth.permissions import has_global_permission
    from auth.rbac import require_owned_perm
    from routers.findings import _assert_status_change_allowed
    from utils.record_lifecycle import set_finding_status
    from utils.versioning import create_version_snapshot
    await require_owned_perm(user, older.engagement_id, older.created_by, Permission.FINDING_EDIT,
                             Permission.FINDING_EDIT_ANY, db, action="mark the earlier finding fixed")
    statuses = await status_roles.finding_statuses(db)
    target = statuses.fixed_key
    if not target:
        raise HTTPException(status_code=400, detail="No finding status is configured as fixed.")
    if older.status == target:
        return
    can_override = await has_global_permission(user, Permission.OVERRIDE_ENGAGEMENT_WORKFLOW, db)
    await _assert_status_change_allowed(db, older, target, is_admin=can_override,
                                        is_owner=older.created_by == user.id, user_id=user.id, statuses=statuses)
    await create_version_snapshot(db, older, "finding", {"status": target}, user.id)
    set_finding_status(older, target, statuses)
    older.updated_by = user.id


@router.post("/engagements/{engagement_id}/review", response_model=ReviewRecordResponse)
async def record_review(
    engagement_id: str,
    payload: ReviewRecord,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record what happened to an earlier finding: still open / re-found /
    partially fixed (link an existing finding here, or copy the older one
    into a new finding and link it), fixed or not tested (a verification;
    with ``mark_previous_fixed`` the older finding also moves to its fixed
    status, noting where it was verified)."""
    eng = await _engagement(db, engagement_id)
    await require_engagement_perm(current_user, eng.id, Permission.FINDING_EDIT, db,
                                  action="review previous findings")
    older_f, older_e = await _older_visible(db, current_user, payload.previous_finding_id, eng)
    await _check_rules(db, eng, older_e)
    outcome = payload.outcome
    created_id = None
    logs: list = []

    if outcome in ("FIXED", "NOT_TESTED"):
        linked = (await db.execute(select(FindingLink.id).join(Finding, Finding.id == FindingLink.finding_id).where(
            Finding.engagement_id == eng.id, FindingLink.previous_finding_id == older_f.id,
            FindingLink.relation != "RELATED"))).first()
        if linked:
            raise HTTPException(status_code=409, detail="This earlier finding is linked to a finding of this "
                                                        "engagement. Unlink it first.")
        if payload.mark_previous_fixed and outcome != "FIXED":
            raise HTTPException(status_code=400, detail="Only a fixed finding can be marked fixed.")
        ver = (await db.execute(select(FindingVerification).where(
            FindingVerification.engagement_id == eng.id,
            FindingVerification.previous_finding_id == older_f.id))).scalar_one_or_none()
        if ver is None:
            ver = FindingVerification(engagement_id=eng.id, previous_finding_id=older_f.id,
                                      created_by=current_user.id, **H.snapshot(older_f, older_e))
            db.add(ver)
        ver.outcome = outcome
        ver.note = (payload.note or "").strip() or None
        ver.updated_by = current_user.id
        if payload.mark_previous_fixed:
            await _mark_previous_fixed(db, current_user, older_f, eng)
            ver.marked_fixed = True
        label = H.OUTCOME_LABELS[outcome].lower()
        ref = H.ref_of(older_f, older_e) or "a finding"
        # The entry's resource is this engagement: the older finding is
        # one its members may not be able to open.
        logs.append(dict(engagement_id=eng.id, action="recorded_previous_finding", finding_id=eng.id,
                         finding_title=eng.name, resource_type="engagement",
                         details=f"Reviewed {ref} of {_EARLIER}: {label}"))
        if payload.mark_previous_fixed:
            logs.append(dict(engagement_id=older_e.id, action="updated_finding", finding_id=older_f.id,
                             finding_title=older_f.title, details="Verified fixed in a later engagement"))
        else:
            logs.append(dict(engagement_id=older_e.id, action="recorded_previous_finding", finding_id=older_f.id,
                             finding_title=older_f.title, details=f"Reviewed in a later engagement: {label}"))
    else:
        if payload.create_finding == bool(payload.finding_id):
            raise HTTPException(status_code=400, detail="Give either an existing finding to link or create_finding.")
        if payload.create_finding:
            await require_engagement_perm(current_user, eng.id, Permission.FINDING_CREATE, db,
                                          action="create findings")
            newer = await _copy_finding(db, current_user, older_f, eng)
            created_id = newer.id
        else:
            newer = await db.get(Finding, payload.finding_id)
            if newer is None or newer.engagement_id != eng.id:
                raise HTTPException(status_code=404, detail="Finding not found in this engagement")
        link = await _create_link(db, current_user, newer, eng, older_f, older_e, outcome, payload.note)
        rel = H.RELATION_LABELS[outcome].lower()
        ref = link.prev_report_number or "a finding"
        if created_id:
            logs.append(dict(engagement_id=eng.id, action="created_finding", finding_id=newer.id,
                             finding_title=newer.title, details=f"Created finding from {ref} of {_EARLIER}"))
        logs.append(dict(engagement_id=eng.id, action="linked_previous_finding", finding_id=newer.id,
                         finding_title=newer.title, details=f"Linked to {ref} in {_EARLIER} ({rel})"))
        logs.append(dict(engagement_id=older_e.id, action="linked_previous_finding", finding_id=older_f.id,
                         finding_title=older_f.title, details=f"Linked from a finding of a later engagement ({rel})"))
    await db.commit()
    for entry in logs:
        await _log(db, user=current_user, **entry)
    items, *_ = await _review_items(db, current_user, eng, previous_ids=[older_f.id])
    if not items:  # closed and no longer recorded: shouldn't happen right after a write
        raise HTTPException(status_code=404, detail="Previous finding not found")
    return ReviewRecordResponse(item=items[0], created_finding_id=created_id)


@router.delete("/verifications/{verification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_verification(
    verification_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Undo a Fixed / Not tested record. A finding marked fixed with it
    keeps its status (change it on the finding)."""
    ver = await db.get(FindingVerification, verification_id)
    if ver is None or not await has_engagement_perm(current_user, ver.engagement_id, Permission.FINDING_VIEW, db):
        raise HTTPException(status_code=404, detail="Verification not found")
    await require_engagement_perm(current_user, ver.engagement_id, Permission.FINDING_EDIT, db,
                                  action="review previous findings")
    eng_id = ver.engagement_id
    ref = ver.prev_report_number or "a finding"
    eng = await db.get(Engagement, eng_id)
    await db.delete(ver)
    await db.commit()
    await _log(db, engagement_id=eng_id, user=current_user, action="removed_previous_finding_review",
               finding_id=eng_id, finding_title=eng.name if eng else None, resource_type="engagement",
               details=f"Undid the review of {ref} of {_EARLIER}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
