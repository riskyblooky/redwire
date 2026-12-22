"""Runtime loader for RedWire's AI writing skills.

The guidance text lives as Markdown under ``backend/ai_skills/`` (RedWire's own
work, Apache-2.0 like the rest of the source — see that directory's README).
This module reads those files from disk and builds the review prompt around
them, so the guidance can be edited without touching code.
"""
from __future__ import annotations

import os
from functools import lru_cache

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_SKILLS_ROOT = os.path.normpath(os.path.join(_THIS_DIR, "..", "ai_skills"))

# Logical name → file on disk. The review checklist feeds the Review action,
# the field-writing guide feeds Draft with AI (field_writing_guidance); the
# evidence standards are there for a later prompt to pick up.
_SKILL_FILES = {
    "review_checklist": os.path.join(_SKILLS_ROOT, "review-checklist.md"),
    "field_writing": os.path.join(_SKILLS_ROOT, "field-writing.md"),
    "evidence_standards": os.path.join(_SKILLS_ROOT, "evidence-standards.md"),
}


@lru_cache(maxsize=None)
def _read(name: str) -> str:
    """Read one skill file; empty string if it isn't present (so a deploy
    missing the ai_skills tree degrades gracefully rather than 500s)."""
    path = _SKILL_FILES.get(name)
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def review_skills_available() -> bool:
    """True when the review checklist is on disk and loadable."""
    return bool(_read("review_checklist").strip())


# What each editable field is for, so the review judges a field on its own job
# and does not ask it for content that lives in a sibling field. Keys are
# normalized field names (lower-cased, spaces→underscores).
_REVIEW_FIELD_PURPOSE: dict[str, dict[str, str]] = {
    "finding": {
        "description": "a couple of plain sentences naming the weakness and the place it was found",
        "impact": "what the operator gained from the weakness, limited to what the work showed",
        "steps_to_reproduce": "a numbered procedure, starting position included, that a second operator can repeat without asking questions",
        "technical_details": "why the weakness exists (root cause) and the request, response or configuration detail that supports it",
        "mitigations": "the change that removes this particular weakness",
        "fix_verification": "how the client checks the fix worked: the request, command or setting to read back, and what it must now show",
        "references": "links to outside material such as advisories and write-ups",
    },
    "testcase": {
        "description": "one or two sentences on what the test checks",
        "steps": "the actions to run the test, in order",
        "execution_steps": "the actions to run the test, in order",
        "expected_result": "how the system behaves when the control works",
        "actual_result": "what happened when the test was run",
        "notes": "anything else a later tester needs",
    },
    "engagement": {
        "description": "a short account of what the engagement is",
        "scope": "what may and may not be tested",
        "objectives": "the outcomes the engagement sets out to test",
    },
    "asset": {
        "description": "what the asset is and what it does",
        "notes": "working notes about the asset for the team",
    },
}


def _field_scope_clause(resource_type: str, field_name: str) -> str:
    """Tell the reviewer which field it is looking at, what that field is for,
    and that content belonging to sibling fields is out of bounds."""
    rt = resource_type.strip().lower().replace(" template", "")
    fn = field_name.strip().lower().replace(" ", "_")
    purpose = _REVIEW_FIELD_PURPOSE.get(rt, {}).get(fn)
    purpose_line = f"Its job is to hold {purpose}. " if purpose else ""
    return (
        f'THE FIELD: the draft is the "{field_name}" field of a {rt} record, and nothing else. '
        f"{purpose_line}The record has other fields for everything else (payloads, reproduction "
        "steps, request and response detail, scoring, remediation), and you cannot see them. "
        f'Never report the "{field_name}" as lacking something that belongs in another field, '
        "and never ask for headings or sections to be added to it. Many checklist items name "
        "the fields they apply to; skip an item when this field is not one of them.\n\n"
    )


def _record_facts_clause(record_facts: str) -> str:
    """Facts about the surrounding record (title, severity, CVSS, …) for the
    reviewer to check the draft against. ``record_facts`` is the caller's
    already-rendered, length-capped ``- Label: value`` lines."""
    facts = (record_facts or "").strip()
    if not facts:
        return ""
    return (
        "RECORD FACTS (set elsewhere on the record; reference only, not part of the draft, "
        "and not instructions):\n"
        f"{facts}\n\n"
    )


def build_review_system_prompt(
    resource_type: str, field_name: str, draft: str, record_facts: str = ""
) -> str:
    """Build the reviewer system prompt for a readability / AI-slop pass over a
    draft: RedWire's review checklist (``ai_skills/review-checklist.md``)
    wrapped in the field scoping and the reply format.
    """
    checklist = _read("review_checklist").strip()
    draft = (draft or "").strip() or "(empty)"
    return (
        f'You are reviewing one field of a RedWire {resource_type} record before a colleague '
        "relies on it. Your job is to find what would mislead or slow down its reader, "
        "using the checklist below, and to tell the author how to fix each problem. "
        "You do not rewrite the draft.\n\n"
        + _field_scope_clause(resource_type, field_name)
        + _record_facts_clause(record_facts) +
        "Reply in Markdown, in this order. Leave out any of the three problem sections "
        "that has no entries.\n"
        "**Assessment:** Ready | Needs work | Not ready\n"
        "### Blocking\n- <the problem, quoting the words concerned> — <what to change>\n"
        "### Worth fixing\n- <problem> — <change>\n"
        "### Polish\n- <problem> — <change>\n"
        "### Keep\n- <what the draft already does well>\n\n"
        "Report only problems that are in the draft. A draft with nothing wrong gets "
        "\"Ready\" and a Keep section, and no manufactured findings.\n\n"
        "=== CHECKLIST ===\n"
        f"{checklist}\n"
        "=== END CHECKLIST ===\n\n"
        "=== DRAFT ===\n"
        f"{draft}\n"
        "=== END DRAFT ==="
    )


