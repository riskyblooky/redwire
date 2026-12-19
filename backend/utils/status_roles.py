"""What each record status *means*, in one place.

Code asks for a role ("is this status evidence-locked?", "which statuses count
as resolved?") instead of comparing against a status value
(docs/configurable-statuses.md).

Finding statuses are admin-configurable: each row of ``finding_statuses``
carries its roles, read per request with ``await finding_statuses(db)``.
Engagement and cleanup statuses are still fixed enums, so their roles are
constants here.

Agreed definitions (2026-12-02):
- A finding is *outstanding* while Draft (OPEN) or In Review; *resolved* when
  Closed – Fixed (later also Risk Accepted); *fixed* (MTTR, remediation rate)
  only when Closed – Fixed. Fix Pending Retest (REMEDIATED) is neither.
- An engagement is *active* in Planning, In Progress or Reporting; *upcoming*
  in Proposed or Scoping; On Hold and Completed are neither.
- A cleanup artifact is *outstanding* while Pending or Partially Cleaned.
"""

from __future__ import annotations

from models.cleanup_artifact import CleanupArtifactStatus as C
from models.engagement import EngagementStatus as E

# ── Engagements ─────────────────────────────────────────────────────────

#: Status a new engagement starts in when none is given.
ENGAGEMENT_INITIAL = E.SCOPING
#: Work under way.
ENGAGEMENT_ACTIVE = frozenset({E.PLANNING, E.IN_PROGRESS, E.REPORTING})
#: Not started yet.
ENGAGEMENT_UPCOMING = frozenset({E.PROPOSED, E.SCOPING})
#: Sales pipeline: hidden from the engagement list by default, no default
#: phases until it leaves this status, listed on the Planning page.
ENGAGEMENT_PIPELINE = E.PROPOSED
#: Finished: edits need override_engagement_workflow; never left without it.
ENGAGEMENT_TERMINAL = E.COMPLETED
#: Paused: reachable from and back to any open stage.
ENGAGEMENT_ON_HOLD = E.ON_HOLD

# ── Cleanup artifacts ───────────────────────────────────────────────────

#: Status a new artifact starts in.
CLEANUP_INITIAL = C.PENDING
#: Still needs cleaning up.
CLEANUP_OUTSTANDING = frozenset({C.PENDING, C.PARTIALLY_CLEANED})
#: Cleaned: entering it stamps cleaned_at / cleaned_by, leaving clears them.
CLEANUP_DONE = C.CLEANED
#: The interactive report's pill for a cleanup status.
CLEANUP_REPORT_GROUP = {
    C.PENDING: "open",
    C.PARTIALLY_CLEANED: "progress",
    C.CLEANED: "remediated",
    C.NOT_APPLICABLE: "remediated",
}


def values(statuses) -> list[str]:
    """The stored string values of a role's statuses, sorted (for SQL on a
    string column, JSON and stable output)."""
    if isinstance(statuses, (E, C)):
        return [statuses.value]
    return sorted(s.value for s in statuses)


def _coerce(enum_cls, value):
    if value is None or isinstance(value, enum_cls):
        return value
    try:
        return enum_cls(str(getattr(value, "value", value)).upper())
    except ValueError:
        return None


def cleanup_report_group(status) -> str:
    """The report pill for a cleanup status; an unknown value reads as open."""
    return CLEANUP_REPORT_GROUP.get(_coerce(C, status), "open")


# ── Findings (admin-configurable, table finding_statuses) ────────────────

#: Every role a finding status can hold, with what it does.
FINDING_ROLES: dict[str, str] = {
    "initial": "New and imported findings start here (exactly one status).",
    "outstanding": "Still being worked on by the team (dashboards' open counts).",
    "needs_peer_review": "Entering it needs the peer-review approvals, when peer review is on.",
    "no_self_attest": "A finding's author can't move it here themselves (two-person rule).",
    "evidence_locked": "Evidence can't be added, changed or removed (chain of custody).",
    "resolved": "Finished with: no further action expected.",
    "fixed": "Actually fixed: MTTR and remediation rate count it (exactly one status).",
    "remediation_target": "Suggested when every affected asset is remediated (at most one status).",
    "excluded": "Left out of reports and statistics.",
    "notify_reviewers": "Entering it notifies the engagement's other members that it needs review.",
}
#: Roles that enforce a security control. A status holding one can't be
#: deleted, and each must stay bound to at least one status.
FINDING_SECURITY_ROLES = frozenset({"needs_peer_review", "no_self_attest", "evidence_locked"})
#: Roles that must be held by exactly one status.
FINDING_SINGLE_ROLES = frozenset({"initial", "fixed"})
#: Roles held by at most one status.
FINDING_AT_MOST_ONE_ROLES = frozenset({"remediation_target"})
#: Roles that must be held by at least one status.
FINDING_REQUIRED_ROLES = FINDING_SINGLE_ROLES | FINDING_SECURITY_ROLES | {"resolved"}
#: The report's status groups (interactive report pills, PDF "fixed" count).
FINDING_REPORT_GROUPS = ("open", "progress", "remediated", "accepted")

