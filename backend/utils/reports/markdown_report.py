"""Markdown report generator."""
import re
from html import unescape as _html_unescape
from models.cleanup_artifact import CleanupArtifact
from models.engagement import Engagement
from models.finding import Finding
from models.report_layout import ReportSection
from models.report_theme import ReportTheme
from models.testcase import TestCase
from typing import List, Optional
from utils.reports.content import SEVERITY_ORDER, build_report_document, testcase_summary_line
from utils.reports.common import _DEFAULTS
from utils.timeutil import utcnow


def _markdown_from_html(html: str) -> str:
    """Report field bodies to markdown. They are stored as markdown by the
    editor (tiptap-markdown, html:false: prose "<" is saved as "&lt;", code
    is saved verbatim); the HTML conversions handle any legacy HTML. Code
    spans and fences already in the source pass through untouched, so a
    literal "<file>" in code isn't taken for a tag."""
    if not html:
        return ""
    # Finding / figure mentions print their label (utils/reports/xrefs.py).
    from utils.reports.xrefs import to_text
    html = to_text(html)
    parts = _CODE_RE.split(html)
    return ''.join(p if i % 2 else _html_segment_to_markdown(p)
                   for i, p in enumerate(parts)).strip()


def _html_segment_to_markdown(text: str) -> str:
    text = re.sub(r'<h1[^>]*>(.*?)</h1>', r'# \1\n', text, flags=re.DOTALL)
    text = re.sub(r'<h2[^>]*>(.*?)</h2>', r'## \1\n', text, flags=re.DOTALL)
    text = re.sub(r'<h3[^>]*>(.*?)</h3>', r'### \1\n', text, flags=re.DOTALL)
    text = re.sub(r'<strong>(.*?)</strong>', r'**\1**', text, flags=re.DOTALL)
    text = re.sub(r'<b>(.*?)</b>', r'**\1**', text, flags=re.DOTALL)
    text = re.sub(r'<em>(.*?)</em>', r'*\1*', text, flags=re.DOTALL)
    text = re.sub(r'<i>(.*?)</i>', r'*\1*', text, flags=re.DOTALL)
    text = re.sub(r'<br\s*/?>', '\n', text)
    text = re.sub(r'<p[^>]*>(.*?)</p>', r'\1\n\n', text, flags=re.DOTALL)
    text = re.sub(r'<li[^>]*>(.*?)</li>', r'- \1\n', text, flags=re.DOTALL)
    text = re.sub(r'</?[uo]l[^>]*>', '', text)
    text = re.sub(r'<pre[^>]*><code[^>]*>(.*?)</code></pre>', r'```\n\1\n```\n', text, flags=re.DOTALL)
    text = re.sub(r'<code>(.*?)</code>', r'`\1`', text, flags=re.DOTALL)
    # Strip the remaining real tags while text is still entity-encoded, so
    # only markup goes: decoding first deleted any "<…>" the author wrote as
    # text (<username>, List<String>, code). Then decode, and write "<" as
    # "&lt;" outside code so decoded text such as "<img onerror=…>" can't act
    # as raw HTML in a markdown viewer. An entity is inert in every renderer
    # (a backslash escape isn't: Python-Markdown passes "\<tag>" through);
    # inside code spans and fences a literal "<" is already inert.
    text = re.sub(r'<[^>]+>', '', text)
    text = _html_unescape(text).replace('\xa0', ' ')
    return _escape_lt_outside_code(text)


_CODE_RE = re.compile(r'(```.*?```|`[^`\n]*`)', re.DOTALL)


def _escape_lt_outside_code(text: str) -> str:
    parts = _CODE_RE.split(text)
    return ''.join(p if i % 2 else p.replace('<', '&lt;') for i, p in enumerate(parts))


# ═══════════════════════════════════════════════════════════════════
# Markdown Report Generator
# ═══════════════════════════════════════════════════════════════════

