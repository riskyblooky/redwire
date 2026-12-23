"""Every variable a Word report template can use, in one list.

``VARIABLES`` is the single source of truth. It drives:

- the API reference (``GET /report-docx-templates/variables``) and the
  reference panel on the Templates page (``reference()``);
- the sample context a template is validated against (``sample_context()``);
- ``tests/test_docx_templates.py``, which checks that the real serializer
  (``context.serialize_report``) produces exactly these paths.

Each entry is ``(path, type, description, example)``. A path is dotted; a
``[]`` suffix marks a list, whose element fields follow it
(``findings[].title``). Types:

- ``text`` / ``number`` / ``bool``  plain values;
- ``list[text]`` / ``dict``         plain containers (example given whole);
- ``list``                          a list of the entries under ``path[]``;
- ``rich``  author markdown, rendered as real Word content with
            ``{{p x }}`` on a paragraph of its own; ``x.text`` is the raw
            markdown, ``x.label`` its label, and ``{% if x %}`` tests
            whether it has any;
- ``list[rich]``  a list of rich fields;
- ``image`` an inline image (``{{ e.image }}`` inside a paragraph), or
            None when there is none;
- ``block`` a block's content (tables, figures, text) rendered as real Word
            content with ``{{p x }}`` on a paragraph of its own, as ``rich``;
            ``{% if x %}`` tests whether it has any.
"""

from __future__ import annotations

import copy
from typing import Any

# Markers the plain context uses for the two non-plain kinds. The render
# step (``render.py``) swaps them for live objects inside the sandboxed
# process; the serializer and the sample builder only ever produce dicts.
RICH = "$rich"
IMAGE = "$image"
BLOCK = "$block"
SAMPLE_IMAGE_KEY = "__sample__"


def rich(key: str, label: str, text: str) -> dict:
    """A rich (markdown) field in the plain context."""
    return {RICH: True, "key": key, "label": label, "text": text or ""}


def block_body(parts: list, tones: dict | None = None) -> dict:
    """A block's content in the plain context: its parts
    (``utils/reports/portable.py``) and the colours its tones print in
    (hex without '#')."""
    return {BLOCK: True, "parts": list(parts or []), "tones": dict(tones or {})}


def image_ref(key: str | None):
    """An image in the plain context: the key into the images map, or None."""
    return {IMAGE: key} if key else None


_SEV_ROWS = [
    {"severity": "CRITICAL", "label": "Critical", "count": 1, "color": "DC2626"},
    {"severity": "HIGH", "label": "High", "count": 2, "color": "EA580C"},
    {"severity": "MEDIUM", "label": "Medium", "count": 0, "color": "D97706"},
    {"severity": "LOW", "label": "Low", "count": 3, "color": "2563EB"},
    {"severity": "INFO", "label": "Info", "count": 0, "color": "64748B"},
]

_DESC_MD = ("The login form accepts **unlimited** password attempts.\n\n"
            "1. Browse to `/login`\n2. Submit a password list\n   - observe no lockout\n\n"
            "| Account | Result |\n| --- | --- |\n| admin | cracked |\n\n"
            "```\nhydra -l admin -P rockyou.txt target http-post-form\n```")