#: The built-in statuses (seeded by migration e4b8d2f6a1c9; the test schema
#: seeds them too). Keys are immutable; labels, colours and order are not.
FINDING_STATUS_DEFAULTS: tuple[dict, ...] = (
    {"key": "OPEN", "label": "Draft", "color": "#64748b", "report_group": "open",
     "roles": ["initial", "outstanding"]},
    {"key": "IN_REVIEW", "label": "In Review", "color": "#3b82f6", "report_group": "open",
     "roles": ["outstanding", "notify_reviewers"]},
    {"key": "VERIFIED", "label": "Confirmed", "color": "#8b5cf6", "report_group": "open",
     "roles": ["needs_peer_review", "no_self_attest", "evidence_locked"]},
    {"key": "REPORTED", "label": "Reported", "color": "#6366f1", "report_group": "open",
     "roles": ["no_self_attest", "evidence_locked"]},
    {"key": "REMEDIATED", "label": "Fix Pending Retest", "color": "#f59e0b", "report_group": "progress",
     "roles": ["no_self_attest", "remediation_target"]},
    {"key": "CLOSED", "label": "Closed – Fixed", "color": "#10b981", "report_group": "remediated",
     "roles": ["no_self_attest", "resolved", "fixed"]},
    {"key": "RISK_ACCEPTED", "label": "Risk Accepted", "color": "#14b8a6", "report_group": "accepted",
     "roles": ["resolved"]},
    {"key": "WITHDRAWN", "label": "Withdrawn", "color": "#94a3b8", "report_group": "open",
     "roles": ["excluded"]},
)


class FindingStatusConfigError(ValueError):
    """A status configuration that breaks a role invariant."""


def check_finding_status_config(rows) -> None:
    """Raise FindingStatusConfigError when ``rows`` (dicts or objects with
    key / roles / report_group) break an invariant. Called before every
    admin change is committed, against the would-be configuration."""
    def get(r, k):
        return r[k] if isinstance(r, dict) else getattr(r, k)

    holders: dict[str, list[str]] = {role: [] for role in FINDING_ROLES}
    for r in rows:
        for role in get(r, "roles") or []:
            if role not in FINDING_ROLES:
                raise FindingStatusConfigError(f"Unknown role '{role}'")
            holders[role].append(get(r, "key"))
        if get(r, "report_group") not in FINDING_REPORT_GROUPS:
            raise FindingStatusConfigError(f"Unknown report group '{get(r, 'report_group')}'")

    for role in sorted(FINDING_REQUIRED_ROLES):
        if not holders[role]:
            raise FindingStatusConfigError(f"Some status must have the '{role}' role")
    for role in sorted(FINDING_SINGLE_ROLES | FINDING_AT_MOST_ONE_ROLES):
        if len(holders[role]) > 1:
            raise FindingStatusConfigError(
                f"Only one status can have the '{role}' role (now: {', '.join(holders[role])})")

    def s(role):
        return set(holders[role])
    if not s("fixed") <= s("resolved"):
        raise FindingStatusConfigError("The 'fixed' status must also be 'resolved'")
    if not s("needs_peer_review") <= s("no_self_attest"):
        raise FindingStatusConfigError(
            "A status that needs peer review must also be 'no_self_attest' (authors can't approve their own)")
    if s("outstanding") & s("resolved"):
        raise FindingStatusConfigError("A status can't be both 'outstanding' and 'resolved'")
    if s("excluded") & (s("fixed") | s("outstanding")):
        raise FindingStatusConfigError("An 'excluded' status can't be 'fixed' or 'outstanding'")
    if s("initial") & (s("needs_peer_review") | s("no_self_attest") | s("evidence_locked") | s("resolved") | s("excluded")):
        raise FindingStatusConfigError(
            "The initial status can't be gated, locked, resolved or excluded (new findings start there)")


