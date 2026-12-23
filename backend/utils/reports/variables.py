"""Variables in report text (docs/report-engine-weasyprint.md 9.4).

``{{ engagement.name }}``, ``{{ counts.critical }}`` and the like in a text
block (its own text or a library item's), the cover title and subtitle and
the header / footer zones are filled in when the report is generated, in
every format.

The resolver is ``utils/template_variables.resolve_text``: a token is
replaced only when its name is on the whitelist below, in one pass, with the
value escaped for markdown (plain text for the cover and the zones), never
evaluated. An unknown name, and a variable with no value in this report,
is listed by pre-flight (``unknown_variable``) and prints as nothing in the
generated document (every format), so no ``{{ nope.thing }}`` reaches the
client; the block preview, which only the author sees, keeps it as typed
(``ReportDocument.show_unresolved``). Braces around something that is not
a variable name (``{{7*7}}`` in a write-up) are always kept.

The names are the Word templates' variables (``word/variables.py``) and
their values are read from the same serialised context
(``word/context.serialize_report``), so one name means one thing in every
format and the counts are counts of what the document holds (the
disclosure rule: a finding no block admits is in no count). ``counts.critical``
... are flat aliases of the Word context's ``counts.severity`` dictionary,
added to the Word list too (``tests/test_docx_templates.py`` keeps the two
equal).
"""
from __future__ import annotations

from typing import Optional

from utils.template_variables import resolve_text

# (name, group, description, example), in the editor's Insert variable order.
VARIABLES: list[tuple[str, str, str, str]] = [
    ("report.title", "Report", "Report title (the theme's cover title, else the default).", "Red Team Assessment Report"),
    ("report.subtitle", "Report", "Cover subtitle from the theme.", "External and internal assessment"),
    ("report.date", "Report", "Generation date, long form.", "21 December 2026"),
    ("report.date_iso", "Report", "Generation date, ISO 8601.", "2026-12-21"),
    ("report.version", "Report", "The report's version (set when generating).", "1.0"),
    ("report.ref", "Report", "The report's reference (set when generating).", "RW-2026-014"),
    ("report.status", "Report", "Draft or Final: a report generated as a draft (watermarked) is a Draft.", "Draft"),
    ("engagement.name", "Engagement", "Engagement name.", "Operation Nightfall"),
    ("engagement.client", "Engagement", "Client name as recorded on the engagement.", "ACME Corp"),
    ("engagement.type", "Engagement", "Engagement type.", "Red Team"),
    ("engagement.start_date", "Engagement", "Start date, long form.", "3 November 2026"),
    ("engagement.end_date", "Engagement", "End date, long form.", "28 November 2026"),
    ("client.name", "Client", "Linked client's name (the engagement's client name when none is linked).", "ACME Corp"),
    ("client.contact_name", "Client", "Linked client's contact.", "Jane Doe"),
    ("history.previous_engagement", "History", "The latest earlier engagement of the client with findings reviewed or linked here.", "Q2 External Test"),
    ("history.previous_date", "History", "When that engagement started, long form.", "2 June 2026"),
    ("history.still_open", "History", "Its findings still open.", "3"),
    ("history.refound", "History", "Its findings fixed since and found again.", "1"),
    ("history.partially_fixed", "History", "Its findings partially fixed.", "1"),
    ("history.fixed", "History", "Its findings verified fixed in this engagement.", "2"),
    ("history.not_retested", "History", "Its findings not tested in this engagement.", "0"),
    ("history.repeat", "History", "Repeat findings: this report's findings reported in an earlier engagement (still open, re-found or partially fixed).", "5"),
    ("history.reviewed", "History", "Its findings with an outcome recorded.", "7"),
    ("marking.banner", "Marking", "Banner text: the highest classification in the report.", "SECRET//NOFORN"),
    ("marking.distribution_statement", "Marking", "Distribution statement from the marking profile.",
     "Distribution authorized to ACME only."),
    ("counts.findings", "Counts", "Findings in the report.", "6"),
    ("counts.critical", "Counts", "Critical findings in the report.", "1"),
    ("counts.high", "Counts", "High findings in the report.", "2"),
    ("counts.medium", "Counts", "Medium findings in the report.", "0"),
    ("counts.low", "Counts", "Low findings in the report.", "3"),
    ("counts.info", "Counts", "Informational findings in the report.", "0"),
    ("counts.open", "Counts", "Findings in the report that are open.", "5"),
    ("counts.remediated", "Counts", "Findings in the report that are remediated.", "1"),
    ("counts.testcases.total", "Counts", "Test cases in the report.", "12"),
    ("counts.testcases.passed", "Counts", "Attacks that succeeded.", "7"),
    ("counts.testcases.failed", "Counts", "Attacks that were blocked.", "3"),
    ("counts.testcases.detected", "Counts", "Test cases the blue team detected.", "4"),
    ("counts.testcases.missed", "Counts", "Test cases the blue team did not detect.", "4"),
]
NAMES = frozenset(v[0] for v in VARIABLES)


def catalogue() -> list[dict]:
    """``GET /report-variables``: the editor's Insert variable menu."""
    return [{"name": n, "group": g, "description": d, "example": e} for n, g, d, e in VARIABLES]


def _lookup(ctx: dict, name: str):
    node = ctx
    for part in name.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def values_from_context(ctx: dict) -> dict[str, Optional[str]]:
    """Each report variable's value from the serialised report context
    (``serialize_report``'s output): a string, or None when it has none
    (an empty text: left as typed and listed). Numbers always have one."""
    out: dict[str, Optional[str]] = {}
    for name in NAMES:
        v = _lookup(ctx, name)
        if isinstance(v, bool) or v is None:
            out[name] = None
        elif isinstance(v, (int, float)):
            out[name] = str(v)
        else:
            out[name] = str(v).strip() or None
    return out


def resolve(text: Optional[str], values: dict[str, Optional[str]], *, rich: bool = True, blank: bool = False):
    """``template_variables.Resolution`` for report text: ``rich`` for
    markdown (text blocks), plain for the cover and the zones. ``blank``:
    an unknown or empty variable prints as nothing (the document)."""
    return resolve_text(text, values, rich=rich, names=NAMES, blank_unresolved=blank)


def issues(text: Optional[str], values: Optional[dict[str, Optional[str]]] = None) -> tuple[list[str], list[str]]:
    """(unknown, unavailable) variable names in ``text``. Without ``values``
    (pre-flight before a theme or report reference is chosen) only unknown
    names are reported; a name missing from ``values`` counts as having one."""
    if not text or "{{" not in text:
        return [], []
    probe = {n: "x" for n in NAMES}
    if values:
        probe.update({k: v for k, v in values.items() if k in NAMES})
    r = resolve(text, probe)
    return r.unknown, r.unavailable