VARIABLES: list[tuple[str, str, str, Any]] = [
    # ── report ──────────────────────────────────────────────────────────────
    ("report.title", "text", "Report title (the theme's cover title, else the default).", "Red Team Assessment Report"),
    ("report.subtitle", "text", "Cover subtitle from the theme ('' when unset).", "External and internal assessment"),
    ("report.date", "text", "Generation date, long form.", "12 December 2026"),
    ("report.date_iso", "text", "Generation date, ISO 8601.", "2026-12-12"),
    ("report.version", "text", "Report version from the theme ('' when unset).", "1.0"),
    ("report.ref", "text", "Report reference from the theme ('' when unset).", "RW-2026-014"),
    ("report.status", "text", "Draft or Final: a report generated as a draft (watermarked) is a Draft.", "Draft"),
    ("report.layout", "text", "Name of the report layout used.", "Standard report"),
    ("report.parts", "list[text]", "The layout's structural blocks, by kind: any of cover, contents, risk_overview, "
     "attack_narrative. A template can test them, e.g. {% if 'contents' in report.parts %}.",
     ["contents", "cover", "risk_overview"]),

    # ── engagement and client ───────────────────────────────────────────────
    ("engagement.name", "text", "Engagement name.", "Operation Nightfall"),
    ("engagement.client", "text", "Client name as recorded on the engagement.", "ACME Corp"),
    ("engagement.type", "text", "Engagement type.", "Red Team"),
    ("engagement.status", "text", "Engagement status.", "Reporting"),
    ("engagement.start_date", "text", "Start date ('' when unset).", "3 November 2026"),
    ("engagement.end_date", "text", "End date ('' when unset).", "28 November 2026"),
    ("engagement.description", "rich", "Engagement description.", "Assess the **external** perimeter."),
    ("engagement.scope", "rich", "Scope.", "- 203.0.113.0/24\n- *.acme.example"),
    ("engagement.objectives", "rich", "Objectives.", "Obtain domain admin."),
    ("client.name", "text", "Linked client's name (the engagement's client name when none is linked).", "ACME Corp"),
    ("client.contact_name", "text", "Linked client's contact ('' when unset).", "Jane Doe"),

    # ── finding history (the client's earlier engagements) ──────────────────
    ("history.previous_engagement", "text", "The latest earlier engagement of the client this engagement reviewed or linked findings from ('' when none).", "Q2 External Test"),
    ("history.previous_date", "text", "When that engagement started ('' when unknown).", "2 June 2026"),
    ("history.still_open", "number", "Its findings still open (linked from this report's findings).", 3),
    ("history.refound", "number", "Its findings fixed since and found again.", 1),
    ("history.partially_fixed", "number", "Its findings partially fixed.", 1),
    ("history.fixed", "number", "Its findings verified fixed in this engagement.", 2),
    ("history.not_retested", "number", "Its findings recorded as not tested in this engagement.", 0),
    ("history.repeat", "number", "Repeat findings: this report's findings reported in an earlier engagement (still open, re-found or partially fixed).", 5),
    ("history.reviewed", "number", "Its findings with an outcome recorded.", 7),

    # ── marking ─────────────────────────────────────────────────────────────
    ("marking.enabled", "bool", "True when a marking profile applies to this report.", True),
    ("marking.banner", "text", "Banner text: the highest classification in the report ('' when none).", "SECRET//NOFORN"),
    ("marking.banner_level", "text", "Banner level abbreviation ('' when none).", "S"),
    ("marking.banner_color", "text", "Banner background colour, hex without '#'.", "C8102E"),
    ("marking.banner_text_color", "text", "Banner text colour, hex without '#'.", "FFFFFF"),
    ("marking.distribution_statement", "text", "Distribution statement from the profile ('' when none).", "Distribution authorized to ACME only."),
    ("marking.default_mark", "text", "The engagement-default portion mark, for tables and summaries ('' when none).", "(U)"),
    ("marking.default_mark_color", "text", "Colour of the default mark's level, hex without '#' ('' when none).", "007A33"),
    ("marking.structural_mark", "text", "The mark for unmarked structural headings ('' when none).", "(U)"),
    ("marking.structural_mark_color", "text", "Colour of the structural mark's level, hex without '#' ('' when none).", "007A33"),

    # ── layout sections ─────────────────────────────────────────────────────
    ("sections", "list", "The report layout's sections, in layout order.", None),
    ("sections[].kind", "text", "TEXT, FINDINGS, TESTCASES, CLEANUP_ARTIFACTS, or BLOCK for any other block "
     "(key facts, risk overview, detection results, document control ...: print its body).", "TEXT"),
    ("sections[].block", "text", "BLOCK sections: the block type (key_facts, risk_overview, attack_narrative, "
     "fix_priorities, detection_results, attack_coverage, retest_results, previous_findings, scope_assets, severity_definitions, team, "
     "document_control); '' for the others.", ""),
    ("sections[].title", "text", "Section title.", "Executive Summary"),
    ("sections[].content", "rich", "Section body (TEXT sections; empty for the others).", "Overall the estate is **well defended**."),
    ("sections[].mark", "text", "Portion mark of the section content ('' when none).", "(U)"),
    ("sections[].mark_color", "text", "Colour of that mark's level, hex without '#' ('' when none).", "007A33"),
    ("sections[].heading_mark", "text", "Mark for the section heading ('' when none).", "(U)"),
    ("sections[].heading_mark_color", "text", "Colour of the heading mark's level, hex without '#' ('' when none).", "007A33"),
    ("sections[].page_break_before", "bool", "The layout asks for a page break before this section.", False),
    ("sections[].body", "block", "BLOCK sections: the block's content as the PDF prints it (figures, tables, charts), "
     "rendered with {{p s.body }}; empty for the others. The title is '' when the block's heading is switched off.",
     [{"t": "p", "text": "4 of 9 assessed test cases were detected.", "s": "lead"},
      {"t": "table", "cols": [{"label": "Test case"}, {"label": "Result"}],
       "rows": [{"cells": [{"text": "Phishing payload", "code": "1.1"},
                           {"text": "Not detected", "tone": "out-missed"}]}], "mark": None}]),

    # ── findings ────────────────────────────────────────────────────────────
    ("findings", "list", "Findings, most severe first, then highest score, then oldest (the same order every time). Empty when the layout has no Findings section.", None),
    ("findings[].ref", "text", "Display id.", "F01"),
    ("findings[].title", "text", "Title.", "No account lockout on the VPN portal"),
    ("findings[].severity", "text", "CRITICAL, HIGH, MEDIUM, LOW or INFO.", "HIGH"),
    ("findings[].severity_label", "text", "Severity for display.", "High"),
    ("findings[].severity_color", "text", "Severity colour (theme), hex without '#'; use with {% cellbg %}.", "EA580C"),
    ("findings[].status", "text", "Status key.", "OPEN"),
    ("findings[].status_label", "text", "Status as the client reads it: Open while the team is still working on it (Draft, In Review), else the configured label.", "Open"),
    ("findings[].internal_status_label", "text", "The configured status label, as the app shows it (Draft, In Review...).", "Draft"),
    ("findings[].status_group", "text", "Status group: open, progress, remediated or accepted.", "open"),
    ("findings[].score.label", "text", "Scoring model name.", "CVSS 3.1"),
    ("findings[].score.numeric", "bool", "False for categorical models (no number to print).", True),
    ("findings[].score.value", "number", "Numeric score, or None (unscored or categorical).", 8.1),
    ("findings[].score.outcome", "text", "Categorical outcome ('' for numeric models).", ""),
    ("findings[].score.vector", "text", "Vector string ('' when none).", "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N"),
    ("findings[].score.text", "text", "One-line score for display ('' when unscored).", "8.1  |  CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N"),
    ("findings[].category", "text", "Category ('' when none).", "Authentication"),
    ("findings[].assets", "list", "Affected assets.", None),
    ("findings[].assets[].name", "text", "Asset name.", "vpn.acme.example"),
    ("findings[].assets[].type", "text", "Asset type.", "Host"),
    ("findings[].asset_names", "text", "Asset names, comma-separated.", "vpn.acme.example"),
    ("findings[].description", "rich", "Description.", _DESC_MD),
    ("findings[].impact", "rich", "Impact.", "An attacker can guess credentials."),
    ("findings[].steps_to_reproduce", "rich", "Steps to reproduce.", "1. Run the spray\n2. Log in"),
    ("findings[].technical_details", "rich", "Technical details.", "`POST /login` returned 200."),
    ("findings[].mitigations", "rich", "Recommendations.", "Enforce lockout after **5** failures."),
    ("findings[].fix_verification", "rich", "How to confirm the fix.", "Ten wrong passwords now lock the account."),
    ("findings[].references", "rich", "References.", "- [OWASP ASVS 2.2](https://owasp.org/)"),
    ("findings[].fields", "list[rich]", "The non-empty fields above in report order; each has .key, .label and .text.",
     [rich("description", "Description", "The login form accepts **unlimited** password attempts."),
      rich("mitigations", "Recommendations", "Enforce lockout after **5** failures.")]),
    ("findings[].custom_fields", "list", "Report-visible custom fields that have a value.", None),
    ("findings[].custom_fields[].key", "text", "Custom field key (as in a finding block's fields, without cf:).", "ticket"),
    ("findings[].custom_fields[].label", "text", "Custom field label.", "Ticket"),
    ("findings[].custom_fields[].value", "text", "Value for display.", "SEC-1042"),
    ("findings[].evidence", "list", "Evidence included in the report.", None),
    ("findings[].evidence[].caption", "text", "Caption: the description, else the file name.", "Hydra output"),
    ("findings[].evidence[].description", "text", "Evidence description ('' when none).", "Hydra output"),
    ("findings[].evidence[].filename", "text", "Original file name.", "hydra.png"),
    ("findings[].evidence[].mark", "text", "Portion mark ('' when none).", "(U)"),
    ("findings[].evidence[].mark_color", "text", "Colour of that mark's level, hex without '#' ('' when none).", "007A33"),
    ("findings[].evidence[].is_image", "bool", "True for image evidence.", True),
    ("findings[].evidence[].image", "image", "The image, page width (never enlarged); None for non-images. Use image(e, 3) for a 3-inch width.", "<image>"),
    ("findings[].previously", "list[text]", "One line per earlier finding of the client this finding is linked to, from the link's snapshot.", ["Previously reported as F04 in Q2 External Test (June 2026): still open."]),
    ("findings[].mark", "text", "Portion mark ('' when none).", "(S//NF)"),
    ("findings[].mark_color", "text", "Colour of that mark's level, hex without '#' ('' when none).", "C8102E"),
    ("findings[].mark_level", "text", "Classification level abbreviation ('' when none).", "S"),

    # ── test cases ──────────────────────────────────────────────────────────
    ("testcases", "list", "Test cases as a tree, depth-first. Empty when the layout has no Test Cases section.", None),
    ("testcases[].ref", "text", "Display id (tree order).", "T1"),
    ("testcases[].number", "text", "Position in the tree.", "1.2"),
    ("testcases[].depth", "number", "Nesting depth, 0 for top level.", 1),
    ("testcases[].parent_ref", "text", "Parent's display id ('' at top level).", "T1"),
    ("testcases[].title", "text", "Title.", "Password spray against VPN"),
    ("testcases[].category", "text", "Category ('' when none).", "Initial Access"),
    ("testcases[].status", "text", "pass, fail, exec or none.", "pass"),
    ("testcases[].status_label", "text", "Attack succeeded, Attack blocked, Executed · no verdict or Not executed.", "Attack succeeded"),
    ("testcases[].detection", "text", "Detection result label.", "Not detected"),
    ("testcases[].detection_outcome", "text", "detected, partial, missed or not_assessed.", "missed"),
    ("testcases[].assets", "list[text]", "Asset names.", ["vpn.acme.example"]),
    ("testcases[].asset_names", "text", "Asset names, comma-separated.", "vpn.acme.example"),
    ("testcases[].findings", "list", "Linked findings that are in this report (none when the layout has no Findings section).", None),
    ("testcases[].findings[].ref", "text", "The finding's display id.", "F01"),
    ("testcases[].findings[].title", "text", "Finding title.", "No account lockout on the VPN portal"),
    ("testcases[].findings[].severity", "text", "Finding severity.", "HIGH"),
    ("testcases[].finding_refs", "text", "Linked findings' display ids, comma-separated.", "F01"),
    ("testcases[].description", "rich", "Description.", "Spray one password across all users."),
    ("testcases[].steps", "rich", "Steps.", "1. Build user list\n2. Spray"),
    ("testcases[].expected_result", "rich", "Expected result.", "Lockout or alert."),
    ("testcases[].actual_result", "rich", "Actual result.", "No alert raised."),
    ("testcases[].notes", "rich", "Notes.", ""),
    ("testcases[].fields", "list[rich]", "The non-empty fields above in report order.",
     [rich("description", "Description", "Spray one password across all users.")]),
    ("testcases[].evidence", "list", "Evidence attached to the test case and included in the report (empty when the Test cases block's evidence option is none).", None),
    ("testcases[].evidence[].caption", "text", "Caption: the description, else the file name.", "VPN log-in after the spray"),
    ("testcases[].evidence[].description", "text", "Evidence description ('' when none).", "VPN log-in after the spray"),
    ("testcases[].evidence[].filename", "text", "Original file name.", "vpn.png"),
    ("testcases[].evidence[].mark", "text", "Portion mark ('' when none).", "(U)"),
    ("testcases[].evidence[].mark_color", "text", "Colour of that mark's level, hex without '#' ('' when none).", "007A33"),
    ("testcases[].evidence[].is_image", "bool", "True for image evidence.", True),
    ("testcases[].evidence[].image", "image", "The image, page width (never enlarged); None for non-images. Use image(e, 3) for a 3-inch width.", "<image>"),
    ("testcases[].mark", "text", "Portion mark ('' when none).", "(U)"),
    ("testcases[].mark_color", "text", "Colour of that mark's level, hex without '#' ('' when none).", "007A33"),
    ("testcases[].mark_level", "text", "Classification level abbreviation ('' when none).", "U"),

    # ── cleanup ─────────────────────────────────────────────────────────────
    ("cleanup", "list", "Cleanup artifacts. Empty when the layout has no Cleanup section.", None),
    ("cleanup[].title", "text", "Title.", "Scheduled task 'Updater'"),
    ("cleanup[].type", "text", "Artifact type.", "Scheduled Task"),
    ("cleanup[].status", "text", "Status.", "Cleaned"),
    ("cleanup[].location", "text", "Location ('' when none).", "WS042"),
    ("cleanup[].assets", "list[text]", "Asset names.", ["WS042"]),
    ("cleanup[].asset_names", "text", "Asset names, comma-separated.", "WS042"),
    ("cleanup[].finding_refs", "list[text]", "Linked findings' display ids.", ["F01"]),
    ("cleanup[].description", "rich", "Description.", "Persistence via schtasks."),
    ("cleanup[].cleanup_notes", "rich", "Cleanup notes.", "Removed on 28 Nov."),
    ("cleanup[].fields", "list[rich]", "The non-empty fields above in report order.",
     [rich("description", "Description", "Persistence via schtasks.")]),
    ("cleanup[].mark", "text", "Portion mark ('' when none).", "(U)"),
    ("cleanup[].mark_color", "text", "Colour of that mark's level, hex without '#' ('' when none).", "007A33"),
    ("cleanup[].mark_level", "text", "Classification level abbreviation ('' when none).", "U"),

    # ── counts (summary tables) ─────────────────────────────────────────────
    ("counts.findings", "number", "Number of findings in the report (in a layout with no findings block, of every finding picked for it).", 6),
    ("counts.count_only", "bool", "True when the layout has no findings block: the counts are of every finding picked for the report, and the findings list is empty.", False),
    ("counts.severity", "dict", "Findings per severity.", {"CRITICAL": 1, "HIGH": 2, "MEDIUM": 0, "LOW": 3, "INFO": 0}),
    ("counts.severity_rows", "list", "One row per severity, most severe first (zero rows included).", None),
    ("counts.severity_rows[].severity", "text", "Severity key.", "HIGH"),
    ("counts.severity_rows[].label", "text", "Severity for display.", "High"),
    ("counts.severity_rows[].count", "number", "Findings at this severity.", 2),
    ("counts.severity_rows[].color", "text", "Severity colour, hex without '#'.", "EA580C"),
    ("counts.status", "dict", "Findings per status key (the configured keys).", {"OPEN": 5, "CLOSED": 1}),
    ("counts.status_rows", "list", "One row per status present in the report, as the client reads it (Draft and In Review share the Open row).", None),
    ("counts.status_rows[].status", "text", "Status key (the first one with this label).", "OPEN"),
    ("counts.status_rows[].label", "text", "Status as the client reads it.", "Open"),
    ("counts.status_rows[].count", "number", "Findings with this status.", 5),
    ("counts.status_group", "dict", "Findings per status group.", {"open": 5, "progress": 0, "remediated": 1, "accepted": 0}),
    ("counts.critical", "number", "Critical findings (the same as counts.severity['CRITICAL']).", 1),
    ("counts.high", "number", "High findings.", 2),
    ("counts.medium", "number", "Medium findings.", 0),
    ("counts.low", "number", "Low findings.", 3),
    ("counts.info", "number", "Informational findings.", 0),
    ("counts.open", "number", "Open findings (the same as counts.status_group['open']).", 5),
    ("counts.remediated", "number", "Remediated findings (the same as counts.status_group['remediated']).", 1),
    ("counts.testcases.total", "number", "Test cases in the report.", 12),
    ("counts.testcases.executed", "number", "Executed test cases.", 10),
    ("counts.testcases.passed", "number", "Attacks that succeeded (Attack succeeded).", 7),
    ("counts.testcases.failed", "number", "Attacks that were blocked (Attack blocked).", 3),
    ("counts.testcases.detected", "number", "Detected by the blue team.", 4),
    ("counts.testcases.partial", "number", "Partially detected.", 2),
    ("counts.testcases.missed", "number", "Not detected.", 4),
    ("counts.shows_detection", "bool", "True once any test case has a detection verdict.", True),
    ("counts.shows_testcases", "bool", "True when the layout brings test cases into the report.", True),
    ("counts.cleanup", "number", "Cleanup artifacts in the report.", 3),
]

