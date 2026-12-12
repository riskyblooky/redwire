"""Lifecycle timestamps for findings and test cases, in one place.

Every path that sets a finding's status (create, update, version restore,
scan import, engagement import, a status deleted with its findings moved)
goes through ``set_finding_status`` (one object) or
``finding_status_move_values`` (a bulk UPDATE), so ``status_changed_at`` and
``closed_at`` can't drift from the status:

- ``status_changed_at``: the last status transition; creation counts.
- ``closed_at``: when the finding last entered a *resolved* status
  (utils/status_roles: Closed – Fixed, Risk Accepted). Moving between two
  resolved statuses keeps it; moving back out clears it. MTTR is
  ``closed_at - created_at`` over the *fixed* status.

Test cases: ``executed_at`` is when a result was first recorded (executed,
or a detection verdict other than "not assessed"). Later edits keep it; it is
cleared only when the test case goes back to having no result at all.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from utils.status_roles import DETECTION_DEFAULT_KEY, FindingStatuses
from utils.timeutil import utcnow


def set_finding_status(finding, new_status: str, statuses: FindingStatuses, *,
                       now: Optional[datetime] = None, is_new: bool = False) -> bool:
    """Set ``finding.status`` and stamp the lifecycle timestamps. ``is_new``
    for a finding being created (its status is its first). Returns whether
    the status changed (always True when new)."""
    old = None if is_new else finding.status
    finding.status = new_status
    if not is_new and old == new_status:
        return False
    now = now or utcnow()
    finding.status_changed_at = now
    if new_status in statuses.resolved:
        if is_new or old not in statuses.resolved or finding.closed_at is None:
            finding.closed_at = now
    else:
        finding.closed_at = None
    return True


def finding_status_move_values(old_status: str, new_status: str, statuses: FindingStatuses, *,
                               now: Optional[datetime] = None) -> dict:
    """``.values(...)`` for a bulk ``UPDATE findings SET status = new WHERE
    status = old``: every row makes the same transition, so the timestamps
    follow from the two keys alone."""
    if old_status == new_status:
        return {"status": new_status}
    now = now or utcnow()
    values = {"status": new_status, "status_changed_at": now}
    was, will = old_status in statuses.resolved, new_status in statuses.resolved
    if will and not was:
        values["closed_at"] = now
    elif was and not will:
        values["closed_at"] = None
    return values


def testcase_has_result(is_executed, detection_result) -> bool:
    """A result is recorded: executed, or a detection verdict given."""
    return bool(is_executed) or (detection_result not in (None, DETECTION_DEFAULT_KEY))


def stamp_testcase_execution(testcase, *, now: Optional[datetime] = None) -> None:
    """Call after the test case's fields are set (create, update, restore,
    import). Stamps ``executed_at`` the first time a result exists."""
    has = testcase_has_result(testcase.is_executed, testcase.detection_result)
    if has and testcase.executed_at is None:
        testcase.executed_at = now or utcnow()
    elif not has:
        testcase.executed_at = None


def fill_missing_close_times(finding, statuses: FindingStatuses) -> None:
    """For a finding imported with a status but no timestamps (an engagement
    archive from before these columns existed): best available values, the
    record's own updated_at, else its created_at, else now."""
    fallback = finding.updated_at or finding.created_at or utcnow()
    if finding.status_changed_at is None:
        finding.status_changed_at = fallback
    if finding.status in statuses.resolved:
        if finding.closed_at is None:
            finding.closed_at = fallback
    else:
        finding.closed_at = None
