"""The marks inventory (docs/report-engine-weasyprint.md 6.3 item 4): every
mark token on every page of a PDF with the text next to it, attributed to the
portion it marks, and what the content model says must be marked.

Pure helpers, no pytest: used by ``tests/test_paged_marking.py`` (the gate)
and by ``scripts/report_compare.py`` (the engine comparison tool).

pypdf can return very small text letter-spaced ("D i s t r i b u t i o n"),
so comparisons squash whitespace (``_sq``).
"""

from __future__ import annotations

import re
from collections import Counter

from tests.report_factories import pdf_pages_text


def _sq(s: str) -> str:
    """Whitespace removed (small text can extract letter-spaced)."""
    return re.sub(r"\s+", "", s)


# Structural headings the engines print, squashed and lower-case → label.
_STRUCTURAL = {"tableofcontents": "contents", "contents": "contents", "findingssummary": "findings summary",
               "severitydistribution": "severity distribution", "detailedfindings": "detailed findings",
               "riskoverview": "risk overview", "attackgraph": "attack graph",
               "testcasedetails": "test case details", "artifactdetails": "artifact details"}
# A table's mark strip sits straight above its header row.
_TABLE_HEADS = {"reftitle": "table:findings", "#testcase": "table:testcases", "artifacttype": "table:cleanup"}


def _mark_regex(doc) -> re.Pattern:
    """Inline tokens under the document's profile (IC style), squashed."""
    abbrs = sorted((lvl.get("abbreviation") for lvl in doc.marking._ordered), key=len, reverse=True)
    return re.compile(r"\((?:%s)(?://[^()]*)?\)" % "|".join(re.escape(a) for a in abbrs))


def _labels(doc) -> list[tuple[str, str]]:
    """(squashed lower text, portion label), longest text first."""
    out = [(k, f"heading:{v}") for k, v in _STRUCTURAL.items()]
    out += [(_sq(s.title).lower(), f"section:{s.title.lower()}") for s in doc.sections]
    out += [(_sq(f.title).lower(), f"finding:{f.ref}") for f in doc.findings]
    out += [(_sq(e.description).lower(), f"evidence:{e.description}") for f in doc.findings for e in f.evidence]
    out += [(_sq(t.title).lower(), f"testcase:{t.title}") for t in doc.testcases]
    out += [(_sq(e.description).lower(), f"evidence:{e.description}") for t in doc.testcases
            for e in getattr(t, "evidence", [])]
    out += [(_sq(c.title).lower(), f"cleanup:{c.title}") for c in doc.cleanup]
    return sorted(out, key=lambda p: len(p[0]), reverse=True)


def _attribute(after: str, doc, labels) -> str:
    a = after.lower()
    refs = {f.ref.lower(): f.ref for f in doc.findings}
    for head, label in _TABLE_HEADS.items():
        if a.startswith(head) or a.startswith("mark" + head):
            return label
    # An aggregate's strip (the engagement default): the severity chart
    # ("CRITICAL1HIGH1", "1Critical1High") or the risk card ("CriticalCVSS").
    if re.match(r"\d*critical", a):
        return "aggregate"
    # A strip straight above a marked heading: "(S)F01(S)Title",
    # "(C)1(C)Kerberoasting", "(C)1.(C)Implant".
    m = re.match(r"(f\d+|[\d.]+)?\([^()]*\)", a)
    if m:
        if m.group(1) and m.group(1) in refs:
            return f"strip:{refs[m.group(1)]}"
        inner = _attribute(after[m.end():], doc, labels)
        return f"strip:{inner}" if inner != "unattributed" else inner
    # A per-row cell: "(S)F01Title".
    m = re.match(r"(f\d+)", a)
    if m and m.group(1) in refs:
        a = a[m.end():]
    # Evidence: "(S)Figure1.Caption", "(S)Attachment:file(desc)", "Attachment:(S)desc".
    a = re.sub(r"^figure\d+\.", "", a)
    if a.startswith("attachment:") or a.startswith("imagenotavailable:"):
        for text, label in labels:
            if label.startswith("evidence:") and text and text in a[:120]:
                return label
    a = re.sub(r"^[\d.]+(?=[a-z])", "", a)          # a test case or cleanup number
    for text, label in labels:
        if text and a.startswith(text):
            return label
    return "unattributed"


