"""Finding and figure mentions in report text (docs/report-engine-weasyprint.md 7.3).

A mention is stored in the markdown as a link, never as the characters
"F03": ``[F03](rw:finding/<finding id>)`` or ``[Figure 2](rw:figure/<evidence
id>)``. The label is whatever the editor showed when it was inserted; the
report never prints it. At generation:

- the content model (``content.py``) rewrites every mention in the text it
  carries (text blocks, finding / test case / cleanup fields) with the
  current label: the finding's reference as this report prints it (its
  frozen number once a report holding it was issued), or for a figure a
  plain description (``“Login page” (F03)``), since only the new PDF numbers
  figures. A mention of something the report does not hold becomes the text
  "[finding not in this report]" / "[figure not in this report]" (and
  pre-flight lists it as ``excluded_reference``);
- ``richtext.render`` turns each remaining mention link into what the
  format wants through an ``xref`` callback, between markdown and the
  sanitiser: an internal link ``<a class="rw-xref" href="#F03">`` in the new
  PDF ("Figure 4" for figures, numbered as ``paged/view.py`` numbers images),
  the viewer's own route (``#findings/F03``) in the interactive report, and
  the plain label everywhere else (Word, Markdown, the Classic PDF).

Only the two forms are mentions: ``rw:`` followed by ``finding/`` or
``figure/`` and a UUID, nothing else (no path, query or fragment). Any other
``rw:`` link is an ordinary link with an unknown scheme, so the sanitiser
drops its href as it always has. The links our callback writes carry
``class="rw-xref"`` (which author markdown cannot produce: raw HTML and
attribute lists are off), and only those may point at an in-document anchor
(``html_sanitize``).

This module has no database or storage access: the paged render process
imports it.
"""
from __future__ import annotations

import html as _html
import re
from typing import Callable, Optional

UUID = r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
KINDS = ('finding', 'figure')

# A mention as markdown: [label](rw:kind/<uuid>) with an optional "title".
# The label is one line, may hold escaped brackets, and is bounded.
MD_MENTION = re.compile(
    r'\[((?:\\.|[^\[\]\\\n]){0,300})\]\(\s*<?rw:(finding|figure)/(' + UUID + r')>?(?:\s+"[^"\n]{0,200}")?\s*\)')
# A mention as Python-Markdown writes it (href and title double-quoted).
HTML_MENTION = re.compile(
    r'<a href="rw:(finding|figure)/(' + UUID + r')"(?: title="[^"]*")?>((?:(?!</?a\b).){0,2000}?)</a>', re.S)

EXCLUDED = {'finding': '[finding not in this report]', 'figure': '[figure not in this report]'}


def mentions(text: Optional[str]) -> list[tuple[str, str]]:
    """Every (kind, id) mentioned in ``text``, in order, lowercased ids."""
    if not text or 'rw:' not in text:
        return []
    return [(m.group(2), m.group(3).lower()) for m in MD_MENTION.finditer(text)]


def _md_text(value: str) -> str:
    from utils.template_variables import escape_markdown
    return escape_markdown(value, line_start=False)


def figure_label(caption: str, ref: str) -> str:
    """What a figure mention reads as where figures are not numbered."""
    caption = ' '.join((caption or '').split())[:120] or 'evidence'
    return f'“{caption}” ({ref})'


class Targets:
    """What this report can point at: finding id → reference, evidence id
    → (figure label, the finding's reference). Ids are compared lowercased."""

    def __init__(self, findings: dict, figures: dict):
        self.findings = {str(k).lower(): v for k, v in (findings or {}).items()}
        self.figures = {str(k).lower(): v for k, v in (figures or {}).items()}

    @classmethod
    def of(cls, finding_items, testcase_evidence=()) -> 'Targets':
        """From the content model's findings (``FindingItem``): every finding
        in the document, and its evidence that the report prints as an image;
        plus ``testcase_evidence``, (test case ref, its ``EvidenceItem``s)
        pairs, the test cases' evidence the report prints."""
        findings, figures = {}, {}
        for f in finding_items:
            findings[f.id] = f.ref
            for e in f.evidence:
                if e.is_image:
                    figures[e.id] = figure_label(e.description or e.filename, f.ref)
        for ref, items in testcase_evidence or ():
            for e in items:
                if e.is_image:
                    figures.setdefault(e.id, figure_label(e.description or e.filename, ref))
        return cls(findings, figures)

    def label(self, kind: str, target_id: str) -> Optional[str]:
        t = str(target_id).lower()
        return self.findings.get(t) if kind == 'finding' else self.figures.get(t)


def normalise(text: Optional[str], targets: Targets) -> Optional[str]:
    """Each mention with its current label, or the not-in-this-report text."""
    if not text or 'rw:' not in text:
        return text

    def sub(m: re.Match) -> str:
        kind, tid = m.group(2), m.group(3).lower()
        label = targets.label(kind, tid)
        if label is None:
            return _md_text(EXCLUDED[kind])
        return f'[{_md_text(label)}](rw:{kind}/{tid})'
    return MD_MENTION.sub(sub, text)


def to_text(text: Optional[str]) -> Optional[str]:
    """Markdown with each mention replaced by its label (already markdown
    text), for formats that print the markdown as text (Markdown export,
    the Classic PDF)."""
    if not text or 'rw:' not in text:
        return text
    return MD_MENTION.sub(lambda m: m.group(1), text)


# xref(kind, id, label_html) -> the HTML to put in the mention's place.
XrefFn = Callable[[str, str, str], str]


def rewrite_html(fragment: str, xref: Optional[XrefFn] = None) -> str:
    """Replace each mention link in Python-Markdown's output (before
    sanitising). Without ``xref`` a mention becomes its label."""
    if 'rw:' not in fragment:
        return fragment

    def sub(m: re.Match) -> str:
        kind, tid, inner = m.group(1), m.group(2).lower(), m.group(3)
        if xref is None:
            return inner
        return xref(kind, tid, inner)
    return HTML_MENTION.sub(sub, fragment)


def link(href: str, text: str) -> str:
    """An internal link our callbacks write (the sanitiser keeps only these
    in-document hrefs)."""
    return f'<a class="rw-xref" href="{_html.escape(href, quote=True)}">{_html.escape(text, quote=False)}</a>'


def text(value: str) -> str:
    return _html.escape(value, quote=False)


def html_xref(targets: Targets) -> XrefFn:
    """The interactive report: a finding opens in the viewer
    (``#findings/F03``); a figure prints its label."""
    def fn(kind: str, tid: str, inner: str) -> str:
        label = targets.label(kind, tid)
        if label is None:
            return text(EXCLUDED[kind])
        if kind == 'finding':
            return link(f'#findings/{label}', label)
        return text(label)
    return fn
