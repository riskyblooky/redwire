"""Template-library import / export (docs/template-import-export.md).

POST /template-transfer/export          → the portable JSON document
POST /template-transfer/import/preview  → what an import would do, per item
POST /template-transfer/import          → apply it, in one transaction

Permissions (never the role name):
- every route needs ``template_view`` (the Templates page);
- export contains only what the caller can already read in the library
  (published / archived, their own drafts and submissions, and submissions
  when they review that library); a runbook's test case they can't read is
  exported from the runbook's approved (frozen) copy, or left out;
- import creates rows as the caller's DRAFTs, like the create endpoints;
  ``publish`` (created rows go straight to PUBLISHED) needs what publishing
  needs: the library's manage permission, or review switched off for it;
- ``replace`` follows each row's edit rules: one's own draft, or a published
  row with the library's manage permission. Submitted and archived rows are
  never replaced. Existing rows are matched only among those the caller can
  read, so a name match never reveals someone else's draft.

The uploaded document is untrusted: the body is read with a byte cap and a
nesting-depth check before validation, the schema forbids unknown keys and
caps every string and list, and no id from the file is used.
"""

from __future__ import annotations

import enum
import json
import logging
import os
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth.dependencies import get_current_user, require_global_perm
from auth.permissions import has_global_permission, has_global_permission_or_auditor
from auth.rbac import permission_denied
from database import get_db
from models.finding_template import FindingTemplate
from models.permission import Permission
from models.runbook import Runbook, RunbookItem
from models.template_status import TemplateStatus
from models.testcase_template import TestCaseTemplate
from models.user import User
from schemas._field_limits import TITLE
from schemas.template_transfer import (
    EXPORT_KIND, FORMAT_VERSION, MAX_EXPORT_WARNINGS, MAX_RUNBOOK_DEPTH, MAX_TRANSFER_RUNBOOK_NODES,
    MAX_TRANSFER_RUNBOOKS, MAX_TRANSFER_TEMPLATES,
    FindingTemplateTransfer, RunbookTransfer, TemplateExportRequest, TemplateExportResponse,
    TemplateImportApply, TemplateImportPreviewResponse, TemplateImportResultResponse,
    TemplateTransferDocument, TestCaseTemplateTransfer, normalize_name,
)
from utils import listing, template_revisions
from utils.collaboration import create_activity_log
from utils.template_workflow import review_required, visible_statuses_clause

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/template-transfer", tags=["template-transfer"],
    dependencies=[Depends(require_global_perm(Permission.TEMPLATE_VIEW))],
)

#: Largest import body accepted (bytes).
TEMPLATE_IMPORT_MAX_BYTES = int(os.getenv("TEMPLATE_IMPORT_MAX_BYTES", str(16 * 1024 * 1024)))
# Raw JSON nesting allowed before validation: the runbook tree (two levels
# per item: the node and its children list) plus the document envelope.
_MAX_JSON_DEPTH = 2 * MAX_RUNBOOK_DEPTH + 8

# Columns copied as-is. Finding templates also carry ``default_tags`` (tag
# names in the file, finding tag ids in the row). ``internal_notes`` (the
# operator notes) travel too: the file is for the team, not a client; the
# key is left out when empty, so such a document still imports into an
# instance that predates it (the format refuses unknown keys).
FINDING_FIELDS = ("title", "category", "description", "impact", "mitigations", "fix_verification", "references",
                  "internal_notes",
                  "attack_technique_ids",
                  "default_severity", "default_cvss_score", "default_cvss_vector", "default_score_model",
                  "default_score_inputs")
TESTCASE_FIELDS = ("title", "category", "description", "steps", "expected_result", "internal_notes",
                   "attack_technique_ids")
RUNBOOK_FIELDS = ("name", "description", "runbook_type")

# library → (model, name column, manage permission, compared / exported fields)
_LIBS = {
    "finding": (FindingTemplate, "title", Permission.MANAGE_FINDING_TEMPLATES, FINDING_FIELDS + ("default_tags",)),
    "testcase": (TestCaseTemplate, "title", Permission.MANAGE_TESTCASE_TEMPLATES, TESTCASE_FIELDS),
    "runbook": (Runbook, "name", Permission.RUNBOOK_EDIT, RUNBOOK_FIELDS),
}
_PRECEDENCE = {TemplateStatus.PUBLISHED: 0, TemplateStatus.DRAFT: 1, TemplateStatus.SUBMITTED: 2, TemplateStatus.ARCHIVED: 3}


# ── Body reading ──────────────────────────────────────────────────────────

def _json_depth(value) -> int:
    deepest, stack = 0, [(value, 1)]
    while stack:
        v, d = stack.pop()
        if isinstance(v, (dict, list)):
            deepest = max(deepest, d)
            if deepest > _MAX_JSON_DEPTH:
                return deepest
            stack.extend((c, d + 1) for c in (v.values() if isinstance(v, dict) else v))
    return deepest