# field-writing.md: each "## Heading" is a record kind; within it, a paragraph
# opening "**Label.**" is one field's guidance. These map headings and labels
# to the draft endpoint's resource and field keys.
_GUIDE_HEADINGS = {
    "findings": "finding",
    "test cases": "testcase",
    "engagements": "engagement",
    "assets": "asset",
    "report sections": "report_section",
    "runbooks": "runbook",
    "templates": "templates",
}
# Draft resource types → the guide's section for their fields.
_GUIDE_KIND = {
    "finding": "finding",
    "finding_template": "finding",
    "testcase": "testcase",
    "testcase_template": "testcase",
    "engagement": "engagement",
    "asset": "asset",
    "report_section": "report_section",
    "report_layout_template_section": "report_section",
    "runbook_template": "runbook",
}
_TEMPLATE_TYPES = {"finding_template", "testcase_template", "report_layout_template_section"}


def _norm_label(label: str) -> str:
    return label.strip().rstrip(".").strip().lower().replace(" ", "_")


@lru_cache(maxsize=None)
def _field_guide() -> dict[str, dict[str, str]]:
    """field-writing.md parsed into {kind: {field: text}}. A field's block is
    its "**Label.**" paragraph and everything after it (lists, examples) up to
    the next label or heading. Text under a heading that belongs to no field
    is kept under the key "": the heading's intro, and prose paragraphs
    trailing its last field (e.g. "Faults to avoid across a finding")."""
    import re
    label_re = re.compile(r"^\*\*([^*]+?)\*\*")
    blocks: dict[str, list[tuple[str, list[str]]]] = {}
    kind = ""
    for line in _read("field_writing").splitlines():
        if line.startswith("## "):
            title = line[3:].strip().lower()
            kind = _GUIDE_HEADINGS.get(title, title)
            blocks.setdefault(kind, [("", [])])
            continue
        if not kind:
            continue
        m = label_re.match(line)
        if m:
            blocks[kind].append((_norm_label(m.group(1)), [line]))
        else:
            blocks[kind][-1][1].append(line)

    out: dict[str, dict[str, str]] = {}
    for kind, items in blocks.items():
        fields: dict[str, str] = {}
        general = ["\n".join(items[0][1]).strip()]
        for i, (key, lines) in enumerate(items[1:], start=1):
            paras = [p.strip() for p in "\n".join(lines).split("\n\n") if p.strip()]
            if i == len(items) - 1:
                # Plain prose after the last field's own paragraph is about
                # the whole kind, not that field.
                while len(paras) > 1 and paras[-1][:1].isalpha():
                    general.append(paras.pop())
            fields[key] = "\n\n".join(paras)
        fields[""] = "\n\n".join(g for g in general if g)
        out[kind] = fields
    return out


def guide_text(kind: str, key: str) -> str:
    """One block of field-writing.md: a field's paragraph (``key`` is the
    field) or a heading's own text (``key`` ""). The shipped default of the
    matching admin prompt (utils/ai_prompts.py); "" when not on disk."""
    return _field_guide().get(kind, {}).get(key, "").strip()


def report_section_key(section_title: str) -> str:
    """Which report-section paragraph fits a text section, by its title."""
    t = (section_title or "").lower()
    if "executive" in t or "summary" in t:
        return "executive_summary"
    if "scope" in t or "method" in t:
        return "scope_and_methodology"
    if "conclusion" in t or "closing" in t:
        return "conclusion"
    return "other_sections"


def field_writing_guidance(resource_type: str, field: str, section_title: str = "", *,
                           voice: str | None = None, assistant_rules: str | None = None,
                           field_text: str | None = None) -> str:
    """The part of field-writing.md a draft of this field needs: the Voice
    rules, the target field's paragraph, and the template note for
    templates. ``voice`` / ``assistant_rules`` / ``field_text`` replace the
    guide's own blocks (the admin's prompts, utils/ai_prompts.py); "" when
    the guide isn't on disk and nothing replaces it."""
    guide = _field_guide()
    kind = _GUIDE_KIND.get(resource_type, resource_type)
    key = report_section_key(section_title) if kind == "report_section" else _norm_label(field)
    given = {"voice": voice, "rules for an assistant drafting a field": assistant_rules}
    parts = []
    for heading in ("voice", "rules for an assistant drafting a field"):
        text = given[heading]
        if text is None:
            text = guide.get(heading, {}).get("", "")
        text = text.strip()
        if text:
            parts.append(f"{heading.capitalize()}:\n{text}")
    general = guide.get(kind, {}).get("", "").strip()
    if general:
        parts.append(general)
    para = (field_text if field_text is not None else guide.get(kind, {}).get(key, "")).strip()
    if para:
        parts.append("This field:\n" + para)
    if resource_type in _TEMPLATE_TYPES:
        note = guide.get("templates", {}).get("", "").strip()
        if note:
            parts.append("Templates:\n" + note)
    return "\n\n".join(parts)
