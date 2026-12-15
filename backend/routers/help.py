"""In-app help / documentation.

Serves the Markdown guides that ship in ``backend/help/`` so the frontend can
render them with the existing Markdown pipeline (sanitizer + highlighting) at
``/help``. Content is read from disk at request time, so updating a guide is
just editing the ``.md`` file — no rebuild of the app tree needed beyond the
usual image rebuild.

Access: every authenticated user can read the user guide. The admin guide
goes to whoever can enter the admin area: the admin roles, or anyone holding
one of its delegatable permissions (ADMIN_SURFACE_PERMISSIONS, the same set
as the frontend's lib/admin-tabs.ts). The plugin guide goes to the admin
roles and manage_plugins holders. Search (/help/search) covers exactly the
guides the caller may read, section by section; each guide's response lists
its sections with the anchors the frontend stamps on the headings.
"""
import asyncio
import html
import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user, reads_admin_settings
from auth.permissions import global_permission_set
from database import get_db
from models.user import User

from schemas.system import HelpDoc, HelpDocInfo, HelpSearchHit

router = APIRouter(prefix="/help", tags=["help"])

HELP_DIR = Path(__file__).resolve().parent.parent / "help"

# The delegatable permissions that open the admin area; must match the union
# of ADMIN_TAB_PERMISSIONS in frontend/src/lib/admin-tabs.ts
# (tests/test_help_access.py checks).
ADMIN_SURFACE_PERMISSIONS = frozenset({
    "view_all_users", "manage_users", "view_security_center", "manage_security_center",
    "view_usage_analytics", "manage_site_settings", "manage_groups", "manage_engagement_roles",
    "manage_stats_pages", "manage_registration_codes", "manage_configurable_types",
    "api_token_manage", "wordlist_manage", "skill_create", "skill_edit", "skill_delete",
    "skill_manage_categories", "manage_dashboard_widgets", "manage_custom_fields",
    "manage_plugins", "view_all_engagements",
})

# Registry of shipped guides. `admin_only` marks the guides behind `grants`:
# the admin roles read them, as does anyone holding one of those permissions.
_DOCS = [
    {
        "slug": "user",
        "title": "User Guide",
        "description": "Running an engagement end to end — findings, evidence, reports, chat.",
        "file": "user.md",
        "admin_only": False,
    },
    {
        "slug": "admin",
        "title": "Admin Guide",
        "description": "Install, TLS, backups, upgrades, credential rotation, integrations.",
        "file": "admin.md",
        "admin_only": True,
        "grants": ADMIN_SURFACE_PERMISSIONS,
    },
    {
        "slug": "plugins",
        "title": "Plugin Guide",
        "description": "Writing, installing, and configuring RedWire plugins.",
        "file": "plugins.md",
        "admin_only": True,
        "grants": frozenset({"manage_plugins"}),
    },
]
_BY_SLUG = {d["slug"]: d for d in _DOCS}

async def _readable(user: User, db: AsyncSession) -> list[dict]:
    """The guides this user may read: the user guide for everyone; a gated
    guide for the admin roles (reads_admin_settings) or a holder of one of
    its permissions."""
    if reads_admin_settings(user):
        return list(_DOCS)
    held = await global_permission_set(user, db)
    return [d for d in _DOCS if not d["admin_only"] or held & d["grants"]]