#: document array → (item model, name key, label)
_ARRAYS = {
    "finding_templates": (FindingTemplateTransfer, "title", "finding template", MAX_TRANSFER_TEMPLATES),
    "testcase_templates": (TestCaseTemplateTransfer, "title", "test case template", MAX_TRANSFER_TEMPLATES),
    "runbooks": (RunbookTransfer, "name", "runbook", MAX_TRANSFER_RUNBOOKS),
}


def _screen_entries(doc) -> list[str]:
    """Drop the entries of a document that can't be imported, so one bad
    entry doesn't refuse the whole file: an entry failing its own
    validation (a missing or over-long field, an unknown key, a runbook
    nested too deep) or repeating an earlier entry's name. Each is reported
    in the returned warnings, and the preview shows them before anything is
    written. The envelope (kind, version, type, array sizes, total runbook
    steps) is still all-or-nothing. Mutates ``doc`` in place."""
    warnings: list[str] = []
    if not isinstance(doc, dict):
        return warnings
    for key, (model, name_key, label, cap) in _ARRAYS.items():
        entries = doc.get(key)
        if not isinstance(entries, list) or len(entries) > cap:
            continue  # the validator refuses it as a whole
        kept, seen = [], set()
        for i, entry in enumerate(entries):
            raw_name = entry.get(name_key) if isinstance(entry, dict) else None
            shown = raw_name.strip()[:120] if isinstance(raw_name, str) and raw_name.strip() else f"#{i + 1}"
            try:
                model.model_validate(entry)
            except ValidationError as e:
                err = e.errors(include_url=False, include_context=False)[0]
                where = ".".join(str(p) for p in err.get("loc", ()) if p != "__root__")
                warnings.append(f"Skipped {label} '{shown}': {(where + ': ') if where else ''}{err.get('msg', 'invalid')}")
                continue
            k = normalize_name(raw_name)
            if k in seen:
                warnings.append(f"Skipped {label} '{shown}': the file already has one with that name.")
                continue
            seen.add(k)
            kept.append(entry)
        doc[key] = kept
    return warnings


async def _read_body(request: Request, model) -> tuple:
    """The request body as ``model``, and the warnings about entries left
    out (see _screen_entries): capped in bytes and nesting depth before it
    reaches the validator (a 422 lists what's wrong, like any other body)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > TEMPLATE_IMPORT_MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"Import file is too large (max {TEMPLATE_IMPORT_MAX_BYTES // (1024 * 1024)} MB).")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > TEMPLATE_IMPORT_MAX_BYTES:
            raise HTTPException(status_code=413, detail=f"Import file is too large (max {TEMPLATE_IMPORT_MAX_BYTES // (1024 * 1024)} MB).")
    try:
        data = json.loads(bytes(body))
    except (ValueError, RecursionError):
        raise HTTPException(status_code=400, detail="The import file is not valid JSON.")
    if _json_depth(data) > _MAX_JSON_DEPTH:
        raise HTTPException(status_code=400, detail="The import file is nested too deeply.")
    if isinstance(data, dict):
        warnings = _screen_entries(data.get("document") if model is TemplateImportApply else data)
    else:
        warnings = []
    try:
        return model.model_validate(data), warnings
    except ValidationError as e:
        raise RequestValidationError(e.errors(include_url=False, include_context=False))


# ── Shared helpers ────────────────────────────────────────────────────────

def _norm_value(v):
    if isinstance(v, enum.Enum):
        v = v.value
    if isinstance(v, list):
        return sorted(dict.fromkeys(str(x) for x in v))
    if v is None or v == {}:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return v


def _show(v) -> Optional[str]:
    if isinstance(v, enum.Enum):
        return v.value
    if isinstance(v, list):
        return "\n".join(str(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, sort_keys=True)
    return None if v is None else str(v)


def _diff(existing, incoming: dict, fields) -> dict:
    """{field: {old, new}} for the content fields that differ (None and ""
    are the same; technique ids compare as a set). The name is the match
    key, so only a case / spacing change shows for it."""
    out = {}
    for f in fields:
        old = getattr(existing, f, None) if not isinstance(existing, dict) else existing.get(f)
        new = incoming.get(f)
        if _norm_value(old) != _norm_value(new):
            out[f] = {"old": _show(old), "new": _show(new)}
    return out


async def _can_manage(user: User, lib: str, db) -> bool:
    return await has_global_permission(user, _LIBS[lib][2], db)


async def _can_publish(user: User, lib: str, db) -> bool:
    """Publishing directly: the library's curators, or anyone when the
    library doesn't require review (their own submit publishes)."""
    return await _can_manage(user, lib, db) or not await review_required(db, lib)