def _t(text) -> str:
    """A plain-text value (title, name, label) on one Markdown line: "<" as
    "&lt;" so it can't act as raw HTML in a markdown viewer, as for the body
    fields, and newlines folded so it can't start a heading or list. These
    used to go out verbatim: a finding titled "<img src=x onerror=…>" was
    live HTML in the exported file, and "<svc_sql>" vanished when rendered."""
    return ' '.join(str(text or '').replace('<', '&lt;').split())


def _md_cell(text) -> str:
    """A value safe inside a Markdown table cell."""
    return _t(text).replace('|', '\\|')


class MarkdownReportGenerator:
    """Plain Markdown rendering of the report document: same content, order
    and portion marks as the PDF; the banner opens and closes the file."""

    def __init__(
        self,
        engagement: Engagement,
        sections: List[ReportSection],
        findings: List[Finding],
        testcases: List[TestCase],
        cleanup_artifacts: List[CleanupArtifact] = None,
        theme: Optional[ReportTheme] = None,
        finding_custom_fields=None,
        marking_profile=None,
        finding_statuses=None,
        detection_results=None,
        block_inputs=None,
    ):
        self.doc = build_report_document(
            engagement, sections, findings, testcases, cleanup_artifacts,
            theme=theme, marking_profile=marking_profile,
            finding_custom_fields=finding_custom_fields,
            default_title=_DEFAULTS['cover_title'],
            finding_statuses=finding_statuses, detection_results=detection_results,
            **(block_inputs or {}))

    @staticmethod
    def _p(mark) -> str:
        return f'{mark.token} ' if mark.token else ''

    def _mark_column(self) -> bool:
        m = self.doc.marking
        return bool(m and m.inline_marks)

    def generate(self) -> str:
        doc = self.doc
        parts = []
        if doc.banner:
            parts.append(f'**{_t(doc.banner.text)}**\n')
        parts.append(f'# {_t(doc.title)}: {_t(doc.engagement_name)}\n')
        parts.append(f'**Client:** {_t(doc.client)}  ')
        if doc.reference:
            parts.append(f'**Reference:** {_t(doc.reference)}  ')
        if doc.version:
            parts.append(f'**Version:** {_t(doc.version)}  ')
        parts.append(f'**Date:** {utcnow().strftime("%B %d, %Y")}\n')
        parts.append('---\n')

        render = {
            'TEXT': self._render_text_section,
            'FINDINGS': self._render_findings_section,
            'TESTCASES': self._render_testcases_section,
            'CLEANUP_ARTIFACTS': self._render_cleanup_artifacts_section,
        }
        for section in doc.sections:
            if section.kind in render:
                parts.append(render[section.kind](section))

        if doc.banner:
            statement = doc.marking.distribution_statement if doc.marking else None
            if statement:
                parts.append(f'_{_t(statement)}_\n')
            parts.append(f'**{_t(doc.banner.text)}**\n')
        return '\n'.join(parts)

    def _heading(self, section) -> str:
        return f'## {self._p(section.heading_mark)}{_t(section.title)}\n\n'

    def _fields(self, fields, level='####') -> str:
        return ''.join(f'{level} {_t(f.label)}\n\n{_markdown_from_html(f.markdown)}\n\n' for f in fields)

    def _render_text_section(self, section) -> str:
        md = self._heading(section)
        content = _markdown_from_html(section.content) if section.content else ''
        if content:
            md += content + '\n'
        return md + '\n'

    def _render_findings_section(self, section) -> str:
        doc = self.doc
        md = self._heading(section)
        if not doc.findings:
            return md + 'No findings recorded.\n\n'

        sm = self._p(doc.structural_mark)
        md += f'### {sm}Severity Summary\n\n'
        md += '| Severity | Count |\n|----------|-------|\n'
        for sev in SEVERITY_ORDER:
            md += f'| {sev} | {doc.severity_counts.get(sev, 0)} |\n'
        md += '\n'

        for f in doc.findings:
            md += f'### {f.ref}: {self._p(f.mark)}{_t(f.title)}\n\n'
            md += f'- **Severity:** {f.severity}\n'
            md += f'- **Status:** {_t(f.status_label)}\n'
            md += f'- **Affected Asset(s):** {", ".join(_t(a.name) for a in f.assets) or "N/A"}\n'
            if f.score['text']:
                md += f'- **{f.score["label"]}:** {f.score["text"]}\n'
            for label, value in f.custom_fields:
                md += f'- **{_t(label)}:** {_t(value)}\n'
            md += '\n' + self._fields(f.fields)
            md += self._evidence(f.evidence)
            md += '---\n\n'
        return md

    def _render_testcases_section(self, section) -> str:
        doc = self.doc
        md = self._heading(section)
        if not doc.testcases:
            return md + 'No test cases recorded.\n\n'

        mcol = self._mark_column()
        s = doc.testcase_summary
        det = doc.shows_detection
        md += (testcase_summary_line(s) + (f' · {doc.detection_summary}' if det else '') + '\n\n')
        md += ('| Mark ' if mcol else '') + '| # | Title | Category | Result |' + (' Detection |' if det else '') + '\n'
        md += ('|------' if mcol else '') + '|---|-------|----------|--------|' + ('-----------|' if det else '') + '\n'
        for t in doc.testcases:
            md += ((f'| {_md_cell(t.mark.token)} ' if mcol else '')
                   + f'| {t.number} | {_md_cell(t.title)} | {_md_cell(t.category)} | {t.status_label} |'
                   + (f' {_md_cell(t.detection)} |' if det else '') + '\n')
        md += '\n'

        for t in doc.testcases:
            md += f'### {t.number} {self._p(t.mark)}{_t(t.title)}\n\n'
            md += f'- **Result:** {t.status_label}\n'
            if det:
                md += f'- **Detection:** {_t(t.detection)}\n'
            if t.category:
                md += f'- **Category:** {_t(t.category)}\n'
            if t.assets:
                md += f'- **Assets:** {", ".join(_t(a) for a in t.assets)}\n'
            if t.findings:
                found = ', '.join(f'{f.ref + " " if f.ref else ""}{_t(f.title)} ({f.severity.title()})' for f in t.findings)
                md += f'- **Discovered Findings:** {found}\n'
            md += '\n' + self._fields(t.fields)
            md += self._evidence(t.evidence)
        return md

    def _evidence(self, items) -> str:
        """A finding's or test case's evidence, listed by caption with its mark."""
        if not items:
            return ''
        md = '#### Evidence\n\n'
        for e in items:
            cap = e.description or e.filename
            md += f'- {self._p(e.mark)}{_t(cap)}' + (f' [{_t(e.filename)}]' if e.description and e.filename else '') + '\n'
        return md + '\n'

    def _render_cleanup_artifacts_section(self, section) -> str:
        doc = self.doc
        md = self._heading(section)
        if not doc.cleanup:
            return md + 'No cleanup artifacts recorded.\n\n'

        mcol = self._mark_column()
        md += ('| Mark ' if mcol else '') + '| Title | Type | Status | Location |\n'
        md += ('|------' if mcol else '') + '|-------|------|--------|----------|\n'
        for ca in doc.cleanup:
            md += ((f'| {_md_cell(ca.mark.token)} ' if mcol else '')
                   + f'| {_md_cell(ca.title)} | {_md_cell(ca.artifact_type)} | {_md_cell(ca.status)} '
                   f'| {_md_cell(ca.location or "N/A")} |\n')
        md += '\n'

        for idx, ca in enumerate(doc.cleanup, 1):
            md += f'### {idx}. {self._p(ca.mark)}{_t(ca.title)}\n\n'
            md += f'- **Type:** {_t(ca.artifact_type)}\n'
            md += f'- **Status:** {_t(ca.status)}\n'
            if ca.location:
                md += f'- **Location:** {_t(ca.location)}\n'
            if ca.assets:
                md += f'- **Affected Asset(s):** {", ".join(_t(a) for a in ca.assets)}\n'
            if ca.finding_refs:
                md += f'- **Findings:** {", ".join(ca.finding_refs)}\n'
            md += '\n' + self._fields(ca.fields) + '---\n\n'
        return md
