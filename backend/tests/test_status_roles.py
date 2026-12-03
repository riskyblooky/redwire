"""utils/status_roles: the agreed meaning of each status (2026-12-02), and a
guard that routers / utils ask for a role instead of naming a status."""

import ast
from pathlib import Path

import pytest

from models.cleanup_artifact import CleanupArtifactStatus as C
from models.engagement import EngagementStatus as E
from models.finding import FindingStatus as F
from utils import status_roles as R


def test_finding_definitions():
    assert R.FINDING_OUTSTANDING == {F.OPEN, F.IN_REVIEW}
    assert R.FINDING_RESOLVED == {F.CLOSED}
    assert R.FINDING_FIXED == {F.CLOSED}
    # Fix Pending Retest is neither resolved nor fixed.
    assert F.REMEDIATED not in R.FINDING_RESOLVED | R.FINDING_FIXED
    assert R.FINDING_FIXED <= R.FINDING_RESOLVED
    assert not (R.FINDING_OUTSTANDING & R.FINDING_RESOLVED)
    assert R.FINDING_FIXED_KEY == "CLOSED"


def test_finding_security_roles():
    assert R.FINDING_EVIDENCE_LOCKED == {F.VERIFIED}
    assert R.FINDING_NEEDS_PEER_REVIEW == {F.VERIFIED}
    assert R.FINDING_NO_SELF_ATTEST == {F.VERIFIED, F.REMEDIATED, F.CLOSED}
    # Every status the peer-review gate guards is also one an author can't
    # self-attest into.
    assert R.FINDING_NEEDS_PEER_REVIEW <= R.FINDING_NO_SELF_ATTEST


@pytest.mark.parametrize("status,group", [
    (F.OPEN, "open"), (F.IN_REVIEW, "open"), (F.VERIFIED, "open"),
    (F.REMEDIATED, "progress"), (F.CLOSED, "remediated"),
    ("closed", "remediated"), ("REMEDIATED", "progress"), ("FALSE_POSITIVE", "open"), (None, "open"),
])
def test_finding_report_group(status, group):
    assert R.finding_report_group(status) == group


def test_every_finding_status_has_a_report_group():
    assert set(R.FINDING_REPORT_GROUP) == set(F)


def test_engagement_definitions():
    assert R.ENGAGEMENT_ACTIVE == {E.PLANNING, E.IN_PROGRESS, E.REPORTING}
    assert R.ENGAGEMENT_UPCOMING == {E.PROPOSED, E.SCOPING}
    neither = set(E) - R.ENGAGEMENT_ACTIVE - R.ENGAGEMENT_UPCOMING
    assert neither == {E.ON_HOLD, E.COMPLETED}
    assert R.ENGAGEMENT_PIPELINE in R.ENGAGEMENT_UPCOMING


def test_cleanup_definitions():
    assert R.CLEANUP_OUTSTANDING == {C.PENDING, C.PARTIALLY_CLEANED}
    assert set(R.CLEANUP_REPORT_GROUP) == set(C)
    assert R.cleanup_report_group(C.CLEANED) == "remediated"
    assert R.cleanup_report_group("PARTIALLY_CLEANED") == "progress"
    assert R.cleanup_report_group("Reverted") == "open"


def test_values_are_sorted_strings():
    assert R.values(R.ENGAGEMENT_ACTIVE) == ["IN_PROGRESS", "PLANNING", "REPORTING"]
    assert R.values(R.FINDING_INITIAL) == ["OPEN"]


_STATUS_ENUMS = {"FindingStatus", "EngagementStatus", "CleanupArtifactStatus"}
# The ladder lists the stages in order; that order is the behaviour.
_ALLOWED = {"utils/status_roles.py", "utils/engagement_status.py"}


def test_routers_and_utils_ask_for_roles_not_statuses():
    """`FindingStatus.VERIFIED` and friends appear only in utils/status_roles
    (and the engagement ladder); everything else asks for a role, so making
    statuses configurable doesn't mean hunting for comparisons."""
    root = Path(__file__).resolve().parent.parent
    bad = []
    for path in [*root.glob("routers/*.py"), *root.glob("utils/**/*.py")]:
        rel = path.relative_to(root).as_posix()
        if rel in _ALLOWED:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in _STATUS_ENUMS and node.attr.isupper()):
                bad.append(f"{rel}:{node.lineno} {node.value.id}.{node.attr}")
    assert not bad, bad