def _can_replace(row, user: User, manage: bool) -> bool:
    if row.status == TemplateStatus.DRAFT:
        return row.created_by == user.id or manage
    if row.status == TemplateStatus.PUBLISHED:
        return manage
    return False  # SUBMITTED is locked, ARCHIVED is read-only


async def _existing_by_name(db, lib: str, names, user: User, *, options=()) -> dict:
    """normalized name → the rows with that name the caller can read
    (archived included), best first: published, draft, submitted, archived."""
    model, name_attr, perm, _ = _LIBS[lib]
    keys = {normalize_name(n) for n in names}
    if not keys:
        return {}
    col = getattr(model, name_attr)
    can_review = await has_global_permission_or_auditor(user, perm, db)
    q = (select(model)
         .where(visible_statuses_clause(model, user.id, can_review, TemplateStatus.ARCHIVED))
         .where(func.lower(func.trim(col)).in_(keys)))
    for o in options:
        q = q.options(o)
    out: dict = {}
    for row in (await db.execute(q)).scalars().all():
        k = normalize_name(getattr(row, name_attr))
        if k in keys:
            out.setdefault(k, []).append(row)
    for rows in out.values():
        rows.sort(key=lambda r: (_PRECEDENCE.get(r.status, 9), r.created_at or datetime.min, r.id))
    return out


def _walk(nodes, parent=None):
    """(node, parent node) pairs, pre-order, children by sort_order then position."""
    for n in sorted(nodes, key=lambda x: x.sort_order):  # stable: position breaks ties
        yield n, parent
        yield from _walk(n.children, n)


def _outline(nodes, depth=0) -> list[str]:
    lines = []
    for n in sorted(nodes, key=lambda x: x.sort_order):
        lines.append("  " * depth + n.template_title.strip())
        lines += _outline(n.children, depth + 1)
    return lines


def _existing_outline(runbook: Runbook) -> list[str]:
    children: dict = {}
    for it in runbook.items:
        children.setdefault(it.parent_id, []).append(it)
    ids = {it.id for it in runbook.items}
    lines: list[str] = []

    def walk(parent, depth):
        for it in sorted(children.get(parent, []), key=lambda x: x.sort_order):
            title = it.template.title if it.template is not None else (it.frozen_title or "(missing template)")
            lines.append("  " * depth + title.strip())
            walk(it.id, depth + 1)
    walk(None, 0)
    # Items whose parent is gone sit at the root.
    for it in runbook.items:
        if it.parent_id and it.parent_id not in ids:
            lines.append((it.template.title if it.template is not None else (it.frozen_title or "")).strip())
    return lines


async def _linkable_testcases(db, titles, user: User) -> dict:
    """normalized title → the test case template a runbook item may link to
    (runbooks.py's _ensure_template_visible: published, the caller's own,
    or anything for runbook curators), among those the caller can read."""
    rows = await _existing_by_name(db, "testcase", titles, user)
    curator = await has_global_permission(user, Permission.RUNBOOK_EDIT, db)
    out = {}
    for k, candidates in rows.items():
        for r in candidates:
            if r.status == TemplateStatus.PUBLISHED or r.created_by == user.id or curator:
                out[k] = r
                break
    return out


def _libs_written(doc: TemplateTransferDocument) -> list[str]:
    return ["runbook", "testcase"] if doc.type == "runbook" else [doc.type]


# ── Export ────────────────────────────────────────────────────────────────

def _check_count(n: int, cap: int, noun: str):
    if n > cap:
        raise HTTPException(status_code=400, detail=f"That's {n} {noun}; one export holds at most {cap}. Narrow the filter or select fewer.")


async def _export_query(lib: str, body: TemplateExportRequest, user: User, db):
    model, name_attr, perm, _ = _LIBS[lib]
    can_review = await has_global_permission_or_auditor(user, perm, db)
    # A selection may include archived rows (picked from the archived view);
    # visibility still applies to every id.
    status_filter = TemplateStatus.ARCHIVED if body.ids else body.status
    q = select(model).where(visible_statuses_clause(model, user.id, can_review, status_filter))
    if body.ids:
        q = q.where(model.id.in_(body.ids))
    else:
        if body.status:
            q = q.where(model.status == body.status)
        if body.mine:
            q = q.where(model.created_by == user.id)
        if body.unused or body.stale:
            from models.finding import Finding
            from models.testcase import TestCase
            link = {"finding": Finding.source_template_id, "testcase": TestCase.source_template_id,
                    "runbook": TestCase.source_runbook_id}[lib]
            q = q.where(*template_revisions.library_filters(model, link, body.unused, body.stale))
        if lib == "runbook":
            if body.runbook_type:
                q = q.where(Runbook.runbook_type == body.runbook_type)
            if body.q and body.q.strip():
                q = q.where(listing.search_clause(body.q.strip(), [Runbook.name, Runbook.runbook_type, Runbook.description]))
        else:
            if body.category:
                q = q.where(model.category.in_(body.category))
            if body.q and body.q.strip():
                q = q.where(listing.search_clause(body.q.strip(), [model.title, model.category, model.description]))
    return q.order_by(func.lower(getattr(model, name_attr)), model.id)