class FindingStatuses:
    """The configured finding statuses and their roles, as loaded for one
    request. Keys are plain strings (``findings.status``)."""

    def __init__(self, rows):
        def get(r, k, default=None):
            return r.get(k, default) if isinstance(r, dict) else getattr(r, k, default)
        ordered = sorted(rows, key=lambda r: (get(r, "sort_order", 0) or 0, get(r, "key")))
        self.keys: tuple[str, ...] = tuple(get(r, "key") for r in ordered)
        self._label = {get(r, "key"): get(r, "label") for r in ordered}
        self._color = {get(r, "key"): get(r, "color") for r in ordered}
        self._group = {get(r, "key"): get(r, "report_group") or "open" for r in ordered}
        self._roles = {get(r, "key"): frozenset(get(r, "roles") or ()) for r in ordered}

    def with_role(self, role: str) -> frozenset[str]:
        assert role in FINDING_ROLES, role
        return frozenset(k for k in self.keys if role in self._roles[k])

    def has_role(self, key, role: str) -> bool:
        return role in self._roles.get(_key(key), ())

    def __contains__(self, key) -> bool:
        return _key(key) in self._label

    def label(self, key) -> str:
        k = _key(key)
        return self._label.get(k) or (k or "")

    def report_label(self, key) -> str:
        """The status as a report shows it to the client. A status the team is
        still working in (the initial status, or any 'outstanding' one: Draft,
        In Review by default) reads "Open": its internal label ("Draft") made
        clients think the report itself was unfinished. Every other status
        shows its configured label (Confirmed, Fix Pending Retest, Risk
        Accepted...). An unknown or empty status reads "Open" too."""
        k = _key(key)
        if not k or k not in self._label or self.has_role(k, "initial") or self.has_role(k, "outstanding"):
            return "Open"
        return self.label(k)

    def report_group(self, key) -> str:
        """open / progress / remediated / accepted; unknown reads as open."""
        return self._group.get(_key(key), "open")

    def _one(self, role):
        found = self.with_role(role)
        return next(iter(found)) if found else None

    initial = property(lambda self: self._one("initial") or "OPEN")
    fixed_key = property(lambda self: self._one("fixed"))
    remediation_target = property(lambda self: self._one("remediation_target"))
    outstanding = property(lambda self: self.with_role("outstanding"))
    resolved = property(lambda self: self.with_role("resolved"))
    fixed = property(lambda self: self.with_role("fixed"))
    excluded = property(lambda self: self.with_role("excluded"))
    needs_peer_review = property(lambda self: self.with_role("needs_peer_review"))
    no_self_attest = property(lambda self: self.with_role("no_self_attest"))
    evidence_locked = property(lambda self: self.with_role("evidence_locked"))


def _key(value):
    return getattr(value, "value", value)


#: The defaults, for code with no database at hand (report unit tests).
DEFAULT_FINDING_STATUSES = FindingStatuses(
    [{**d, "sort_order": i} for i, d in enumerate(FINDING_STATUS_DEFAULTS, 1)])


async def finding_statuses(db) -> FindingStatuses:
    """The configured finding statuses. One small query per call: the table
    holds a handful of rows, and reading it per request means an admin's
    change applies on every worker at once."""
    from sqlalchemy import select
    from models.finding_status import FindingStatusDef
    rows = (await db.execute(select(FindingStatusDef))).scalars().all()
    return FindingStatuses(rows) if rows else DEFAULT_FINDING_STATUSES


# ── Test case detection results (admin-configurable, table detection_results) ──

#: What a detection result means for stats and reports.
DETECTION_OUTCOMES: dict[str, str] = {
    "detected": "The blue team caught it.",
    "partial": "Caught in part, late, or without the full picture.",
    "missed": "Not detected.",
    "not_assessed": "No detection verdict yet.",
}
#: The column's database default; a protected row (renamable, not deletable).
DETECTION_DEFAULT_KEY = "NOT_ASSESSED"
DETECTION_RESULT_DEFAULTS: tuple[dict, ...] = (
    {"key": "DETECTED", "label": "Detected", "color": "#10b981", "outcome": "detected"},
    {"key": "PARTIAL", "label": "Partially Detected", "color": "#f59e0b", "outcome": "partial"},
    {"key": "NOT_DETECTED", "label": "Not Detected", "color": "#ef4444", "outcome": "missed"},
    {"key": "NOT_ASSESSED", "label": "Not Assessed", "color": "#64748b", "outcome": "not_assessed"},
)


class DetectionResults:
    """The configured detection results, as loaded for one request."""

    def __init__(self, rows):
        def get(r, k, default=None):
            return r.get(k, default) if isinstance(r, dict) else getattr(r, k, default)
        ordered = sorted(rows, key=lambda r: (get(r, "sort_order", 0) or 0, get(r, "key")))
        self.keys: tuple[str, ...] = tuple(get(r, "key") for r in ordered)
        self._label = {get(r, "key"): get(r, "label") for r in ordered}
        self._outcome = {get(r, "key"): get(r, "outcome") or "not_assessed" for r in ordered}

    def __contains__(self, key) -> bool:
        return key in self._label

    def label(self, key) -> str:
        return self._label.get(key) or (key or "")

    def outcome(self, key) -> str:
        """detected / partial / missed / not_assessed; unknown reads as not assessed."""
        return self._outcome.get(key, "not_assessed")

    def with_outcome(self, outcome: str) -> frozenset[str]:
        assert outcome in DETECTION_OUTCOMES, outcome
        return frozenset(k for k in self.keys if self._outcome[k] == outcome)


DEFAULT_DETECTION_RESULTS = DetectionResults(
    [{**d, "sort_order": i} for i, d in enumerate(DETECTION_RESULT_DEFAULTS, 1)])


async def detection_results(db) -> DetectionResults:
    """The configured detection results (one small query, like finding_statuses)."""
    from sqlalchemy import select
    from models.detection_result import DetectionResultDef
    rows = (await db.execute(select(DetectionResultDef))).scalars().all()
    return DetectionResults(rows) if rows else DEFAULT_DETECTION_RESULTS
