"""Which findings a layout lets into a report (the disclosure rule).

docs/report-engine-weasyprint.md 9.3: a finding is in the document only if
some ``findings_summary`` or ``finding_details`` block's filters admit it.
A finding no block admits is out of everything: counts, the risk overview,
the attack narrative, a test case's linked findings, the banner, every
format. ``content.build_report_document`` applies the union before anything
else; the paged view then applies each block's own filter to choose what
that block prints.

Plain functions over plain data (no pydantic, no ORM): the paged render
process imports this too.
"""
from __future__ import annotations

from typing import Iterable, Optional

SEVERITIES = ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO')
STATUS_GROUPS = ('open', 'progress', 'remediated', 'accepted')
FINDING_BLOCKS = ('findings_summary', 'finding_details')


def admits(options: Optional[dict], severity: str, status_group: str) -> bool:
    """Whether one finding block (its resolved options) admits a finding.
    A filter that is absent admits everything (``findings_summary`` has no
    status filter)."""
    opts = options or {}
    sev = opts.get('severities')
    grp = opts.get('status_groups')
    if sev is not None and str(severity or '').upper() not in sev:
        return False
    if grp is not None and str(status_group or '') not in grp:
        return False
    return True


def admits_any(finding_block_options: Iterable[Optional[dict]], severity: str, status_group: str) -> bool:
    """The union: admitted by at least one finding block."""
    return any(admits(o, severity, status_group) for o in finding_block_options)
