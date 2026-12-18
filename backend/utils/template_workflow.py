"""Shared workflow guards for the template / testcase-template / runbook
approval routers (GHSA-9cvp-w26m-49j9).

These three resource families share an identical draft → submitted →
published state machine and an identical TOCTOU window on
``POST /{id}/approve``: a creator could submit, watch a reviewer open
the row, then withdraw and substitute the body before the reviewer
clicked approve. The helpers here are imported by all three routers so
the lockdown logic stays in one place.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import HTTPException, status

from models.template_status import TemplateStatus
from models.user import User
from schemas.template_workflow import TemplateApproveRequest
from utils.timeutil import to_naive_utc


logger = logging.getLogger(__name__)


def enforce_approve_workflow(
    obj,
    current_user: User,
    payload: Optional[TemplateApproveRequest],
    resource_label: str,
) -> None:
    """Reject the two TOCTOU paths a reviewer's /approve click is exposed to.

    * Foreign DRAFT is never approvable — the documented self-publish path
      is caller-as-creator only. A reviewer clicking approve on someone
      else's DRAFT means the row was withdrawn out from under them.
    * SUBMITTED → PUBLISHED requires the reviewer to pin the revision they
      read via ``expected_updated_at``. A missing or mismatched value means
      the row mutated between the GET the reviewer read and the approve
      they clicked; refuse with 409 and ask them to re-review.

    Self-DRAFT approve (the documented manage-role self-publish path)
    needs no version pin — there is no second party to race.
    """
    if obj.status == TemplateStatus.DRAFT and obj.created_by != current_user.id:
        logger.warning(
            "Blocked foreign-DRAFT approve on %s %s by user %s",
            resource_label, obj.id, current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot approve another user's draft. The submission must be in SUBMITTED state.",
        )
    if obj.status == TemplateStatus.SUBMITTED:
        expected = payload.expected_updated_at if payload else None
        if expected is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="expected_updated_at is required when approving a submitted item; capture it from the GET response you reviewed.",
            )
        # Normalize both sides to naive UTC — the DB column is naive and the
        # Pydantic-deserialized value may carry tz info from the client.
        current = to_naive_utc(obj.updated_at)
        seen = to_naive_utc(expected)
        if current != seen:
            logger.warning(
                "Blocked stale-revision approve on %s %s by user %s: current=%s reviewer-saw=%s",
                resource_label, obj.id, current_user.id, current, seen,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This submission has been modified since you opened it. Please re-review before approving.",
            )


# ── Library policy and display (docs/configurable-statuses.md §4) ─────────
#
# The workflow itself is fixed (Draft → Submitted → Published, plus
# Archived); admins rename / recolour the statuses and choose, per library,
# whether a submission needs review. Stored in the AuthSetting KV table like
# the peer-review policy, and read per request (two prod workers, no cache).

#: library → (route segment on /templates, list-param prefix, label)
LIBRARIES: dict[str, tuple[str, str, str]] = {
    "finding": ("findings", "ft_", "finding template"),
    "testcase": ("testcases", "tc_", "test case template"),
    "runbook": ("runbooks", "rb_", "runbook"),
}
DISPLAY_KEY = "TEMPLATE_STATUS_DISPLAY"
REVIEW_KEY = "TEMPLATE_REVIEW_REQUIRED_{}"   # .format(library.upper())

TEMPLATE_STATUS_DEFAULTS: dict[str, dict[str, str]] = {
    "DRAFT": {"label": "Draft", "color": "#64748b"},
    "SUBMITTED": {"label": "Submitted", "color": "#eab308"},
    "PUBLISHED": {"label": "Published", "color": "#22c55e"},
    "ARCHIVED": {"label": "Archived", "color": "#94a3b8"},
}


async def template_workflow_settings(db) -> dict:
    """{"statuses": {KEY: {label, color}}, "require_review": {library: bool}}.
    Unset or garbled values fall back to the defaults (review required)."""
    import json
    from sqlalchemy import select
    from models.auth_settings import AuthSetting
    keys = [DISPLAY_KEY] + [REVIEW_KEY.format(lib.upper()) for lib in LIBRARIES]
    rows = {r.key: r.value for r in (await db.execute(
        select(AuthSetting).where(AuthSetting.key.in_(keys)))).scalars().all()}
    statuses = {k: dict(v) for k, v in TEMPLATE_STATUS_DEFAULTS.items()}
    try:
        stored = json.loads(rows.get(DISPLAY_KEY) or "{}")
    except (TypeError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k in statuses and isinstance(v, dict):
                for f in ("label", "color"):
                    if isinstance(v.get(f), str) and v[f]:
                        statuses[k][f] = v[f]
    require = {lib: str(rows.get(REVIEW_KEY.format(lib.upper()), "true")).strip().lower() != "false"
               for lib in LIBRARIES}
    return {"statuses": statuses, "require_review": require}


async def review_required(db, library: str) -> bool:
    return (await template_workflow_settings(db))["require_review"][library]


def library_link(library: str, item_id: str | None = None, status: str | None = None) -> str:
    seg, prefix, _ = LIBRARIES[library]
    if item_id:
        return f"/templates/{seg}/{item_id}/edit"
    return f"/templates?tab={seg}" + (f"&{prefix}status={status}" if status else "")


async def notify_curators(db, library: str, permission, item, actor_id: str) -> None:
    """A submission is waiting: tell the library's curators (everyone holding
    its manage permission), not the submitter."""
    from auth.permissions import users_with_global_permission
    from utils.collaboration import create_notification
    noun = LIBRARIES[library][2]
    name = getattr(item, "title", None) or getattr(item, "name", None) or noun
    for uid in await users_with_global_permission(permission, db):
        await create_notification(
            db=db, user_id=uid, event_type="template_submitted",
            title=f"New {noun} to review: {name}",
            message=f"Submitted for review and waiting in the {noun} queue.",
            link=library_link(library, status="SUBMITTED"), actor_id=actor_id,
        )


async def notify_author(db, library: str, item, actor_id: str, approved: bool, note: str | None = None) -> None:
    """Tell the author their submission was published or sent back."""
    from utils.collaboration import create_notification
    if not getattr(item, "created_by", None):
        return
    noun = LIBRARIES[library][2]
    name = getattr(item, "title", None) or getattr(item, "name", None) or noun
    await create_notification(
        db=db, user_id=item.created_by, event_type="template_reviewed",
        title=f"{noun.capitalize()} {'published' if approved else 'sent back'}: {name}",
        message=None if approved else (f"Reviewer note: {note}" if note else None),
        link=library_link(library) if approved else library_link(library, item.id),
        actor_id=actor_id,
    )


def visible_statuses_clause(model, user_id: str, can_review: bool, status_filter):
    """The WHERE for a library list: published and archived are public,
    drafts are their creator's, submissions are the creator's and the
    reviewers'. Archived items are left out unless asked for by status (they
    stay readable, so records made from them keep working)."""
    from sqlalchemy import and_, or_
    vis = [model.status.in_([TemplateStatus.PUBLISHED, TemplateStatus.ARCHIVED]),
           and_(model.status == TemplateStatus.DRAFT, model.created_by == user_id)]
    vis.append(model.status == TemplateStatus.SUBMITTED if can_review
               else and_(model.status == TemplateStatus.SUBMITTED, model.created_by == user_id))
    clause = or_(*vis)
    if status_filter != TemplateStatus.ARCHIVED:
        clause = and_(clause, model.status != TemplateStatus.ARCHIVED)
    return clause


async def library_item_visible(item, user: User, review_permission, db) -> bool:
    """Whether ``user`` may read one library item (finding / test case
    template, runbook) — the GET gate, also used by the presence socket:
    published and archived items are public, a draft is its creator's, a
    submission its creator's and the reviewers' (``review_permission``
    holders and the auditor)."""
    if item.status in (TemplateStatus.PUBLISHED, TemplateStatus.ARCHIVED):
        return True
    if item.created_by == user.id:
        return True
    if item.status == TemplateStatus.SUBMITTED:
        from auth.permissions import has_global_permission_or_auditor
        return await has_global_permission_or_auditor(user, review_permission, db)
    return False