@router.get("/docs", response_model=list[HelpDocInfo])
async def list_help_docs(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """List the guides the caller may read (gated guides only for those who
    can use the admin surface they document)."""
    return [
        {"slug": d["slug"], "title": d["title"], "description": d["description"], "admin_only": d["admin_only"]}
        for d in await _readable(current_user, db)
    ]


@router.get("/docs/{slug}", response_model=HelpDoc)
async def get_help_doc(slug: str, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Return one guide's Markdown content, enforcing its gate."""
    doc = _BY_SLUG.get(slug)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Help document not found")
    if doc not in await _readable(current_user, db):
        needs = "the admin area" if doc["slug"] == "admin" else "the 'manage_plugins' permission"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This guide is for users with access to {needs}.",
        )
    content = await _read(doc)
    if content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Help content is missing.")
    sections = [{"level": x["level"], "title": x["title"], "anchor": x["anchor"]} for x in parse_sections(content)]
    return {"slug": slug, "title": doc["title"], "content": content, "sections": sections}


@router.get("/search", response_model=list[HelpSearchHit])
async def search_help(
    q: str = Query(..., min_length=2, max_length=200, description="Words to find; every word must match."),
    limit: int = Query(20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Search the sections of every guide the caller may read (the same gate
    as reading them): each hit names the guide, the section heading and its
    anchor, and a snippet around the first match. Best matches first."""
    terms = _terms(q)
    if not terms:
        return []
    hits: list[tuple[int, int, int, dict]] = []
    for doc_index, doc in enumerate(await _readable(current_user, db)):
        content = await _read(doc)
        if content is None:
            continue
        for sec_index, sec in enumerate(parse_sections(content)):
            score = _score(sec, terms, q.strip().lower())
            if score:
                hits.append((-score, doc_index, sec_index, {
                    "doc": doc["slug"], "doc_title": doc["title"], "heading": sec["title"],
                    "anchor": sec["anchor"], "level": sec["level"],
                    "snippet": _snippet(sec["text"], terms, q.strip().lower()),
                }))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]]


# ── Guide parsing: sections, anchors, search ────────────────────────────────
#
# Anchors are computed here and handed to the frontend (HelpDoc.sections),
# which stamps them on the rendered headings, so the table of contents, the
# search hits and the "?" button's deep links all agree on one slug.

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^\s{0,3}(#{1,3})\s+(.+?)\s*#*\s*$")
# Real HTML tags only: `<slug>`-style placeholders in code stay readable.
_TAG = re.compile(r"</?(?:span|div|br|p|b|i|u|em|strong|a|img|sub|sup|mark|kbd|code|details|summary|small)\b[^>]*>",
                  re.IGNORECASE)
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# Emphasis and code marks; an underscore only at a word's edge (JWT_SECRET keeps its own).
_MARKS = re.compile(r"[*`]+|~~|(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}")


def _plain(text: str) -> str:
    """Markdown/HTML inline text as plain words (code spans kept verbatim)."""
    parts = re.split(r"(`+[^`]*`+)", text)
    out = []
    for i, part in enumerate(parts):
        if i % 2:  # a code span
            out.append(part.strip("`"))
        else:
            part = _TAG.sub("", part)
            part = _LINK.sub(r"\1", part)
            out.append(html.unescape(_MARKS.sub("", part)))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def slugify(title: str) -> str:
    """A heading's anchor: lowercase words of letters and digits joined by
    '-' (tags, Markdown marks and punctuation dropped). The only copy: the
    frontend uses the anchors this module returns rather than recomputing."""
    words = re.findall(r"[a-z0-9]+", _plain(title).lower().replace("'", "").replace("\u2019", ""))
    return "-".join(words) or "section"


def parse_sections(markdown: str) -> list[dict]:
    """The guide's headings (levels 1-3, outside fenced code), in order, each
    with its plain title, a unique anchor (a repeat gets -2, -3...) and the
    plain text of its body up to the next heading."""
    sections: list[dict] = []
    seen: dict[str, int] = {}
    fence: Optional[str] = None
    body: list[str] = []

    def close():
        if sections:
            sections[-1]["text"] = re.sub(r"\s+", " ", " ".join(body)).strip()

    for line in markdown.splitlines():
        m = _FENCE.match(line)
        if m:
            mark = m.group(1)
            if fence is None:
                fence = mark[0] * 3
            elif mark.startswith(fence):
                fence = None
            continue
        h = None if fence else _HEADING.match(line)
        if h:
            close()
            body = []
            title = _plain(h.group(2))
            base = slugify(h.group(2))
            n = seen.get(base, 0) + 1
            seen[base] = n
            sections.append({"level": len(h.group(1)), "title": title,
                             "anchor": base if n == 1 else f"{base}-{n}", "text": ""})
            continue
        if _TABLE_RULE.match(line):
            continue
        body.append(_plain(line.replace("|", " ")).lstrip("> -+"))
    close()
    return sections


_cache: dict[str, tuple[float, str]] = {}


async def _read(doc: dict) -> Optional[str]:
    """The guide's Markdown (cached until the file changes), or None if missing."""
    path = HELP_DIR / doc["file"]
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    hit = _cache.get(doc["file"])
    if hit and hit[0] == mtime:
        return hit[1]
    content = await asyncio.to_thread(path.read_text, encoding="utf-8")
    _cache[doc["file"]] = (mtime, content)
    return content


def _terms(q: str) -> list[str]:
    seen: list[str] = []
    for t in q.lower().split()[:10]:
        if t not in seen:
            seen.append(t)
    return seen


def _score(sec: dict, terms: list[str], phrase: str) -> int:
    """0 unless every term is in the heading or body; heading hits count most."""
    title, text = sec["title"].lower(), sec["text"].lower()
    if not all(t in title or t in text for t in terms):
        return 0
    score = 1
    if phrase in title:
        score += 100
    score += sum(20 for t in terms if t in title)
    if len(terms) > 1 and phrase in text:
        score += 10
    score += sum(min(text.count(t), 5) for t in terms)
    return score


SNIPPET_BEFORE, SNIPPET_AFTER = 60, 160


def _snippet(text: str, terms: list[str], phrase: str) -> str:
    """About 220 characters of the body around the first match (the phrase,
    else the first term found); the body's opening when only the heading
    matched."""
    low = text.lower()
    at = low.find(phrase)
    if at < 0:
        found = [i for i in (low.find(t) for t in terms) if i >= 0]
        at = min(found) if found else 0
    start = max(0, at - SNIPPET_BEFORE)
    if start:
        space = text.find(" ", start)
        start = space + 1 if 0 <= space < at else start
    end = min(len(text), at + SNIPPET_AFTER)
    if end < len(text):
        space = text.rfind(" ", at, end)
        end = space if space > at else end
    return ("… " if start else "") + text[start:end].strip() + (" …" if end < len(text) else "")
