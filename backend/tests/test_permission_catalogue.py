"""The permission catalogue holds no dead entries: every permission an admin
can tick is checked somewhere in the backend (or is one of the page-access
gates the UI alone checks), and the seeded Engagement Lead role holds every
engagement permission, as its description promises."""

from __future__ import annotations

import re
from pathlib import Path

from models.permission import ENGAGEMENT_PERMISSIONS, GLOBAL_PERMISSIONS, Permission

BACKEND = Path(__file__).resolve().parent.parent

# Page-access gates for main-nav pages whose data also feeds pickers
# elsewhere, so only the UI checks them (see models/permission.py).
UI_ONLY = {Permission.TEMPLATE_VIEW, Permission.TAG_VIEW, Permission.CLIENT_VIEW, Permission.PLANNING_VIEW}

NOT_CHECKS = {BACKEND / "models" / "permission.py", BACKEND / "seed_permissions.py"}


def _backend_source() -> str:
    parts = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND).parts
        if rel[0] in ("tests", "alembic") or "__pycache__" in rel or path in NOT_CHECKS:
            continue
        parts.append(path.read_text(errors="ignore"))
    return "\n".join(parts)


def test_every_permission_is_checked():
    src = _backend_source()
    unused = [p.name for p in Permission if p not in UI_ONLY
              and not re.search(rf"Permission\.{p.name}\b|[\"']{p.value}[\"']", src)]
    assert not unused, f"defined but never checked (wire them or delete them): {unused}"


def test_every_permission_is_global_or_engagement():
    assert {*GLOBAL_PERMISSIONS} | {*ENGAGEMENT_PERMISSIONS} == set(Permission)
    assert not {*GLOBAL_PERMISSIONS} & {*ENGAGEMENT_PERMISSIONS}


def test_engagement_lead_seed_holds_every_engagement_permission():
    seed = (BACKEND / "seed_permissions.py").read_text()
    start = seed.index('"name": "Engagement Lead"')
    block = seed[start:seed.index('"name":', start + 1)]
    held = set(re.findall(r"Permission\.([A-Z_]+)\.value", block))
    missing = sorted(p.name for p in ENGAGEMENT_PERMISSIONS if p.name not in held)
    assert not missing, f"Engagement Lead seed lacks: {missing} (add them with a SEED_REVISIONS entry)"


# The old engagement idiom (check_engagement_permission next to an inline
# role bypass) lives on only where the semantics differ on purpose: writes
# gated on a view permission (write bypass), the AI tool layer's privileged
# short-circuit, the automation scope check and the @-mention filter (checks
# other users by id). Everything else goes through has_engagement_perm /
# require_engagement_perm / require_owned_perm.
OLD_IDIOM_ALLOWED = {
    "routers/findings.py": 1,          # review submit: finding_view, write bypass
    "routers/infra.py": 1,             # link: linked entity's view, write bypass
    "routers/attack_techniques.py": 1,  # AI suggest: finding_view, write bypass
    "routers/ai.py": 1,                # tool layer, is_privileged short-circuit
    "routers/automations.py": 1,       # rule scope: engagement_view, write bypass
    "utils/collaboration.py": 1,       # mention filter, other users by id
}


def test_old_engagement_idiom_only_where_intended():
    found = {}
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND)
        if rel.parts[0] in ("tests", "alembic", "auth") or "__pycache__" in rel.parts:
            continue
        n = len(re.findall(r"\bcheck_engagement_permission\(", path.read_text(errors="ignore")))
        if n:
            found[rel.as_posix()] = n
    assert found == OLD_IDIOM_ALLOWED, "use has_engagement_perm / require_engagement_perm / require_owned_perm"


def test_public_asset_templates_stay_static():
    """/assets/templates/* are unauthenticated by design (static examples
    behind a plain link); they must not grow a database dependency."""
    import inspect
    from routers import assets
    for fn in (assets.download_csv_template, assets.download_xlsx_template):
        assert not inspect.signature(fn).parameters, f"{fn.__name__} takes a dependency; it is public"
