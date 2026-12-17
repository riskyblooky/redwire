"""Guard: every admin-gated write reaches the admin audit.

The Security Center's config audit (utils/security_events.py,
AdminAuditMiddleware) records successful writes whose path matches a
hand-kept pattern. New admin surfaces kept missing it (page reminders,
Word templates, template import, AI prompts, configurable statuses, stats
pages), because the old test checked a hand-kept list of paths too. This
walks the real route table instead: a write route gated by an admin
permission (or an admin role) must be

- matched by the middleware (``is_audited_write``), or
- a handler that records its own, richer security event, or
- not a change (``_NOT_A_CHANGE``: previews, connection tests, ...), or
- in ``EXEMPT_ROUTES`` below, with the reason.

A route is "admin-gated" when its dependencies or its handler (and the
same-module helpers it calls, and module tables they read) check a global
permission outside ``NOT_ADMIN``.
"""

from __future__ import annotations

import inspect
import re
import sys

from models.permission import GLOBAL_PERMISSIONS, Permission as P

# Global permissions that don't make a write an admin change, and why.
_READS = "a read permission: a write route checking it scopes what it shows, it doesn't gate configuration"
NOT_ADMIN = {
    P.CALENDAR_VIEW: _READS,
    P.CALENDAR_CREATE: "calendar entries are team scheduling, not configuration",
    P.CALENDAR_EDIT: "calendar entries are team scheduling, not configuration",
    P.CALENDAR_DELETE: "calendar entries are team scheduling, not configuration",
    P.CALENDAR_MANAGE_OOO: "calendar entries are team scheduling, not configuration",
    P.CREATE_ENGAGEMENT: "engagement work: the engagement's activity log records it",
    P.EXPORT_ENGAGEMENT: "engagement work: the engagement's activity log records it",
    P.OVERRIDE_ENGAGEMENT_WORKFLOW: "engagement work: the engagement's activity log records it",
    P.VIEW_ALL_ENGAGEMENTS: _READS, P.VIEW_ALL_USERS: _READS, P.VIEW_ALL_SKILL_PROFILES: _READS,
    P.VIEW_SENSITIVE_WIDGET_DATA: _READS, P.VIEW_SECURITY_CENTER: _READS, P.VIEW_USAGE_ANALYTICS: _READS,
    P.VIEW_ALL_INFRA_VAULT: _READS, P.INFRA_VAULT_VIEW: _READS, P.INFRA_VIEW: _READS, P.INTEL_VIEW: _READS,
    P.AUTOMATION_VIEW: _READS, P.SKILL_VIEW: _READS,
    P.STATS_VIEW: _READS, P.REMEDIATION_VIEW: _READS, P.TEMPLATE_VIEW: _READS, P.TAG_VIEW: _READS,
    P.CLIENT_VIEW: _READS, P.PLANNING_VIEW: _READS,
}
ADMIN_PERMISSIONS = {p.name for p in GLOBAL_PERMISSIONS if p not in NOT_ADMIN}

# Admin-gated writes deliberately left out of the admin audit.
_ENGAGEMENT = "an engagement record: the engagement's activity log has it"
EXEMPT_ROUTES = {
    ("PUT", "/engagements/{engagement_id}"): _ENGAGEMENT + " (manage_clients only gates creating a client inline, "
                                                          "which POST /clients would audit; see the handler)",
    ("POST", "/engagements/import"): _ENGAGEMENT,
    ("POST", "/findings"): _ENGAGEMENT + " (intel_edit gates linking the intel item it came from)",
    ("PUT", "/skills/engagements/{engagement_id}"): _ENGAGEMENT + " (its skill requirements, not the catalogue)",
    ("POST", "/template-transfer/export"): "a download: builds a file from the library and changes nothing",
}

_PERM_RE = re.compile(r"Permission\.([A-Z_]+)")
_CHECK_RE = re.compile(r"require_global_permission|has_global_permission|require_global_perm\b")
_NAME_RE = re.compile(r"\b([A-Za-z_]\w*)\b")
_DEPTH = 4


def _perms_in(value, out: set, depth=0):
    if isinstance(value, P):
        out.add(value.name)
    elif depth < 3 and isinstance(value, dict):
        for v in value.values():
            _perms_in(v, out, depth + 1)
    elif depth < 3 and isinstance(value, (list, tuple, set, frozenset)):
        for v in value:
            _perms_in(v, out, depth + 1)


