"""Template revision history and diff, "where used", and "changed since".

Routes hang off each library's own URL (``/finding-templates/{template_id}/
revisions``, ``/runbooks/{runbook_id}/revisions``, ...) and the records made
from a template (``/findings/{finding_id}/template-drift``); they live here
so the three library routers stay about the workflow.

Permissions: a template's revisions and usage are read by whoever may see
the template (the library's own visibility rule: published / archived to
everyone, drafts to their author, submissions to the curators). "Where
used" lists only records in engagements where the caller holds the
record's view permission (auth.rbac.scope_filter), and its total counts
the same rows. "Changed since" needs the record's view permission.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm, scope_filter
from database import get_db
from models.permission import Permission
from models.template_revision import TemplateRevision
from models.user import User
from schemas.page import Page
from schemas.template_history import (
    TemplateDrift, TemplateRevisionDiff, TemplateRevisionSummary, TemplateUseRecord,
)
from utils import listing, template_revisions as R
from utils.list_scope import engagement_refs

findings_templates = APIRouter(prefix="/finding-templates", tags=["finding-templates"])
testcase_templates = APIRouter(prefix="/testcase-templates", tags=["testcase-templates"])
runbooks = APIRouter(prefix="/runbooks", tags=["runbooks"])
findings = APIRouter(prefix="/findings", tags=["findings"])
testcases = APIRouter(prefix="/testcases", tags=["testcases"])


# ── template visibility ───────────────────────────────────────────────────

async def _visible(kind: str, template_id: str, db: AsyncSession, user: User):
    """The template if the caller may see it, else 404 (the library's rule)."""
    if kind == "finding":
        from routers.templates import _get_visible_template
        return await _get_visible_template(template_id, db, user)
    if kind == "testcase":
        from routers.testcase_templates import _get_visible_template
        return await _get_visible_template(template_id, db, user)
    from models.runbook import Runbook
    from routers.runbooks import _is_visible
    runbook = await db.get(Runbook, template_id)
    if runbook is None or not await _is_visible(runbook, user, db):
        raise HTTPException(status_code=404, detail="Runbook not found")
    return runbook


# ── revisions ─────────────────────────────────────────────────────────────

async def _revisions(kind, template_id, response, page, db, user):
    await _visible(kind, template_id, db, user)
    base = select(TemplateRevision).where(
        TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    listing.set_total(response, total, page)
    order = listing.order_keys(page, {"revision": TemplateRevision.revision}, default="revision",
                               default_descending=True, pk=TemplateRevision.id)
    q = base.order_by(*order).offset(page.skip)
    if page.limit is not None:
        q = q.limit(page.limit)
    return listing.page((await db.execute(q)).scalars().all(), page)


async def _revision(db, kind, template_id, number: int) -> TemplateRevision:
    row = (await db.execute(select(TemplateRevision).where(
        TemplateRevision.template_type == kind, TemplateRevision.template_id == template_id,
        TemplateRevision.revision == number))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Revision {number} not found")
    return row


async def _diff(kind, template_id, from_revision, to_revision, db, user):
    await _visible(kind, template_id, db, user)
    if to_revision is None:
        latest = await R.latest_revision(db, kind, template_id)
        if latest is None:
            raise HTTPException(status_code=404, detail="This template has no revisions yet")
        to_row = latest
    else:
        to_row = await _revision(db, kind, template_id, to_revision)
    if from_revision is None:
        from_number = to_row.revision - 1
        from_row = await _revision(db, kind, template_id, from_number) if from_number >= 1 else None
    else:
        from_row = await _revision(db, kind, template_id, from_revision)
    return {
        "template_id": template_id,
        "from_revision": from_row,
        "to_revision": to_row,
        "changes": R.diff(kind, from_row.snapshot if from_row else None, to_row.snapshot),
    }


_FROM = Query(None, ge=1, description="Older revision (default: the one before `to_revision`).")
_TO = Query(None, ge=1, description="Newer revision (default: the latest).")


@findings_templates.get("/{template_id}/revisions", response_model=Page[TemplateRevisionSummary])
async def finding_template_revisions(
    template_id: str, response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """A finding template's published versions with who / when. Newest
    first by default (sort_by=revision)."""
    return await _revisions("finding", template_id, response, page, db, current_user)


@findings_templates.get("/{template_id}/revisions/diff", response_model=TemplateRevisionDiff)
async def finding_template_revision_diff(
    template_id: str, from_revision: Optional[int] = _FROM, to_revision: Optional[int] = _TO,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Field-level diff between two revisions of a finding template."""
    return await _diff("finding", template_id, from_revision, to_revision, db, current_user)


@testcase_templates.get("/{template_id}/revisions", response_model=Page[TemplateRevisionSummary])
async def testcase_template_revisions(
    template_id: str, response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """A test case template's published versions with who / when. Newest
    first by default (sort_by=revision)."""
    return await _revisions("testcase", template_id, response, page, db, current_user)


@testcase_templates.get("/{template_id}/revisions/diff", response_model=TemplateRevisionDiff)
async def testcase_template_revision_diff(
    template_id: str, from_revision: Optional[int] = _FROM, to_revision: Optional[int] = _TO,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Field-level diff between two revisions of a test case template."""
    return await _diff("testcase", template_id, from_revision, to_revision, db, current_user)


@runbooks.get("/{runbook_id}/revisions", response_model=Page[TemplateRevisionSummary])
async def runbook_revisions(
    runbook_id: str, response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """A runbook's published versions with who / when. Newest first by
    default (sort_by=revision)."""
    return await _revisions("runbook", runbook_id, response, page, db, current_user)


@runbooks.get("/{runbook_id}/revisions/diff", response_model=TemplateRevisionDiff)
async def runbook_revision_diff(
    runbook_id: str, from_revision: Optional[int] = _FROM, to_revision: Optional[int] = _TO,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Field-level diff between two revisions of a runbook (its items as an
    indented outline of test case titles)."""
    return await _diff("runbook", runbook_id, from_revision, to_revision, db, current_user)


# ── where used ────────────────────────────────────────────────────────────

async def _usage(kind, template_id, response, page, db, user):
    template = await _visible(kind, template_id, db, user)
    if kind == "finding":
        from models.finding import Finding as M
        cols = (M.severity, M.status)
        perm = Permission.FINDING_VIEW
    else:
        from models.testcase import TestCase as M
        cols = (M.detection_result,)
        perm = Permission.TESTCASE_VIEW
    filters = [M.source_template_id == template.id]
    if (clause := scope_filter(user, M.engagement_id, perm)) is not None:
        filters.append(clause)
    if page.q:
        filters.append(listing.search_clause(page.q, [M.title]))
    order = listing.order_keys(page, {"created_at": M.created_at, "title": func.lower(M.title)},
                               default="created_at", default_descending=True, pk=M.id)
    query = select(M.id, M.title, M.engagement_id, M.created_at, M.created_by,
                   M.source_template_revision, *cols).where(*filters)
    rows = await listing.count_and_page(db, response, query, page, count_from=M, filters=filters, order=order)
    refs = await engagement_refs(db, [r.engagement_id for r in rows])
    items = []
    for r in rows:
        ref = refs.get(r.engagement_id, {})
        items.append({
            "kind": kind, "id": r.id, "title": r.title, "engagement_id": r.engagement_id,
            "engagement_name": ref.get("engagement_name"), "client_id": ref.get("client_id"),
            "client_name": ref.get("client_name"),
            "severity": (r.severity.value if hasattr(r.severity, "value") else r.severity) if kind == "finding" else None,
            "status": r.status if kind == "finding" else r.detection_result,
            "created_at": r.created_at, "created_by": r.created_by,
            "source_template_revision": r.source_template_revision,
        })
    return listing.page(items, page)


@findings_templates.get("/{template_id}/usage", response_model=Page[TemplateUseRecord])
async def finding_template_usage(
    template_id: str, response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Where used: the findings made from this template, in engagements where
    the caller holds finding_view (the total counts the same rows). Newest
    first; sort_by created_at | title; q searches titles."""
    return await _usage("finding", template_id, response, page, db, current_user)


@testcase_templates.get("/{template_id}/usage", response_model=Page[TemplateUseRecord])
async def testcase_template_usage(
    template_id: str, response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Where used: the test cases made from this template (picker or runbook
    apply), in engagements where the caller holds testcase_view (the total
    counts the same rows). Newest first; sort_by created_at | title."""
    return await _usage("testcase", template_id, response, page, db, current_user)


@runbooks.get("/{runbook_id}/usage", response_model=Page[TemplateUseRecord])
async def runbook_usage(
    runbook_id: str, response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Where used: the test cases created by applying this runbook
    (source_runbook_id), in engagements where the caller holds testcase_view
    (the total counts the same rows). Grouped by engagement by default
    (sort_by=engagement: engagement name, newest first inside each);
    sort_by created_at | title; q searches titles. ``source_template_revision``
    is the runbook revision that was current when the test case was made
    (derived from the revision timestamps: test cases don't store it)."""
    from models.engagement import Engagement
    from models.testcase import TestCase as M
    runbook = await _visible("runbook", runbook_id, db, current_user)
    filters = [M.source_runbook_id == runbook.id]
    if (clause := scope_filter(current_user, M.engagement_id, Permission.TESTCASE_VIEW)) is not None:
        filters.append(clause)
    if page.q:
        filters.append(listing.search_clause(page.q, [M.title]))
    order = listing.order_keys(
        page, {"engagement": func.lower(Engagement.name), "created_at": M.created_at,
               "title": func.lower(M.title)},
        default="engagement", default_descending=False, pk=M.id)
    if (page.sort_by or "engagement") == "engagement":
        # Each engagement's rows together, newest first inside it.
        order = order[:-1] + [M.engagement_id, M.created_at.desc()] + order[-1:]
    query = (select(M.id, M.title, M.engagement_id, M.created_at, M.created_by, M.detection_result)
             .outerjoin(Engagement, Engagement.id == M.engagement_id).where(*filters))
    rows = await listing.count_and_page(db, response, query, page, count_from=M, filters=filters, order=order)
    refs = await engagement_refs(db, [r.engagement_id for r in rows])
    # The revision current at each row's creation: the latest written by then.
    revisions = (await db.execute(
        select(TemplateRevision.revision, TemplateRevision.created_at)
        .where(TemplateRevision.template_type == "runbook", TemplateRevision.template_id == runbook.id)
        .order_by(TemplateRevision.revision)
    )).all()

    def revision_at(when):
        found = None
        for number, at in revisions:
            if at is not None and when is not None and at <= when:
                found = number
        return found

    items = []
    for r in rows:
        ref = refs.get(r.engagement_id, {})
        items.append({
            "kind": "testcase", "id": r.id, "title": r.title, "engagement_id": r.engagement_id,
            "engagement_name": ref.get("engagement_name"), "client_id": ref.get("client_id"),
            "client_name": ref.get("client_name"), "severity": None, "status": r.detection_result,
            "created_at": r.created_at, "created_by": r.created_by,
            "source_template_revision": revision_at(r.created_at),
        })
    return listing.page(items, page)


# ── changed since ─────────────────────────────────────────────────────────

async def _drift(kind, record, db, user) -> dict:
    out = await R.drift(db, kind, record)
    if not record.source_template_id:
        return {**out, "visible": False}
    try:
        template = await _visible(kind, record.source_template_id, db, user)
    except HTTPException:
        # Unpublished to someone else's draft: say nothing about it.
        return {"template_id": record.source_template_id, "visible": False}
    # The template's internal operator notes, read live (never copied onto
    # the record), so an edit reaches every record already made from it.
    return {**out, "visible": True, "template_title": template.title, "template_status": template.status,
            "internal_notes": template.internal_notes or None}


@findings.get("/{finding_id}/template-drift", response_model=TemplateDrift)
async def finding_template_drift(
    finding_id: str,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Whether the finding template this finding was made from has changed
    since (its revision then vs now), with the changed fields."""
    from models.finding import Finding
    finding = await db.get(Finding, finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    await require_engagement_perm(current_user, finding.engagement_id, Permission.FINDING_VIEW, db,
                                  action="view findings")
    return await _drift("finding", finding, db, current_user)


@testcases.get("/{testcase_id}/template-drift", response_model=TemplateDrift)
async def testcase_template_drift(
    testcase_id: str,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Whether the test case template this test case was made from has
    changed since (its revision then vs now), with the changed fields."""
    from models.testcase import TestCase
    testcase = await db.get(TestCase, testcase_id)
    if testcase is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    await require_engagement_perm(current_user, testcase.engagement_id, Permission.TESTCASE_VIEW, db,
                                  action="view test cases")
    return await _drift("testcase", testcase, db, current_user)


router = APIRouter()
for _r in (findings_templates, testcase_templates, runbooks, findings, testcases):
    router.include_router(_r)
