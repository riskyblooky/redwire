"""What each record status *means*, in one place.

Code asks for a role ("is this status evidence-locked?", "which statuses count
as resolved?") instead of comparing against a status value. Today the roles
are fixed sets over the status enums; when statuses become admin-configurable
(docs/configurable-statuses.md) these become per-status bindings read from
the database, and the call sites stay as they are.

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
from models.finding import FindingStatus as F

# ── Findings ────────────────────────────────────────────────────────────

#: Status a new or imported finding starts in.
FINDING_INITIAL = F.OPEN
#: Still being worked on by the team.
FINDING_OUTSTANDING = frozenset({F.OPEN, F.IN_REVIEW})
#: Entering one of these needs the peer-review approvals (when enabled).
FINDING_NEEDS_PEER_REVIEW = frozenset({F.VERIFIED})
#: The finding's author can't move it into these themselves (two-person rule).
FINDING_NO_SELF_ATTEST = frozenset({F.VERIFIED, F.REMEDIATED, F.CLOSED})
#: Evidence can't be added, changed or removed (chain of custody).
FINDING_EVIDENCE_LOCKED = frozenset({F.VERIFIED})
#: Finished with: no further action expected.
FINDING_RESOLVED = frozenset({F.CLOSED})
#: Actually fixed (retest passed): MTTR and remediation rate count these.
FINDING_FIXED = frozenset({F.CLOSED})
#: Where "every affected asset is remediated" suggests moving the finding.
FINDING_REMEDIATION_TARGET = F.REMEDIATED
#: The report's status groups (interactive report pills, PDF "fixed" count).
FINDING_REPORT_GROUP = {
    F.OPEN: "open",
    F.IN_REVIEW: "open",
    F.VERIFIED: "open",
    F.REMEDIATED: "progress",
    F.CLOSED: "remediated",
}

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
    if isinstance(statuses, (F, E, C)):
        return [statuses.value]
    return sorted(s.value for s in statuses)


def _coerce(enum_cls, value):
    if value is None or isinstance(value, enum_cls):
        return value
    try:
        return enum_cls(str(getattr(value, "value", value)).upper())
    except ValueError:
        return None


def finding_report_group(status) -> str:
    """The report status group for a finding status (open / progress /
    remediated); an unknown or legacy value reads as open."""
    return FINDING_REPORT_GROUP.get(_coerce(F, status), "open")


def cleanup_report_group(status) -> str:
    """The report pill for a cleanup status; an unknown value reads as open."""
    return CLEANUP_REPORT_GROUP.get(_coerce(C, status), "open")


def is_finding_resolved(status) -> bool:
    return _coerce(F, status) in FINDING_RESOLVED


def is_finding_fixed(status) -> bool:
    return _coerce(F, status) in FINDING_FIXED


#: The one status the built-in "Remediation Rate" widget counts (a widget
#: filter holds one value). Kept equal to the single FINDING_FIXED status.
(_fixed,) = FINDING_FIXED
FINDING_FIXED_KEY = _fixed.value
