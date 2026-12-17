"""routers/changelog.py — in-app release notes.

Parses backend/CHANGELOG.md into per-release entries and tracks, per user, the
highest release whose notes they've seen (User.last_seen_version) so the
frontend can show a one-time "What's New" modal accumulating everything since.
"""

import re
from pathlib import Path

from fastapi import status, APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.user import User
from auth.dependencies import get_current_user
from version import VERSION, _to_tuple

from schemas.system import Changelog, UnseenChangelog

router = APIRouter(prefix="/changelog", tags=["changelog"])

CHANGELOG_PATH = Path(__file__).resolve().parent.parent / "CHANGELOG.md"

# "## [1.1.0] — 2026-08-12"  (accepts -, – or — as the separator)
_HEADING_RE = re.compile(r"^##\s*\[([^\]]+)\]\s*[-–—]\s*(.+?)\s*$")
# A release's "### Technical" sub-section is for developers (endpoints,
# migration ids, column names): kept in CHANGELOG.md, left out of what the
# What's New popup and the /changelog page show. It runs to the next heading.
_TECHNICAL_RE = re.compile(r"^###\s+Technical\b", re.IGNORECASE)
_SUBHEADING_RE = re.compile(r"^#{1,3}\s")


def _parse_changelog() -> list[dict]:
    """Parse CHANGELOG.md into [{version, date, body}] in file order (newest
    first, as authored). Body is the markdown between this heading and the
    next, minus any ``### Technical`` sub-section (developer-only detail)."""
    try:
        text = CHANGELOG_PATH.read_text(encoding="utf-8")
    except OSError:
        return []

    entries: list[dict] = []
    current: dict | None = None
    technical = False
    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            if current is not None:
                current["body"] = current["body"].strip()
                entries.append(current)
            current = {"version": m.group(1).strip(), "date": m.group(2).strip(), "body": ""}
            technical = False
        elif current is not None:
            if _TECHNICAL_RE.match(line):
                technical = True
                continue
            if technical and _SUBHEADING_RE.match(line):
                technical = False
            if not technical:
                current["body"] += line + "\n"
    if current is not None:
        current["body"] = current["body"].strip()
        entries.append(current)
    return entries


def _newer(a: str, b: str) -> bool:
    return _to_tuple(a) > _to_tuple(b)


@router.get("", response_model=Changelog)
async def get_changelog(current_user: User = Depends(get_current_user)):
    """Full release history."""
    return {"current_version": VERSION, "entries": _parse_changelog()}


@router.get("/unseen", response_model=UnseenChangelog)
async def get_unseen_changelog(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Releases newer than what this user last saw. A null last_seen (brand-new
    user, or first rollout of this feature) is silently marked seen so nobody
    gets a dump of historical notes."""
    user = (await db.execute(select(User).where(User.id == current_user.id))).scalar_one()

    if user.last_seen_version is None:
        user.last_seen_version = VERSION
        await db.commit()
        return {"has_unseen": False, "current_version": VERSION, "entries": []}

    # Only surface RELEASED entries: newer than what the user last saw, but not
    # newer than the version actually running. Without the upper bound, a
    # CHANGELOG entry for a version ahead of the running VERSION (e.g. the file
    # was bumped but the process hasn't reloaded it) can never be dismissed —
    # "seen" only advances last_seen to VERSION, so the ahead-of-VERSION entry
    # stays unseen forever and the modal reopens on every navigation.
    entries = [
        e for e in _parse_changelog()
        if _newer(e["version"], user.last_seen_version) and not _newer(e["version"], VERSION)
    ]
    return {"has_unseen": bool(entries), "current_version": VERSION, "entries": entries}


@router.post("/seen", status_code=status.HTTP_204_NO_CONTENT)
async def mark_changelog_seen(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark the current release's notes as seen for this user."""
    user = (await db.execute(select(User).where(User.id == current_user.id))).scalar_one()
    user.last_seen_version = VERSION
    await db.commit()
    return None
