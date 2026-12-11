from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from models.loaders import load, options
from utils import listing
from schemas.page import Page
from datetime import datetime

from database import get_db
from models.user import User
from models.note import Note
from models.finding import Finding
from models.testcase import TestCase
from models.asset import Asset
from models.vault import VaultItem
from models.cleanup_artifact import CleanupArtifact
from models.associations import NoteAsset, NoteTestCase, NoteFinding, NoteVaultItem, NoteCleanupArtifact
from utils.link_visibility import hide_unviewable_links
from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm, require_owned_perm
from models.permission import Permission
from utils.collaboration import create_activity_log, broadcast_live
import logging

logger = logging.getLogger(__name__)

from utils.audit_links import log_link_change
from utils.deep_links import resource_link

from schemas.user_ref import user_ref

from utils.link_visibility import linked_record_view

router = APIRouter(tags=["notes"])


# ─── Schemas ───────────────────────────────────────────────────────────

from schemas.note import (
    NoteCreate,
    NoteUpdate,
    LinkedResourceRef,
    LinkedVaultRef,
    LinkedCleanupRef,
    NoteResponse,
    NoteVersionSummary,
    NoteVersionDetail,
    NoteVersionRestored,
)


# ─── Helpers ───────────────────────────────────────────────────────────

def _build_note_response(note, creator=None, editor=None):
    """Build NoteResponse from a Note ORM object with eagerly loaded linked
    resources; ``creator`` / ``editor`` are the User rows (None if deleted)."""
    return NoteResponse(
        id=note.id,
        engagement_id=note.engagement_id,
        parent_id=note.parent_id,
        title=note.title,
        content=note.content,
        **user_ref("created_by", creator, note.created_by),
        **user_ref("updated_by", editor, note.updated_by),
        created_at=note.created_at,
        updated_at=note.updated_at,
        linked_findings=[LinkedResourceRef(id=f.id, title=f.title) for f in (note.findings or [])],
        linked_testcases=[LinkedResourceRef(id=t.id, title=t.title) for t in (note.testcases or [])],
        linked_assets=[LinkedResourceRef(id=a.id, title=a.name) for a in (note.assets or [])],
        linked_vault_items=[LinkedVaultRef(id=v.id, name=v.name, item_type=v.item_type) for v in (note.vault_items or [])],
        linked_cleanup_artifacts=[LinkedCleanupRef(id=c.id, title=c.title, artifact_type=c.artifact_type) for c in (note.cleanup_artifacts or [])],
    )


async def _note_response(db, note):
    from models.user import User as UserModel
    creator = await db.get(UserModel, note.created_by) if note.created_by else None
    editor = await db.get(UserModel, note.updated_by) if note.updated_by else None
    return _build_note_response(note, creator, editor)


# ─── Endpoints ─────────────────────────────────────────────────────────