async def _finding_tags(db) -> dict[str, str]:
    """Finding tag id → name (the vocabulary default_tags travels in)."""
    from models.finding import Tag
    return dict((await db.execute(select(Tag.id, Tag.name).where(Tag.entity_type == "finding"))).all())


def _fields(row, fields, tag_names: Optional[dict] = None) -> dict:
    """A row's portable content: ``fields`` as stored, technique ids as a
    list, a finding template's default tags as names."""
    out = {f: getattr(row, f) for f in fields if f != "default_tags"}
    if "attack_technique_ids" in out:
        out["attack_technique_ids"] = list(out["attack_technique_ids"] or [])
    if "default_tags" in fields:
        out["default_tags"] = [tag_names[t] for t in (row.default_tag_ids or []) if t in (tag_names or {})]
    return out


async def _to_columns(db, lib: str, d: dict, row, warnings: list, tags: Optional[dict] = None) -> dict:
    """A document item as column values. Finding templates: tag names map
    to this instance's finding tags (unknown ones are dropped, with a
    warning) and score inputs are evaluated server-side, as on a save.
    ``tags``: the finding tag map (_finding_tags), read once per import."""
    data = {f: d[f] for f in _LIBS[lib][3] if f != "default_tags"}
    if lib != "finding":
        return data
    names = d.get("default_tags") or []
    if names:
        by_name = {n.strip().lower(): i for i, n in (tags if tags is not None else await _finding_tags(db)).items()}
        data["default_tag_ids"] = list(dict.fromkeys(by_name[n.strip().lower()] for n in names if n.strip().lower() in by_name))
        unknown = [n for n in names if n.strip().lower() not in by_name]
        if unknown:
            warnings.append(f"'{d['title']}': unknown finding tags left out: {', '.join(unknown[:10])}")
    else:
        data["default_tag_ids"] = []
    if data.get("default_score_inputs"):
        # The tag ids came from the tag map above (existing finding tags), so
        # only the scoring half of the save path's normalisation runs.
        from routers.templates import _normalize_defaults
        tag_ids = data.pop("default_tag_ids")
        await _normalize_defaults(data, row, db)
        data["default_tag_ids"] = tag_ids
    return data


def _unique_name(name: str, used: set, what: str, warnings: list) -> str:
    """``name``, or ``name (2)``, ``(3)``... when another exported row
    already has it: names are the import's match key and must be unique in
    a document (two library rows may share a title)."""
    if normalize_name(name) and normalize_name(name) not in used:
        used.add(normalize_name(name))
        return name  # as stored: a case / spacing difference shows in the import's diff
    base = (name or "").strip() or "Untitled"
    cand, n = base, 2
    while normalize_name(cand) in used:
        suffix = f" ({n})"
        cand = base[:TITLE - len(suffix)] + suffix
        n += 1
    used.add(normalize_name(cand))
    if cand != base:
        warnings.append(f"Two {what}s are named '{base}'; one is exported as '{cand}' (on import it doesn't "
                        "match a row named like the original).")
    return cand


def _portable_testcase(d: dict, warnings: list) -> dict:
    """A test case template's content as the import accepts it: the import
    (and the editor) need a category, so an empty one exports as General."""
    if not (d.get("category") or "").strip():
        warnings.append(f"Test case template '{d['title']}' has no category; it is exported as 'General'.")
        d["category"] = "General"
    return d


def _ordered(rows, name_attr: str):
    """Export order: by name, and among rows sharing a name the one an
    import would match first (published, draft, submitted, archived) keeps
    the plain name."""
    return sorted(rows, key=lambda r: (normalize_name(getattr(r, name_attr)), _PRECEDENCE.get(r.status, 9),
                                       r.created_at or datetime.min, r.id))