# Helpers a template may call (the only callables it gets).
HELPERS: list[tuple[str, str, str]] = [
    ("image(e, width)", "Evidence image at `width` inches (bounded to the page): {{ image(e, 3) }}.",
     "{{ image(e, 3) }}"),
]


def _snippet(path: str, typ: str) -> str:
    """A copyable snippet: list items are written with their loop variable."""
    var = {"findings": "f", "testcases": "t", "cleanup": "c", "sections": "s",
           "evidence": "e", "assets": "a", "custom_fields": "cf", "severity_rows": "row",
           "status_rows": "row"}
    parts = path.split(".")
    expr = path
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].endswith("[]"):
            name = parts[i][:-2]
            expr = ".".join([var.get(name, name[:1])] + parts[i + 1:])
            break
    if typ in ("list", "list[rich]"):
        item = var.get(parts[-1], "x") if typ == "list" else "fld"
        return f"{{%p for {item} in {expr} %}}"
    if typ in ("rich", "block"):
        return f"{{{{p {expr} }}}}"
    if typ == "bool":
        return f"{{% if {expr} %}}"
    if typ == "dict":
        return f"{{{{ {expr}['KEY'] }}}}"
    return f"{{{{ {expr} }}}}"


def reference() -> list[dict]:
    """The variable reference, for the API and the Templates page."""
    out = []
    for path, typ, desc, example in VARIABLES:
        ex = ([f.get("text") for f in example] if typ == "list[rich]"
              else None if typ == "block" else example)
        out.append({"path": path, "type": typ, "description": desc, "example": ex,
                    "snippet": _snippet(path, typ)})
    for sig, desc, snippet in HELPERS:
        out.append({"path": sig, "type": "helper", "description": desc, "example": None, "snippet": snippet})
    return out


