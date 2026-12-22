"""Admin-customisable AI prompts: the registry of prompt keys, their shipped
defaults, and how a prompt is resolved and filled in.

Every instruction text behind Draft with AI (``POST /ai/draft``) and the
editor assistant bar (``POST /ai/chat`` in editor mode) has a stable key. The
shipped default is the text RedWire has always sent: the rule blocks live in
this module, the per-field guidance is the field's paragraph in
``ai_skills/field-writing.md`` (read through ``utils.writing_skills``). An
admin override is stored in ``ai_settings`` as ``prompt.<key>`` (encrypted at
rest like every AI setting) and replaces the default as a whole.

Only the instruction part is customisable. The record content (its fields,
the unsaved form values, house-style examples and the current text) is still
put in by the router, inside the untrusted-data envelope, after the admin
text. Placeholders are a fixed whitelist of short metadata values, replaced
in one ``re.sub`` pass: an unknown ``{name}`` stays as written, nothing is
evaluated, and a substituted value is never scanned again.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

# Longest override an admin can store (the PUT schema's max_length).
PROMPT_MAX_LENGTH = 8192
SETTING_PREFIX = "prompt."

# ── placeholders ────────────────────────────────────────────────────────

PLACEHOLDERS: dict[str, str] = {
    "resource_type": "The kind of record, e.g. \"finding\", \"test case template\", \"report section\".",
    "field": "The field being written, e.g. \"Impact\", \"Steps\", \"Content\".",
    "section_title": "The report section's title (report sections only; empty otherwise).",
    "section_note": "' of the section \"<title>\"' for a report section, empty otherwise "
                    "(reads naturally after \"the {field} field\").",
    "engagement_type": "The engagement's type, when the record belongs to one (Draft with AI only).",
    "word_count": "How many words the field holds now (0 when empty).",
}
_VALUE_CAP = 200
_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")


def _one_line(value) -> str:
    # Whitespace runs (newlines included) become one space; an edge space is
    # kept, as {section_note}'s leading one is part of the phrase.
    text = re.sub(r"\s+", " ", str(value if value is not None else ""))
    return text[:_VALUE_CAP]


def fill(text: str, values: dict) -> str:
    """Replace whitelisted ``{name}`` placeholders with ``values[name]``
    (one line, capped; "" when the context has none). Anything else in
    braces is left as written. A single pass, so a value that itself
    contains ``{field}`` is not expanded."""
    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in PLACEHOLDERS:
            return m.group(0)
        return _one_line(values.get(name, ""))
    return _PLACEHOLDER_RE.sub(sub, text or "")


# ── shipped defaults: rule blocks ───────────────────────────────────────

DRAFT_RULES = """You are drafting one field of a {resource_type} in RedWire, a red team operations platform. The draft goes into the "{field}" field{section_note}. The author reviews it before saving.

OUTPUT:
- Output ONLY the field content as plain markdown, ready to insert. No preamble, no closing remarks, no code fence around the whole answer, no heading or label naming the field.
- Write this one field only. Content that belongs to the record's other fields stays out of it.
- Do not ask questions or address the author: the whole answer goes into the field. Where the draft needs a fact the context does not give, ask for it with a bracketed placeholder naming it, such as [affected host] or [date tested], and carry on.

FACTS (strict):
- Use only facts from the record context, the current text and the author's instruction. Never invent hostnames, IP addresses, URLs, paths, accounts, versions, CVE numbers, dates, commands, tool output or test results.
- Keep severity, impact and certainty where the record puts them. Do not raise the claim."""

EDITOR_RULES = """You are an expert cybersecurity assessment assistant integrated into a penetration testing report editor called RedWire.
The user is currently editing the "{field}" field of a {resource_type}.

