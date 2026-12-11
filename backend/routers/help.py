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
roles and manage_plugins holders.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user, reads_admin_settings
from auth.permissions import global_permission_set
from database import get_db
from models.user import User

from schemas.system import HelpDoc, HelpDocInfo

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
    path = HELP_DIR / doc["file"]
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Help content is missing.")
    import asyncio
    content = await asyncio.to_thread(path.read_text, encoding="utf-8")
    return {"slug": slug, "title": doc["title"], "content": content}