def _set(root: dict, segments: list[str], value) -> None:
    node = root
    for i, seg in enumerate(segments):
        last = i == len(segments) - 1
        if seg.endswith("[]"):
            key = seg[:-2]
            lst = node.setdefault(key, [{}])
            if not lst:
                lst.append({})
            node = lst[0]
            if last:
                return
        elif last:
            node[seg] = value
        else:
            node = node.setdefault(seg, {})


def sample_context() -> dict:
    """A plain context built from the examples: one item per list."""
    ctx: dict = {}
    for path, typ, _desc, example in VARIABLES:
        segs = path.split(".")
        label = segs[-1].replace("_", " ").capitalize()
        if typ == "list":
            _set(ctx, segs[:-1] + [segs[-1] + "[]"], None)
            continue
        if typ == "rich":
            value = rich(segs[-1], label, example)
        elif typ == "block":
            value = block_body(copy.deepcopy(example), {"out-missed": "DC2626"})
        elif typ == "image":
            value = image_ref(SAMPLE_IMAGE_KEY)
        else:
            value = copy.deepcopy(example)
        _set(ctx, segs, value)
    return ctx


def leaf_paths(ctx, prefix: str = "") -> set[str]:
    """The documented-style paths a plain context actually has (lists are
    walked through their first element; rich and image markers are leaves)."""
    out: set[str] = set()
    if isinstance(ctx, dict) and RICH not in ctx and IMAGE not in ctx and BLOCK not in ctx:
        for k, v in ctx.items():
            p = f"{prefix}.{k}" if prefix else k
            if isinstance(v, list) and (not v or isinstance(v[0], dict)) and not (v and RICH in v[0]):
                out.add(p)
                for item in v[:1]:
                    out |= leaf_paths(item, p + "[]")
            elif isinstance(v, dict) and RICH not in v and IMAGE not in v and BLOCK not in v and _is_struct(p):
                out |= leaf_paths(v, p)
            else:
                out.add(p)
    return out


def _is_struct(path: str) -> bool:
    """Dicts documented as a whole (``dict`` type) are leaves; others nest."""
    return not any(p == path and t == "dict" for p, t, _d, _e in VARIABLES)


def documented_paths() -> set[str]:
    return {p for p, _t, _d, _e in VARIABLES}
