"""utils/status_roles: the agreed meaning of each status (2026-12-02), and a
guard that routers / utils ask for a role instead of naming a status."""

import ast
from pathlib import Path

import pytest

from models.cleanup_artifact import CleanupArtifactStatus as C
from models.engagement import EngagementStatus as E
from models.finding import FindingStatus as F
from utils import status_roles as R


D = R.DEFAULT_FINDING_STATUSES


def test_finding_default_definitions():
    assert D.initial == "OPEN"
    assert D.outstanding == {"OPEN", "IN_REVIEW"}
    assert D.resolved == {"CLOSED", "RISK_ACCEPTED"}
    assert D.fixed == {"CLOSED"} and D.fixed_key == "CLOSED"
    assert D.excluded == {"WITHDRAWN"}
    assert D.remediation_target == "REMEDIATED"
    # Fix Pending Retest is neither resolved nor fixed.
    assert "REMEDIATED" not in D.resolved | D.fixed
    assert D.keys == ("OPEN", "IN_REVIEW", "VERIFIED", "REPORTED", "REMEDIATED", "CLOSED",
                      "RISK_ACCEPTED", "WITHDRAWN")
    assert D.label("REMEDIATED") == "Fix Pending Retest" and D.label("GONE") == "GONE"
    # Every built-in key is a FindingStatus member (seeds and tests use it).
    assert set(D.keys) == {s.value for s in F}


def test_finding_default_security_roles():
    assert D.evidence_locked == {"VERIFIED", "REPORTED"}
    assert D.needs_peer_review == {"VERIFIED"}
    assert D.no_self_attest == {"VERIFIED", "REPORTED", "REMEDIATED", "CLOSED"}


@pytest.mark.parametrize("status,group", [
    ("OPEN", "open"), ("VERIFIED", "open"), ("REMEDIATED", "progress"), ("CLOSED", "remediated"),
    ("RISK_ACCEPTED", "accepted"), (F.CLOSED, "remediated"), ("FALSE_POSITIVE", "open"), (None, "open"),
])
def test_finding_report_group(status, group):
    assert D.report_group(status) == group


def test_defaults_satisfy_the_invariants():
    R.check_finding_status_config(R.FINDING_STATUS_DEFAULTS)


def _cfg(**changes):
    rows = [dict(d) for d in R.FINDING_STATUS_DEFAULTS]
    for key, roles in changes.items():
        next(r for r in rows if r["key"] == key)["roles"] = roles
    return rows


@pytest.mark.parametrize("changes,msg", [
    ({"OPEN": ["outstanding"]}, "'initial'"),                                   # no initial
    ({"IN_REVIEW": ["outstanding", "initial"]}, "Only one status"),            # two initials
    ({"VERIFIED": ["no_self_attest", "evidence_locked"]}, "needs_peer_review"),  # gate unbound
    ({"VERIFIED": ["needs_peer_review", "evidence_locked"]}, "no_self_attest"),  # gate without 2-person
    ({"VERIFIED": ["needs_peer_review", "no_self_attest"], "REPORTED": ["no_self_attest"]}, "evidence_locked"),
    ({"CLOSED": ["no_self_attest", "fixed"]}, "'fixed' status must also be 'resolved'"),
    ({"IN_REVIEW": ["outstanding", "resolved"]}, "both 'outstanding' and 'resolved'"),
    ({"OPEN": ["initial", "outstanding", "evidence_locked"]}, "initial status"),
    ({"WITHDRAWN": ["excluded", "outstanding"]}, "'excluded'"),
    ({"WITHDRAWN": ["bogus"]}, "Unknown role"),
    ({"IN_REVIEW": ["outstanding", "remediation_target"]}, "Only one status"),
])
def test_invariants_refuse_broken_configs(changes, msg):
    with pytest.raises(R.FindingStatusConfigError, match=msg):
        R.check_finding_status_config(_cfg(**changes))


def test_migration_seeds_the_same_defaults():
    """The migrations keep a frozen copy of the defaults; today they match."""
    import importlib.util
    path = next(Path(__file__).parents[1].glob("alembic/versions/*_e4b8d2f6a1c9_*.py"))
    spec = importlib.util.spec_from_file_location("m_e4b8", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # ...plus the role a6d1f4b8c2e7 adds to In Review.
    path = next(Path(__file__).parents[1].glob("alembic/versions/*_a6d1f4b8c2e7_*.py"))
    spec = importlib.util.spec_from_file_location("m_a6d1", path)
    later = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(later)
    seeded = [(k, lbl, c, g, list(roles) + ([later.NOTIFY_ROLE] if k == later.NOTIFY_STATUS else []))
              for k, lbl, c, g, roles in m._DEFAULTS]
    assert seeded == [
        (d["key"], d["label"], d["color"], d["report_group"], d["roles"]) for d in R.FINDING_STATUS_DEFAULTS]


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
    assert R.values(R.ENGAGEMENT_INITIAL) == ["SCOPING"]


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


# OPEN / CLOSED also name port, thread and template states, so only the
# finding-specific keys are checked.
_FINDING_KEYS = {"IN_REVIEW", "VERIFIED", "REPORTED", "REMEDIATED", "RISK_ACCEPTED", "WITHDRAWN"}


def test_no_finding_status_key_literals():
    """Finding statuses are configurable: routers and utils name roles, never
    a status key (only the defaults in utils/status_roles do)."""
    root = Path(__file__).resolve().parent.parent
    bad = []
    for path in [*root.glob("routers/*.py"), *root.glob("utils/**/*.py")]:
        rel = path.relative_to(root).as_posix()
        if rel == "utils/status_roles.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and node.value in _FINDING_KEYS:
                bad.append(f"{rel}:{node.lineno} {node.value!r}")
    assert not bad, bad