def _scan(fn, perms: set, flags: set, depth=0, seen=None) -> None:
    """Global permissions ``fn`` checks (and its same-module helpers, and
    the module tables they read); ``flags`` collects 'records_event'."""
    seen = set() if seen is None else seen
    fn = inspect.unwrap(fn)
    if fn in seen or depth > _DEPTH:
        return
    seen.add(fn)
    for cell in getattr(fn, "__closure__", None) or ():  # require_global_perm(P.X) and friends
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        _perms_in(value, perms)
        if getattr(fn, "__name__", "") == "role_checker":
            flags.add("admin_role")
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return
    if "record_security_event(" in src:
        flags.add("records_event")
    mod = sys.modules.get(getattr(fn, "__module__", ""), None)
    checks = bool(_CHECK_RE.search(src))
    if checks:
        perms.update(_PERM_RE.findall(src))
    for name in set(_NAME_RE.findall(src)):
        g = getattr(mod, name, None)
        if inspect.isfunction(g) and g.__module__ == fn.__module__:
            _scan(g, perms, flags, depth + 1, seen)
        elif checks and isinstance(g, (dict, list, tuple)):
            _perms_in(g, perms)


def _route_facts(route):
    perms, flags = set(), set()

    def walk(dependant):
        for d in dependant.dependencies:
            if d.call is not None:
                _scan(d.call, perms, flags)
            walk(d)
    walk(route.dependant)
    _scan(route.endpoint, perms, flags)
    return perms, flags


def _admin_writes():
    import main
    from fastapi.routing import APIRoute
    for route in main.app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted(route.methods & {"POST", "PUT", "PATCH", "DELETE"}):
            perms, flags = _route_facts(route)
            if perms & ADMIN_PERMISSIONS or "admin_role" in flags:
                yield method, route.path, perms & ADMIN_PERMISSIONS, flags


def test_every_admin_write_reaches_the_admin_audit():
    from utils.security_events import _NOT_A_CHANGE, is_audited_write
    missing = []
    seen = 0
    for method, path, perms, flags in _admin_writes():
        seen += 1
        concrete = re.sub(r"\{[^}]+\}", "x", path)
        if (is_audited_write(method, concrete) or "records_event" in flags
                or _NOT_A_CHANGE.search(concrete) or (method, path) in EXEMPT_ROUTES):
            continue
        missing.append(f"{method} {path} (gated by {sorted(perms) or 'an admin role'})")
    assert seen > 50, "the walk found too few admin writes: the detection is broken"
    assert not missing, ("admin-gated writes missing from the admin audit: add them to _AUDITED_WRITE in "
                         "utils/security_events.py, or to EXEMPT_ROUTES here with the reason:\n  "
                         + "\n  ".join(missing))


def test_exemptions_are_live():
    """An exemption for a route that is gone, or no longer admin-gated, is stale."""
    from utils.security_events import is_audited_write
    found = {(m, p) for m, p, _perms, _flags in _admin_writes()}
    stale = [k for k in EXEMPT_ROUTES if k not in found]
    assert not stale, f"exempt routes that aren't admin-gated writes any more: {stale}"
    audited = [k for k in EXEMPT_ROUTES if is_audited_write(k[0], re.sub(r"\{[^}]+\}", "x", k[1]))]
    assert not audited, f"exempt routes the audit already records: {audited}"


def test_the_walk_sees_known_admin_writes():
    """Detection sanity: dependency-gated, handler-gated, helper-gated
    (through a module table) and role-gated writes are all found."""
    found = {(m, p) for m, p, _perms, _flags in _admin_writes()}
    for key in [("PUT", "/ai/prompts/{prompt_key}"),                  # require_global_perm dependency
                ("POST", "/report-docx-templates"),                   # helper in the module
                ("POST", "/template-transfer/import"),                # helper reading the _LIBS table
                ("PUT", "/page-reminders/settings"),
                ("POST", "/admin/auth-settings/smtp/test")]:          # require_roles
        assert key in found, key


def test_catalogue_reads_and_personal_writes_are_not_audited():
    from utils.security_events import is_audited_write as w
    for path in ("/dashboard/layout", "/dashboard/widgets/query-preview", "/intel/feeds/refresh",
                 "/skills/users/me", "/testcase-templates/x/use", "/calendar/events",
                 "/template-transfer/import/preview", "/page-reminders"):
        assert not w("POST", path), path
    assert not w("GET", "/report-docx-templates")
    assert not w("GET", "/ai/prompts")