@router.get("/engagements/{engagement_id}/notes", response_model=Page[NoteResponse])
@hide_unviewable_links(NoteResponse)
async def get_notes(
    engagement_id: str,
    response: Response,
    page: listing.ListParams = Depends(listing.list_params()),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """An engagement's notes, most recently updated first; every one unless
    ``limit`` is given. The total matching is in ``X-Total-Count``. ``q``
    searches title and content, title matches first. Sort by
    ``updated_at`` (default), ``created_at`` or ``title``."""
    await require_engagement_perm(current_user, engagement_id, Permission.NOTE_VIEW, db, action="view notes")

    from sqlalchemy.orm import aliased
    from models.user import User as UserModel
    CreatorUser = aliased(UserModel, name="creator_user")
    EditorUser = aliased(UserModel, name="editor_user")

    filters = [Note.engagement_id == engagement_id]
    if page.q:
        filters.append(listing.search_clause(page.q, [Note.title, Note.content]))
    query = (
        select(Note, CreatorUser, EditorUser)
        .outerjoin(CreatorUser, Note.created_by == CreatorUser.id)
        .outerjoin(EditorUser, Note.updated_by == EditorUser.id)
        .where(*filters)
        .options(*options("NOTE"))
    )
    sortable = {"updated_at": Note.updated_at, "created_at": Note.created_at, "title": func.lower(Note.title)}
    rank = listing.search_rank(page.q, [Note.title, Note.content]) if page.q else None
    order = listing.order_keys(page, sortable, default="updated_at", default_descending=True,
                               pk=Note.id, rank=rank)
    rows = await listing.count_and_page(db, response, query, page, count_from=Note, filters=filters, order=order)

    notes = []
    for note, creator, editor in rows:
        notes.append(_build_note_response(note, creator, editor))

    return listing.page(notes, page)


@router.get("/notes/{note_id}", response_model=NoteResponse)
@hide_unviewable_links(NoteResponse)
async def get_note(
    note_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a single note."""
    result = await db.execute(select(Note).where(Note.id == note_id).options(*options("NOTE")))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    await require_engagement_perm(current_user, note.engagement_id, Permission.NOTE_VIEW, db)

    return await _note_response(db, note)


@router.post("/engagements/{engagement_id}/notes", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
@hide_unviewable_links(NoteResponse)
async def create_note(
    engagement_id: str,
    note_data: NoteCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new note."""
    await require_engagement_perm(current_user, engagement_id, Permission.NOTE_CREATE, db, action="create notes")

    # Validate parent belongs to same engagement if specified
    if note_data.parent_id:
        parent_result = await db.execute(select(Note).where(Note.id == note_data.parent_id))
        parent_note = parent_result.scalar_one_or_none()
        if not parent_note or parent_note.engagement_id != engagement_id:
            raise HTTPException(status_code=400, detail="Parent note not found in this engagement")

    db_note = Note(
        engagement_id=engagement_id,
        title=note_data.title,
        content=note_data.content or "",
        created_by=current_user.id,
        parent_id=note_data.parent_id,
    )
    db.add(db_note)
    await db.commit()
    db_note = await load(db, Note, db_note.id)  # with the response's links

    # Log activity (self-contained, never raises)
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="created_note",
        resource_type="note",
        resource_id=db_note.id,
        resource_name=db_note.title,
        details=f"Created note: {db_note.title}"
    )

    await broadcast_live("engagement", engagement_id, "note_created", current_user, note_id=db_note.id)

    try:
        from utils.collaboration import notify_mentions
        await notify_mentions(
            db=db,
            content=db_note.content or "",
            actor_id=current_user.id,
            title="You were mentioned in a note",
            message=f"{current_user.full_name or current_user.username} mentioned you in note '{db_note.title}'",
            link=resource_link("note", db_note.id, engagement_id),
            engagement_id=engagement_id,
        )
        await db.commit()
    except Exception:
        logger.warning("note mention notifications failed", exc_info=True)
        try:
            await db.rollback()
        except Exception:  # silent: already handling the failure above
            pass

    return _build_note_response(db_note, creator=current_user)


@router.put("/notes/{note_id}", response_model=NoteResponse)
@hide_unviewable_links(NoteResponse)
async def update_note(
    note_id: str,
    note_data: NoteUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a note's title and/or content."""
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    await require_owned_perm(current_user, note.engagement_id, note.created_by,
                             Permission.NOTE_EDIT, Permission.NOTE_EDIT_ANY, db, action="edit this note")

    # Snapshot the pre-edit state so the activity feed can show a field diff
    # (title/content) instead of the whole note. Must run before we mutate.
    from utils.versioning import create_version_snapshot
    # Fields that were sent, as on every other update: null clears a field
    # (content -> empty, parent -> root); the title can't be cleared.
    sent = note_data.model_fields_set
    if "title" in sent and note_data.title is None:
        raise HTTPException(status_code=400, detail="A note needs a title")
    snap_update = {k: getattr(note_data, k) for k in ("title", "content") if k in sent}
    if snap_update:
        await create_version_snapshot(db, note, "note", snap_update, current_user.id)

    if "title" in sent:
        note.title = note_data.title
    if "content" in sent:
        note.content = note_data.content or ""
    if "parent_id" in sent:
        if not note_data.parent_id:
            note.parent_id = None
        else:
            # Validate parent belongs to same engagement and isn't a circular reference
            if note_data.parent_id != note.id:
                parent_result = await db.execute(select(Note).where(Note.id == note_data.parent_id))
                parent_note = parent_result.scalar_one_or_none()
                if parent_note and parent_note.engagement_id == note.engagement_id:
                    # Moving a note under its own descendant would make a cycle
                    # (the tree would never render a root for it).
                    seen = {note.id}
                    ancestor_id = parent_note.parent_id
                    while ancestor_id is not None and ancestor_id not in seen:
                        seen.add(ancestor_id)
                        ancestor_id = (await db.execute(
                            select(Note.parent_id).where(Note.id == ancestor_id)
                        )).scalar_one_or_none()
                    if ancestor_id == note.id:
                        raise HTTPException(status_code=400, detail="A note cannot be moved under one of its own sub-notes")
                    note.parent_id = note_data.parent_id

    note.updated_by = current_user.id
    note.updated_at = datetime.utcnow()

    await db.commit()
    note = await load(db, Note, note.id)  # with the response's links

    # Build specific change details
    change_parts = []
    if "title" in sent:
        change_parts.append(f"title: '{note.title}'")
    if "content" in sent:
        change_parts.append("content")
    change_details = f"Updated note '{note.title}'"
    if change_parts:
        change_details += f" — {', '.join(change_parts)}"

    # Log activity
    await create_activity_log(
        db,
        engagement_id=note.engagement_id,
        user_id=current_user.id,
        action="updated_note",
        resource_type="note",
        resource_id=note.id,
        resource_name=note.title,
        details=change_details
    )

    # Broadcast WebSocket event
    await broadcast_live("engagement", note.engagement_id, "note_updated", current_user, note_id=note.id)

    # Notify mentioned users if content was updated
    if "content" in sent and note_data.content:
        from utils.collaboration import notify_mentions
        await notify_mentions(
            db=db,
            content=note.content or "",
            actor_id=current_user.id,
            title="You were mentioned in a note",
            message=f"{current_user.full_name or current_user.username} mentioned you in note '{note.title}'",
            link=resource_link("note", note.id, note.engagement_id),
            engagement_id=note.engagement_id,
        )
        await db.commit()

    return await _note_response(db, note)


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(
    note_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a note."""
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    await require_owned_perm(current_user, note.engagement_id, note.created_by,
                             Permission.NOTE_DELETE, Permission.NOTE_DELETE_ANY, db, action="delete this note")

    engagement_id = note.engagement_id
    note_title = note.title
    note_id_val = note.id

    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, "note", note.id)
    from utils.versioning import sweep_versions
    await sweep_versions(db, "note", note.id)
    await db.delete(note)
    await db.commit()

    # Log activity
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="deleted_note",
        resource_type="note",
        resource_id=note_id_val,
        resource_name=note_title,
        details=f"Deleted note: {note_title}"
    )

    # Broadcast WebSocket event
    await broadcast_live("engagement", engagement_id, "note_deleted", current_user, note_id=note_id_val)


# ─── Version history ───────────────────────────────────────────────────
#
# Edits snapshot the pre-edit title/content into version_history (the PUT
# above, and the Y.js autosave once per live-editing session). These read
# that history and restore from it. Same gates as the note itself: reading
# needs note_view; a restore is an edit (note_edit on your own note,
# note_edit_any on someone else's).


async def _note_for_view(note_id: str, current_user: User, db: AsyncSession) -> Note:
    """The note, or 404; 403 without note_view (as GET /notes/{id})."""
    note = (await db.execute(select(Note).where(Note.id == note_id))).scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    await require_engagement_perm(current_user, note.engagement_id, Permission.NOTE_VIEW, db)
    return note


def _content_size(snapshot) -> int:
    return len((snapshot or {}).get("content") or "")


async def _assert_no_other_note_editors(note_id: str, user_id: str, tab_id: Optional[str]) -> None:
    """409 while someone else can edit this note live.

    The Y.js server is a relay: it holds no document, so it can't rewrite an
    open room. Every editor's browser holds the document, and the next
    keystroke anywhere autosaves it, which would put the old text straight
    back over the restore. So a restore waits until no other editor is in
    the room. Counted: every socket that can edit (any user, any worker),
    except the restoring tab's own (``tab_id``; that tab closes its editor
    before restoring and reopens it afterwards). Read-only viewers can't
    save, so they don't block; they reopen the note on the broadcast.
    Mirrors utils.collab_fields.assert_no_other_live_editors, which covers
    record fields rather than note rooms (keyed by the bare note id)."""
    from utils.ws_bus import bus

    members = await bus.presence_list("yjs", note_id)
    if members is None:  # no registry: this worker's sockets only
        members = bus.presence_local("yjs", note_id)
    for m in members:
        if not m.get("id") or m.get("can_edit") is False:
            continue
        if m["id"] == user_id and (not tab_id or m.get("tab") == tab_id):
            continue
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Someone else has this note open for editing. Restore once they've closed it "
                   "— otherwise their open editor would save the current text back.",
        )


@router.get("/notes/{note_id}/versions", response_model=list[NoteVersionSummary])
async def get_note_versions(
    note_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A note's saved versions, newest first: who, when, which fields
    changed and the content's size. No content; fetch one version for that."""
    await _note_for_view(note_id, current_user, db)

    from models.version_history import VersionHistory
    from utils.versioning import list_versions
    versions = await list_versions(db, "note", note_id)
    snapshots = dict((await db.execute(
        select(VersionHistory.id, VersionHistory.snapshot)
        .where(VersionHistory.entity_type == "note", VersionHistory.entity_id == note_id)
    )).all())
    return [{**v, "size": _content_size(snapshots.get(v["id"]))} for v in versions]


@router.get("/notes/{note_id}/versions/{version_id}", response_model=NoteVersionDetail)
async def get_note_version(
    note_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One saved version of a note, with its title and content."""
    await _note_for_view(note_id, current_user, db)

    from utils.versioning import get_version
    v = await get_version(db, "note", note_id, version_id)
    snap = v.get("snapshot") or {}
    return {**v, "size": _content_size(snap), "title": snap.get("title"), "content": snap.get("content") or ""}


@router.post("/notes/{note_id}/versions/{version_id}/restore", response_model=NoteVersionRestored)
async def restore_note_version(
    note_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_tab_id: Optional[str] = Header(None, max_length=64),
):
    """Restore a note's title and content to a saved version. Like an edit:
    the current state is snapshotted first (so a restore can be undone by
    restoring again), it's logged, and open views are told. Refused (409)
    while another editor has the note open live; see
    ``_assert_no_other_note_editors``."""
    note = (await db.execute(select(Note).where(Note.id == note_id))).scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    await require_owned_perm(current_user, note.engagement_id, note.created_by,
                             Permission.NOTE_EDIT, Permission.NOTE_EDIT_ANY, db, action="restore a note version")

    from utils.versioning import create_version_snapshot, load_version
    v = await load_version(db, "note", note_id, version_id)
    snap = v.snapshot or {}
    update_data = {}
    if snap.get("title"):  # a note always has a title; keep the current one otherwise
        update_data["title"] = snap["title"]
    if "content" in snap:
        update_data["content"] = snap.get("content") or ""

    await _assert_no_other_note_editors(note.id, current_user.id, x_tab_id)

    await create_version_snapshot(db, note, "note", update_data, current_user.id)
    for field, value in update_data.items():
        setattr(note, field, value)
    note.updated_by = current_user.id
    note.updated_at = datetime.utcnow()
    engagement_id, title = note.engagement_id, note.title
    await db.commit()

    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="restored_version",
        resource_type="note",
        resource_id=note_id,
        resource_name=title,
        details=f"Restored note '{title}' to version {v.version}",
    )

    # ``restored`` tells open notes tabs to reopen the editor: its Y.js
    # document still holds the pre-restore text.
    await broadcast_live("engagement", engagement_id, "note_updated", current_user,
                         note_id=note_id, restored=True)

    return {"restored_version": v.version}


# ─── Note Link/Unlink endpoints ──────────────────────────────────────


async def _get_note_with_perm_check(note_id: str, db: AsyncSession, current_user: User):
    """Load a note and verify the user may edit it: the same rule as PATCH
    (note_edit on your own note, note_edit_any on someone else's; admins and
    team leads bypass, READ_ONLY_ADMIN writes only with an explicit grant).
    Links used to need note_edit alone, whoever wrote the note."""
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    perm = Permission.NOTE_EDIT if note.created_by == current_user.id else Permission.NOTE_EDIT_ANY
    await require_engagement_perm(current_user, note.engagement_id, perm, db, action="change this note's links")

    return note


# ── Findings ──

@router.post("/notes/{note_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_note_to_finding(note_id: str, finding_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a note to a finding. Returns 409 if already linked."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    existing = await db.execute(select(NoteFinding).where(NoteFinding.note_id == note_id, NoteFinding.finding_id == finding_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    finding = (await db.execute(select(Finding).where(Finding.id == finding_id))).scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    if finding.engagement_id != note.engagement_id:
        raise HTTPException(status_code=400, detail="Finding belongs to a different engagement")
    db.add(NoteFinding(note_id=note_id, finding_id=finding_id))
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=True, other_type="finding", other_id=finding_id)


@router.delete("/notes/{note_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_note_from_finding(note_id: str, finding_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a note and a finding."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    result = await db.execute(select(NoteFinding).where(NoteFinding.note_id == note_id, NoteFinding.finding_id == finding_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=False, other_type="finding", other_id=finding_id)


# ── Test Cases ──

@router.post("/notes/{note_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_note_to_testcase(note_id: str, testcase_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a note to a test case. Returns 409 if already linked."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    existing = await db.execute(select(NoteTestCase).where(NoteTestCase.note_id == note_id, NoteTestCase.testcase_id == testcase_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    tc = (await db.execute(select(TestCase).where(TestCase.id == testcase_id))).scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=404, detail="Test case not found")
    if tc.engagement_id != note.engagement_id:
        raise HTTPException(status_code=400, detail="Test case belongs to a different engagement")
    db.add(NoteTestCase(note_id=note_id, testcase_id=testcase_id))
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=True, other_type="testcase", other_id=testcase_id)


@router.delete("/notes/{note_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_note_from_testcase(note_id: str, testcase_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a note and a test case."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    result = await db.execute(select(NoteTestCase).where(NoteTestCase.note_id == note_id, NoteTestCase.testcase_id == testcase_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=False, other_type="testcase", other_id=testcase_id)


# ── Assets ──

@router.post("/notes/{note_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_note_to_asset(note_id: str, asset_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a note to an asset. Returns 409 if already linked."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    existing = await db.execute(select(NoteAsset).where(NoteAsset.note_id == note_id, NoteAsset.asset_id == asset_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    asset = (await db.execute(select(Asset).where(Asset.id == asset_id))).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset.engagement_id != note.engagement_id:
        raise HTTPException(status_code=400, detail="Asset belongs to a different engagement")
    db.add(NoteAsset(note_id=note_id, asset_id=asset_id))
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=True, other_type="asset", other_id=asset_id)


@router.delete("/notes/{note_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_note_from_asset(note_id: str, asset_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a note and an asset."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    result = await db.execute(select(NoteAsset).where(NoteAsset.note_id == note_id, NoteAsset.asset_id == asset_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=False, other_type="asset", other_id=asset_id)


# ── Vault Items ──

@router.post("/notes/{note_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_note_to_vault_item(note_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a note to a vault item. Returns 409 if already linked."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    existing = await db.execute(select(NoteVaultItem).where(NoteVaultItem.note_id == note_id, NoteVaultItem.vault_item_id == vault_item_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    item = (await db.execute(select(VaultItem).where(VaultItem.id == vault_item_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Vault item not found")
    if item.engagement_id != note.engagement_id:
        raise HTTPException(status_code=400, detail="Vault item belongs to a different engagement")
    db.add(NoteVaultItem(note_id=note_id, vault_item_id=vault_item_id))
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=True, other_type="vault_item", other_id=vault_item_id)


@router.delete("/notes/{note_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_note_from_vault_item(note_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a note and a vault item."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    result = await db.execute(select(NoteVaultItem).where(NoteVaultItem.note_id == note_id, NoteVaultItem.vault_item_id == vault_item_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=False, other_type="vault_item", other_id=vault_item_id)


# ── Cleanup Artifacts ──

@router.post("/notes/{note_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_note_to_cleanup_artifact(note_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a note to a cleanup artifact. Returns 409 if already linked."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    existing = await db.execute(select(NoteCleanupArtifact).where(NoteCleanupArtifact.note_id == note_id, NoteCleanupArtifact.cleanup_artifact_id == cleanup_artifact_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    ca = (await db.execute(select(CleanupArtifact).where(CleanupArtifact.id == cleanup_artifact_id))).scalar_one_or_none()
    if not ca:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    if ca.engagement_id != note.engagement_id:
        raise HTTPException(status_code=400, detail="Cleanup artifact belongs to a different engagement")
    db.add(NoteCleanupArtifact(note_id=note_id, cleanup_artifact_id=cleanup_artifact_id))
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=True, other_type="cleanup_artifact", other_id=cleanup_artifact_id)


@router.delete("/notes/{note_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_note_from_cleanup_artifact(note_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a note and a cleanup artifact."""
    note = await _get_note_with_perm_check(note_id, db, current_user)
    result = await db.execute(select(NoteCleanupArtifact).where(NoteCleanupArtifact.note_id == note_id, NoteCleanupArtifact.cleanup_artifact_id == cleanup_artifact_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, note, "note", linked=False, other_type="cleanup_artifact", other_id=cleanup_artifact_id)