def marks_inventory(pdf, doc) -> list[tuple[str, str, int]]:
    """Every mark token on every page: (portion, mark, page). The portion is
    worked out from the text next to the token; tokens whose neighbours name
    nothing (bottom strips, image overlays) are ``unattributed``."""
    rx, labels = _mark_regex(doc), _labels(doc)
    out = []
    for pno, text in enumerate(pdf_pages_text(pdf), 1):
        s = _sq(text)
        for m in rx.finditer(s):
            portion = _attribute(s[m.end():m.end() + 160], doc, labels)
            out.append((portion, m.group(0), pno))
    return out


def expected_marks(doc) -> Counter:
    """What the content model says must be marked, and at least how often:
    (portion, mark) → minimum count."""
    want = Counter()
    tops = any(a.startswith("TOP") for a in doc.marking.table_anchors)
    for s in doc.sections:
        want[(f"section:{s.title.lower()}", _sq(s.heading_mark.token))] = 1
    want[("heading:contents", _sq(doc.structural_mark.token))] = 1
    if doc.findings:
        want[("heading:findings summary", _sq(doc.structural_mark.token))] = 1
    for f in doc.findings:
        # Contents entry, summary row, detail heading.
        want[(f"finding:{f.ref}", _sq(f.mark.token))] = 3
        if tops:
            want[(f"strip:{f.ref}", _sq(f.mark.token))] = 1
        for e in f.evidence:
            want[(f"evidence:{e.description}", _sq(e.mark.token))] = 1
    for t in doc.testcases:
        want[(f"testcase:{t.title}", _sq(t.mark.token))] = 1
        if tops:                                   # its detail block, marked as a table
            want[(f"strip:testcase:{t.title}", _sq(t.mark.token))] = 1
        for e in getattr(t, "evidence", []):       # its evidence, as a finding's
            want[(f"evidence:{e.description}", _sq(e.mark.token))] = 1
    for c in doc.cleanup:
        want[(f"cleanup:{c.title}", _sq(c.mark.token))] = 1
        if tops:
            want[(f"strip:cleanup:{c.title}", _sq(c.mark.token))] = 1
    if tops and doc.findings:
        want[("aggregate", _sq(doc.default_mark.token))] = 1
    if tops:
        for label, items in (("table:findings", doc.findings), ("table:testcases", doc.testcases),
                             ("table:cleanup", doc.cleanup)):
            if items:
                want[(label, _sq(doc.table_mark([i.mark for i in items]).token))] = 1
    return want


def _missing(inventory, want: Counter) -> list:
    have = Counter((p, m) for p, m, _ in inventory)
    return sorted((k, n, have.get(k, 0)) for k, n in want.items() if have.get(k, 0) < n)


# Differences between the two engines' inventories (as sets of (portion,
# mark)) that are by design, each with its reason.
ALLOWED_DIFFERENCES = {
    # ReportLab prints the test cases only as detail blocks; the paged engine
    # adds a test case table, which carries its table mark like every table.
    ("paged-only", "table:testcases"): "the paged engine has a test case table; ReportLab has none",
    # Sub-headings only the paged engine prints, marked by the static
    # heading rule like every structural heading.
    ("paged-only", "heading:test case details"): "paged sub-heading above the test case detail blocks",
    ("paged-only", "heading:artifact details"): "paged sub-heading above the cleanup detail blocks",
}


def inventory_diff(reportlab_inventory, paged_inventory) -> list[tuple[str, str, str]]:
    """(side, portion, mark) for every (portion, mark) only one engine's
    inventory has, attributed ones only; compare with ALLOWED_DIFFERENCES."""
    rl = {(p, m) for p, m, _ in reportlab_inventory}
    pg = {(p, m) for p, m, _ in paged_inventory}
    out = [("reportlab-only", p, m) for p, m in sorted(rl - pg)] + [("paged-only", p, m) for p, m in sorted(pg - rl)]
    return [d for d in out if d[1] != "unattributed"]