IMPORTANT RULES:
- Output ONLY the suggested content in clean markdown format, ready to be inserted directly into the editor.
- Do NOT include any preamble, explanation, thinking, commentary, or conversational text.
- Do NOT wrap your output in code fences or quote blocks unless the content itself requires it.
- Do NOT say things like "Here is..." or "Sure, here's..." — just output the content itself.
- If the user asks a question rather than requesting content, answer concisely in 1-2 sentences.
- Write in a professional, technically precise tone appropriate for a cybersecurity assessment report.
- Use proper markdown formatting: headers, bullet lists, bold for emphasis, code blocks for technical values.
- Produce content for THIS ONE field only — not a whole finding/report. Do not add sections, headings, or labels (e.g. "Vulnerability Type:", "Technical Details:", "Remediation:") that belong to other fields."""

# Human-readability directives folded into both prompts so AI-written field
# content avoids the usual LLM tells. The on-demand review path applies the
# fuller checklist in backend/ai_skills/ (via utils/writing_skills.py).
HUMANIZE_RULES = (
    "HUMAN-READABILITY (write like a practitioner's notes, not an AI):\n"
    "- State only what is evidenced. Avoid \"could\", \"may\", \"potentially\", "
    "\"with the right conditions\" and other theoretical-impact hedging.\n"
    "- No textbook definitions or generic boilerplate about the vulnerability "
    "class; assume a technical reader.\n"
    "- Drop filler phrases (\"It is important to note\", \"In conclusion\", "
    "\"This highlights\"), needless bold, and headings this single field doesn't need.\n"
    "- Prefer plain prose over three-item bullet lists that restate each other.\n"
    "- In payloads and code, use straight quotes and hyphens (never smart quotes "
    "or em-dashes) so they stay copy-pasteable."
)


# ── registry ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PromptDef:
    key: str
    group: str
    label: str
    description: str
    default: Callable[[], str]


def _guide(kind: str, key: str) -> Callable[[], str]:
    def load() -> str:
        from utils.writing_skills import guide_text
        return guide_text(kind, key)
    return load


def _const(text: str) -> Callable[[], str]:
    return lambda: text


# Draft resource types → (group label, guide kind, {field key: label}).
_REPORT_SECTION_FIELDS = {
    "executive_summary": "Executive summary",
    "scope_and_methodology": "Scope and methodology",
    "conclusion": "Conclusion",
    "other_sections": "Any other text section",
}
_FIELD_GROUPS: list[tuple[str, str, str, dict[str, str]]] = [
    ("finding", "Findings", "finding", {
        "description": "Description", "impact": "Impact", "steps_to_reproduce": "Steps to reproduce",
        "technical_details": "Technical details", "mitigations": "Mitigations",
        "fix_verification": "How to confirm the fix", "references": "References",
    }),
    ("testcase", "Test cases", "testcase", {
        "description": "Description", "steps": "Steps", "expected_result": "Expected result", "notes": "Notes",
    }),
    ("finding_template", "Finding templates", "finding", {
        "description": "Description", "impact": "Impact", "mitigations": "Mitigations",
        "fix_verification": "How to confirm the fix", "references": "References",
    }),
    ("testcase_template", "Test case templates", "testcase", {
        "description": "Description", "steps": "Steps", "expected_result": "Expected result",
    }),
    ("report_section", "Report sections", "report_section", _REPORT_SECTION_FIELDS),
    ("report_layout_template_section", "Report layout templates", "report_section", _REPORT_SECTION_FIELDS),
    ("runbook_template", "Runbook templates", "runbook", {"description": "Description"}),
    ("engagement", "Engagements", "engagement", {
        "description": "Description", "scope": "Scope", "objectives": "Objectives",
    }),
    ("asset", "Assets", "asset", {"description": "Description", "notes": "Notes"}),
]

_GENERAL: list[PromptDef] = [
    PromptDef("draft.rules", "General", "Draft with AI: rules",
              "Opening instructions of every Draft with AI request: what to output and the strict facts "
              "rules. The redraft rule, writing guidance and the record's data follow it.",
              _const(DRAFT_RULES)),
    PromptDef("editor.rules", "General", "Editor assistant bar: rules",
              "Opening instructions of the editor's assistant bar (Ask AI). The record facts, the "
              "field's own prompt and the current editor content follow it.",
              _const(EDITOR_RULES)),
    PromptDef("shared.humanize", "General", "Human-readability rules",
              "Style rules added to both Draft with AI and the assistant bar.",
              _const(HUMANIZE_RULES)),
    PromptDef("guide.voice", "General", "Writing guidance: voice",
              "The house voice, sent with every Draft with AI request.",
              _guide("voice", "")),
    PromptDef("guide.assistant_rules", "General", "Writing guidance: rules for the assistant",
              "How the assistant handles facts and gaps, sent with every Draft with AI request.",
              _guide("rules for an assistant drafting a field", "")),
]


def _field_defs() -> list[PromptDef]:
    out = []
    for rt, group, kind, fields in _FIELD_GROUPS:
        for fkey, flabel in fields.items():
            how = ("Used by the editor assistant bar." if rt == "asset"
                   else "Used by Draft with AI and the editor assistant bar.")
            if rt in ("report_section", "report_layout_template_section"):
                how += " Picked by the section's title (executive / summary, scope / method, conclusion / closing)."
            out.append(PromptDef(f"{rt}.{fkey}", group, flabel, how, _guide(kind, fkey)))
    return out


PROMPTS: dict[str, PromptDef] = {p.key: p for p in _GENERAL + _field_defs()}
_FIELD_RESOURCE_TYPES = {rt for rt, *_ in _FIELD_GROUPS}


def default_text(key: str) -> str:
    return PROMPTS[key].default()


def override_of(settings: dict, key: str) -> Optional[str]:
    """The admin's override for ``key`` from the loaded ai_settings dict, or
    None (unset or blank)."""
    value = settings.get(SETTING_PREFIX + key)
    return value if value and value.strip() else None


def resolve(settings: dict, key: str, values: Optional[dict] = None) -> str:
    """The prompt text for ``key``: the override when set, else the shipped
    default, with placeholders filled from ``values``."""
    text = override_of(settings, key)
    if text is None:
        text = default_text(key)
    return fill(text, values or {})


# ── mapping a field to its prompt key ───────────────────────────────────

_FIELD_ALIASES = {"execution_steps": "steps", "steps_to_reproduce_the_issue": "steps_to_reproduce"}


def _norm(value: str) -> str:
    return (value or "").strip().lower().replace("-", "_").replace(" ", "_")


def field_prompt_key(resource_type: str, field: str, section_title: str = "") -> Optional[str]:
    """The per-field prompt key for a draft target or an editor field, or
    None when the field has no prompt. Accepts the draft keys
    (``finding_template``, ``steps``) and the editor's labels
    (``finding template``, ``Execution Steps``); a report section's key comes
    from its title."""
    rt = _norm(resource_type).replace("test_case", "testcase")
    if rt not in _FIELD_RESOURCE_TYPES:
        return None
    if rt in ("report_section", "report_layout_template_section"):
        from utils.writing_skills import report_section_key
        key = f"{rt}.{report_section_key(section_title or field)}"
    else:
        f = _norm(field)
        key = f"{rt}.{_FIELD_ALIASES.get(f, f)}"
    return key if key in PROMPTS else None


def catalog(settings: dict) -> list[dict]:
    """Every prompt with its default and current override, registry order."""
    return [{
        "key": p.key, "group": p.group, "label": p.label, "description": p.description,
        "default": p.default(), "override": override_of(settings, p.key),
    } for p in PROMPTS.values()]