@router.post("/export", response_model=TemplateExportResponse)
async def export_templates(
    body: TemplateExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export finding templates, test case templates or runbooks as a
    portable JSON document: the selected ``ids``, or else the library's
    current filtered list (``q`` / ``category`` / ``runbook_type`` /
    ``status`` / ``mine``). Only rows the caller can read are included; a
    runbook export carries the test case templates its items use.

    The file always imports: rows sharing a name are exported as
    ``name (2)``..., a test case without a category as ``General``, and
    runbook steps nested deeper than the format allows move up to its
    deepest level. Each such change is listed in ``export_warnings`` (the
    key is left out when there are none; an import ignores it)."""
    lib = body.type
    rows = (await db.execute(
        (await _export_query(lib, body, current_user, db)).options(
            *( [selectinload(Runbook.items).selectinload(RunbookItem.template)] if lib == "runbook" else []))
    )).scalars().all()
    rows = _ordered(rows, _LIBS[lib][1])
    warnings: list[str] = []
    doc = {"kind": EXPORT_KIND, "version": FORMAT_VERSION, "type": lib, "exported_at": datetime.utcnow(),
           "finding_templates": [], "testcase_templates": [], "runbooks": []}

    if lib == "finding":
        _check_count(len(rows), MAX_TRANSFER_TEMPLATES, "finding templates")
        tags = await _finding_tags(db)
        used: set = set()
        for r in rows:
            d = _fields(r, _LIBS["finding"][3], tags)
            d["title"] = _unique_name(d["title"], used, "finding template", warnings)
            doc["finding_templates"].append(d)
    elif lib == "testcase":
        _check_count(len(rows), MAX_TRANSFER_TEMPLATES, "test case templates")
        used = set()
        for r in rows:
            d = _fields(r, TESTCASE_FIELDS)
            d["title"] = _unique_name(d["title"], used, "test case template", warnings)
            doc["testcase_templates"].append(_portable_testcase(d, warnings))
    else:
        _check_count(len(rows), MAX_TRANSFER_RUNBOOKS, "runbooks")
        tc_review = await has_global_permission_or_auditor(current_user, Permission.MANAGE_TESTCASE_TEMPLATES, db)

        def readable(t: TestCaseTemplate) -> bool:
            return (t.status in (TemplateStatus.PUBLISHED, TemplateStatus.ARCHIVED)
                    or t.created_by == current_user.id
                    or (t.status == TemplateStatus.SUBMITTED and tc_review))

        # Keyed by the template (or, for an approved copy, the template and
        # the copy's content), never by title: two templates sharing a
        # title are two entries, the second exported as "title (2)".
        testcases: dict = {}
        tc_used: set = set()
        rb_used: set = set()
        nodes_total = 0
        for rb in rows:
            children: dict = {}
            for it in rb.items:
                children.setdefault(it.parent_id, []).append(it)
            rb_name = _unique_name(rb.name, rb_used, "runbook", warnings)
            flattened = False

            def node_def(it) -> Optional[tuple]:
                t = it.template
                if t is not None and readable(t):
                    return ("template", t.id), _fields(t, TESTCASE_FIELDS)
                if rb.status == TemplateStatus.PUBLISHED and it.frozen_at is not None and it.frozen_title:
                    # The approved copy is what this runbook applies, and
                    # anyone who can read the runbook can apply it.
                    d = {"title": it.frozen_title, "category": it.frozen_category or "General",
                         "description": it.frozen_description or "", "steps": it.frozen_steps,
                         "expected_result": it.frozen_expected_result, "attack_technique_ids": []}
                    return ("frozen", it.template_id, json.dumps(d, sort_keys=True, default=str)), d
                return None

            def title_for(key, d) -> str:
                if key not in testcases:
                    d = dict(d)
                    d["title"] = _unique_name(d["title"], tc_used, "test case template", warnings)
                    testcases[key] = _portable_testcase(d, warnings)
                return testcases[key]["title"]

            def build(parent_id, depth) -> list[dict]:
                nonlocal flattened
                out = []
                for it in sorted(children.get(parent_id, []), key=lambda x: x.sort_order):
                    found = node_def(it)
                    if found is None:
                        # Unreadable and not frozen: leave the step out, keep its children.
                        out += build(it.id, depth)
                        continue
                    node = {"template_title": title_for(*found), "sort_order": 0, "children": []}
                    out.append(node)
                    if depth < MAX_RUNBOOK_DEPTH:
                        node["children"] = build(it.id, depth + 1)
                    else:
                        # The format's deepest level: what nests below it
                        # follows as siblings, in order.
                        below = build(it.id, depth)
                        if below:
                            flattened = True
                        out += below
                for i, n in enumerate(out):
                    n["sort_order"] = i
                return out

            items = build(None, 1)
            if flattened:
                warnings.append(f"Runbook '{rb_name}' nests steps more than {MAX_RUNBOOK_DEPTH} levels deep; "
                                f"the deeper steps are exported at level {MAX_RUNBOOK_DEPTH}.")
            nodes_total += sum(1 for _ in _walk_dicts(items))
            doc["runbooks"].append({"name": rb_name, "description": rb.description,
                                    "runbook_type": rb.runbook_type, "items": items})
        _check_count(len(testcases), MAX_TRANSFER_TEMPLATES, "test case templates")
        _check_count(nodes_total, MAX_TRANSFER_RUNBOOK_NODES, "runbook steps")
        doc["testcase_templates"] = list(testcases.values())
    if warnings:
        doc["export_warnings"] = warnings[:MAX_EXPORT_WARNINGS]
    return doc


def _walk_dicts(nodes):
    for n in nodes:
        yield n
        yield from _walk_dicts(n["children"])


# ── Import: preview ───────────────────────────────────────────────────────

async def _classify_templates(db, lib: str, defs: list[dict], user: User) -> list[dict]:
    _, name_attr, _, fields = _LIBS[lib]
    existing = await _existing_by_name(db, lib, [d[name_attr] for d in defs], user)
    manage = await _can_manage(user, lib, db)
    tags = await _finding_tags(db) if lib == "finding" else None
    out = []
    for d in defs:
        rows = existing.get(normalize_name(d[name_attr]))
        if not rows:
            out.append({"name": d[name_attr], "action": "new"})
            continue
        row = rows[0]
        diff = _diff(_fields(row, fields, tags), d, fields)
        out.append({"name": d[name_attr], "action": "conflict" if diff else "identical",
                    "existing_id": row.id, "existing_status": row.status,
                    "can_replace": bool(diff) and _can_replace(row, user, manage), "diff": diff})
    return out


async def _runbook_plan(db, doc: TemplateTransferDocument, user: User) -> dict:
    """Everything a runbook import needs: the document's test cases by
    title, the existing ones items can link to, the existing runbooks, and
    each runbook's classification."""
    tc_defs = {normalize_name(t.title): t.model_dump() for t in doc.testcase_templates}
    referenced: dict[str, list[str]] = {}
    for rb in doc.runbooks:
        for n, _ in _walk(rb.items):
            referenced.setdefault(normalize_name(n.template_title), [])
            if rb.name not in referenced[normalize_name(n.template_title)]:
                referenced[normalize_name(n.template_title)].append(rb.name)
    linkable = await _linkable_testcases(db, list(referenced), user)
    existing_rb = await _existing_by_name(
        db, "runbook", [r.name for r in doc.runbooks], user,
        options=(selectinload(Runbook.items).selectinload(RunbookItem.template),))
    manage_rb = await _can_manage(user, "runbook", db)

    runbooks = []
    for rb in doc.runbooks:
        missing = sorted({n.template_title.strip() for n, _ in _walk(rb.items)
                          if normalize_name(n.template_title) not in tc_defs
                          and normalize_name(n.template_title) not in linkable})
        incoming = {"name": rb.name, "description": rb.description, "runbook_type": rb.runbook_type,
                    "items": "\n".join(_outline(rb.items))}
        rows = existing_rb.get(normalize_name(rb.name))
        if not rows:
            runbooks.append({"name": rb.name, "action": "new", "missing_templates": missing})
            continue
        row = rows[0]
        existing = {"name": row.name, "description": row.description, "runbook_type": row.runbook_type,
                    "items": "\n".join(_existing_outline(row))}
        diff = _diff(existing, incoming, ("name", "description", "runbook_type", "items"))
        if "items" in diff and normalize_name(diff["items"]["old"] or "") == normalize_name(diff["items"]["new"] or ""):
            del diff["items"]  # same tree, titles differ only in case
        runbooks.append({"name": rb.name, "action": "conflict" if diff else "identical",
                         "existing_id": row.id, "existing_status": row.status,
                         "can_replace": bool(diff) and _can_replace(row, user, manage_rb),
                         "diff": diff, "missing_templates": missing})

    testcases = []
    for key, d in tc_defs.items():
        used_by = referenced.get(key, [])
        if key in linkable:
            row = linkable[key]
            testcases.append({"name": d["title"], "action": "exists", "existing_id": row.id,
                              "existing_status": row.status, "diff": _diff(row, d, TESTCASE_FIELDS),
                              "used_by": used_by})
        else:
            testcases.append({"name": d["title"], "action": "new", "used_by": used_by})
    warnings = [f"Test case template '{t['name']}' isn't used by any runbook in the file; it won't be imported."
                for t in testcases if not t["used_by"]]
    dangling = sorted({m for r in runbooks for m in r["missing_templates"]})
    if dangling:
        warnings.append("Runbook steps naming a test case template that's neither in the file nor in your library "
                        f"are skipped: {', '.join(dangling[:20])}{' …' if len(dangling) > 20 else ''}")
    return {"tc_defs": tc_defs, "linkable": linkable, "existing_rb": existing_rb,
            "runbooks": runbooks, "testcases": testcases, "warnings": warnings}


async def _can_publish_doc(doc: TemplateTransferDocument, user: User, db) -> bool:
    for lib in _libs_written(doc):
        if not await _can_publish(user, lib, db):
            return False
    return True


@router.post("/import/preview", response_model=TemplateImportPreviewResponse,
             openapi_extra={"requestBody": {"required": True, "description": "An export document (kind redwire-template-export, version 1).",
                                            "content": {"application/json": {"schema": {"type": "object"}}}}})
async def preview_import(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Dry run of an import: each item is ``new``, ``identical`` (skipped),
    ``conflict`` (same name, different content: the caller keeps or replaces
    it) or, for a runbook's test cases, ``exists`` (reused). Names match
    case-insensitively among the rows the caller can read. Writes nothing."""
    doc, skipped = await _read_body(request, TemplateTransferDocument)
    result = {"type": doc.type, "can_publish": await _can_publish_doc(doc, current_user, db), "warnings": skipped}
    if doc.type == "finding":
        result["items"] = await _classify_templates(db, "finding", [t.model_dump() for t in doc.finding_templates], current_user)
    elif doc.type == "testcase":
        result["items"] = await _classify_templates(db, "testcase", [t.model_dump() for t in doc.testcase_templates], current_user)
    else:
        plan = await _runbook_plan(db, doc, current_user)
        result.update(runbooks=plan["runbooks"], testcases=plan["testcases"], warnings=skipped + plan["warnings"])
    return result


# ── Import: apply ─────────────────────────────────────────────────────────

def _new_row(lib: str, data: dict, user: User, publish: bool):
    model = _LIBS[lib][0]
    now = datetime.utcnow()
    return model(
        id=str(uuid.uuid4()), **data, created_by=user.id,
        status=TemplateStatus.PUBLISHED if publish else TemplateStatus.DRAFT,
        published_at=now if publish else None, published_by=user.id if publish else None,
    )


def _check_replace_allowed(classified: list[dict], decisions: dict):
    blocked = [c["name"] for c in classified
               if c["action"] == "conflict" and decisions.get(c["name"]) == "replace" and not c["can_replace"]]
    if blocked:
        raise HTTPException(status_code=403, detail=(
            "You can't replace: " + ", ".join(blocked[:20]) + ". Replacing needs your own draft, or a published "
            "item and the library's manage permission; submitted and archived items can't be replaced."))


def _decisions(body: TemplateImportApply) -> dict:
    """Decisions keyed by the document's own spelling of each name (matched
    case-insensitively)."""
    by_key = {normalize_name(k): v for k, v in body.decisions.items()}
    d = body.document
    names = ([t.title for t in d.finding_templates] + [t.title for t in d.testcase_templates]
             + [r.name for r in d.runbooks])
    return {n: by_key[normalize_name(n)] for n in names if normalize_name(n) in by_key}


async def _apply_templates(db, lib: str, defs: list[dict], decisions: dict, user: User, publish: bool,
                           counts: dict, warnings: list):
    name_attr = _LIBS[lib][1]
    classified = await _classify_templates(db, lib, defs, user)
    _check_replace_allowed(classified, decisions)
    existing = await _existing_by_name(db, lib, [d[name_attr] for d in defs], user)
    tags = await _finding_tags(db) if lib == "finding" else None
    for d, c in zip(defs, classified):
        if c["action"] == "new":
            row = _new_row(lib, await _to_columns(db, lib, d, None, warnings, tags), user, publish)
            db.add(row)
            counts["created"] += 1
            if publish:
                await _record_revision(db, lib, row, user, "published")
        elif c["action"] == "conflict" and decisions.get(c["name"]) == "replace":
            row = existing[normalize_name(d[name_attr])][0]
            for f, v in (await _to_columns(db, lib, d, row, warnings, tags)).items():
                setattr(row, f, v)
            row.updated_by = user.id
            counts["updated"] += 1
            if row.status == TemplateStatus.PUBLISHED:
                await _record_revision(db, lib, row, user, "edited")
        else:
            counts["skipped"] += 1


async def _record_revision(db, lib: str, row, user: User, event: str) -> None:
    """Publishing, or editing a published row, writes a revision, as the
    library's own publish / edit routes do (utils.template_revisions)."""
    from utils import template_revisions
    await template_revisions.record_revision(db, lib, row, user.id, event)


async def _apply_runbooks(db, doc: TemplateTransferDocument, decisions: dict, user: User, publish: bool, counts: dict, warnings: list):
    from routers.runbooks import _enforce_referenced_templates_published, _freeze_items

    plan = await _runbook_plan(db, doc, user)
    _check_replace_allowed(plan["runbooks"], decisions)
    warnings += plan["warnings"]
    tc_ids: dict[str, str] = {k: r.id for k, r in plan["linkable"].items()}
    reused, created_tc = set(), set()

    new_rows: list = []

    def resolve(title: str) -> Optional[str]:
        k = normalize_name(title)
        if k in tc_ids:
            if k in plan["linkable"]:
                reused.add(k)
            return tc_ids[k]
        if k in plan["tc_defs"]:
            row = _new_row("testcase", {f: plan["tc_defs"][k][f] for f in TESTCASE_FIELDS}, user, publish)
            db.add(row)
            new_rows.append(row)
            tc_ids[k] = row.id
            created_tc.add(k)
            return row.id
        return None

    to_check: list[tuple[str, str]] = []
    for rb, c in zip(doc.runbooks, plan["runbooks"]):
        if c["action"] == "new":
            runbook = _new_row("runbook", {f: getattr(rb, f) for f in RUNBOOK_FIELDS}, user, publish)
            db.add(runbook)
            counts["created"] += 1
            event = "published"
        elif c["action"] == "conflict" and decisions.get(c["name"]) == "replace":
            runbook = plan["existing_rb"][normalize_name(rb.name)][0]
            for f in RUNBOOK_FIELDS:
                setattr(runbook, f, getattr(rb, f))
            runbook.updated_by = user.id
            for old in list(runbook.items):
                await db.delete(old)
            counts["updated"] += 1
            event = "edited"
        else:
            counts["skipped"] += 1
            continue
        await db.flush()

        # Rebuild the tree: a dangling step is skipped and its children
        # move up to its parent (as the export does for unreadable steps).
        node_item: dict[int, Optional[str]] = {}
        sibling_count: dict[Optional[str], int] = {}
        for node, parent in _walk(rb.items):
            parent_item = node_item.get(id(parent)) if parent is not None else None
            template_id = resolve(node.template_title)
            if template_id is None:
                node_item[id(node)] = parent_item
                counts["items_skipped"] += 1
                continue
            item_id = str(uuid.uuid4())
            order = sibling_count.get(parent_item, 0)
            sibling_count[parent_item] = order + 1
            db.add(RunbookItem(id=item_id, runbook_id=runbook.id, template_id=template_id,
                               parent_id=parent_item, sort_order=order))
            node_item[id(node)] = item_id
        await db.flush()
        if runbook.status == TemplateStatus.PUBLISHED:
            to_check.append((runbook.id, event))

    # A published runbook (published on import, or a replaced published
    # one) passes approve's gate — every step's template published — and
    # its steps are frozen, exactly as approve / edit-published do.
    if publish:
        for row in new_rows:
            await _record_revision(db, "testcase", row, user, "published")
    for rb_id, event in to_check:
        runbook = (await db.execute(
            select(Runbook).where(Runbook.id == rb_id)
            .options(selectinload(Runbook.items).selectinload(RunbookItem.template))
            .execution_options(populate_existing=True))).scalar_one()
        _enforce_referenced_templates_published(runbook, user, "approve")
        _freeze_items(runbook)
        await _record_revision(db, "runbook", runbook, user, event)

    counts["testcases_created"] = len(created_tc)
    counts["testcases_reused"] = len(reused)


@router.post("/import", response_model=TemplateImportResultResponse,
             openapi_extra={"requestBody": {"required": True,
                                            "description": "{document, decisions: {name: keep_existing|replace}, publish}",
                                            "content": {"application/json": {"schema": {"type": "object"}}}}})
async def apply_import(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import a document in one transaction: new items are created (the
    caller's DRAFTs, or PUBLISHED with ``publish`` when the caller may
    publish to that library), conflicts follow ``decisions`` (default
    keep_existing), identical items are skipped. A runbook's steps link to
    existing test case templates by title, create the ones the file carries,
    and skip any that are in neither. Anything failing rolls it all back."""
    body, skipped = await _read_body(request, TemplateImportApply)
    doc = body.document
    if body.publish:
        for lib in _libs_written(doc):
            if not await _can_publish(current_user, lib, db):
                raise permission_denied(_LIBS[lib][2], f"publish imported {lib} templates (review is required for that library)")
    decisions = _decisions(body)
    counts = {"created": 0, "updated": 0, "skipped": 0, "testcases_created": 0, "testcases_reused": 0, "items_skipped": 0}
    warnings: list[str] = list(skipped)
    try:
        if doc.type == "finding":
            await _apply_templates(db, "finding", [t.model_dump() for t in doc.finding_templates], decisions,
                                   current_user, body.publish, counts, warnings)
        elif doc.type == "testcase":
            await _apply_templates(db, "testcase", [t.model_dump() for t in doc.testcase_templates], decisions,
                                   current_user, body.publish, counts, warnings)
        else:
            await _apply_runbooks(db, doc, decisions, current_user, body.publish, counts, warnings)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    noun = {"finding": "finding template", "testcase": "test case template", "runbook": "runbook"}[doc.type]
    details = (f"Imported {noun}s: {counts['created']} created, {counts['updated']} replaced, "
               f"{counts['skipped']} skipped" + (" (published)" if body.publish else " (as drafts)"))
    if doc.type == "runbook":
        details += (f"; test case templates {counts['testcases_created']} created, "
                    f"{counts['testcases_reused']} reused; {counts['items_skipped']} steps skipped")
    await create_activity_log(
        db=db, engagement_id=None, user_id=current_user.id, action="imported_templates",
        resource_type="template", resource_id=doc.type, resource_name=f"{noun.capitalize()} import",
        details=details,
    )
    return {"type": doc.type, **counts,
            "status": TemplateStatus.PUBLISHED if body.publish else TemplateStatus.DRAFT, "warnings": warnings}
