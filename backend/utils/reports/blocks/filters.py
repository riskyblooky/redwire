"""Which findings a layout lets into a report (the disclosure rule).

docs/report-engine-weasyprint.md 9.3: a finding is in the document only if
some ``findings_summary`` or ``finding_details`` block's filters admit it.
A finding no block admits is out of everything: counts, the risk overview,
the attack narrative, a test case's linked findings, the banner, every
format. ``content.build_report_document`` applies the union before anything
else; the paged view then applies each block's own filter to choose what
that block prints.

Counting (user decision 2026-12-22): a layout with **no** finding block at
all (a letter, an executive brief made of text and key facts) is
*count-only*. It holds no finding (no title, asset, evidence, mention
target, attack narrative or issued number), but the count-only parts
(``key_facts``, the ``risk_overview`` figures and the ``counts.*``
variables) count every finding picked for the report: the generate
request's selection, excluded statuses (Withdrawn) already gone. Only
severity and status reach them (``content.CountedFinding``). A layout with
a finding block keeps counting the union of its filters.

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


def count_only(finding_block_options) -> bool:
    """Whether a layout (its finding blocks' options) is count-only: no
    finding block at all, so counts are of the whole selection and nothing
    else about a finding is printed."""
    return not list(finding_block_options or [])
