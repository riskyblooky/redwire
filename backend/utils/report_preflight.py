"""Content checks for the report pre-flight (POST /reports/preflight) that
read the text the report will print:

- images that won't load: an inline image whose upload is gone (no
  markdown-image record, or its file missing from storage), an image linked
  from outside RedWire (reports embed only uploaded images), and evidence
  marked for the report whose file is missing;
- mentions of findings the report leaves out: a permanent number ("F07")
  that belongs to an excluded finding, a link to one (``/findings/<id>``),
  or a finding / figure mention (``rw:finding/<id>``, ``rw:figure/<id>``,
  ``utils/reports/xrefs.py``) of something the report does not hold, which
  prints "[finding not in this report]";
- report variables in text blocks that are unknown or have no value
  (``unknown_variable``): they are left as typed;
- possible unredacted secrets (private keys, AWS access keys, JWTs,
  ``password=...``). Warn only, and never echo the secret: the message shows
  a masked prefix.

Each warning names the record (section, finding, evidence) and the field.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# The finding fields a report prints (content.py _FINDING_FIELDS).
FINDING_TEXT_FIELDS = [
    ('description', 'Description'), ('impact', 'Impact'), ('steps_to_reproduce', 'Steps to Reproduce'),
    ('technical_details', 'Technical Details'), ('mitigations', 'Remediation'),
    ('fix_verification', 'How to confirm the fix'), ('references', 'References'),
]

# Storage lookups per pre-flight run (HEAD requests); past it, files aren't checked.
MAX_STORAGE_CHECKS = 200

_MD_IMAGE = re.compile(r'!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)')
_HTML_IMAGE = re.compile(r'<img\b[^>]*?\bsrc\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_MD_IMAGE_ID = re.compile(r'/markdown-images/([^/?#"\'\s)]+)')
_FINDING_LINK = re.compile(r'/findings/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})')
_FINDING_REF = re.compile(r'(?<![\w-])F(\d{2,5})(?![\w-])')

# (label, pattern, group holding the secret value)
_SECRETS = [
    ('private key', re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----'), 0),
    ('AWS access key', re.compile(r'(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])'), 0),
    ('JWT', re.compile(r'(?<![\w-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}'), 0),
    ('password', re.compile(
        r'(?i)(?<![\w-])(?:pass(?:word|wd)?|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)'
        r'\s*[:=]\s*["\']?([^\s"\'<>`]{4,})'), 1),
]
# Values that are already redacted or are placeholders.
_REDACTED = re.compile(r'^(?:[*xX•.#_-]+|<[^>]*>|\[[^\]]*\]|\{[^}]*\}|\$\{?\w+\}?|%\w+%|'
                       r'true|false|null|none|required|n/a|.*(?:redact|removed|hidden|placeholder|example|changeme|your[_-]?).*)$', re.IGNORECASE)


def mask_secret(value: str, show_head: bool = True) -> str:
    """A secret as a warning may show it: its length, and the first 4
    characters only for a token whose start is its type (AKIA, eyJh), never
    the rest. A password shows no characters at all."""
    value = value or ''
    head = value[:4] if show_head and len(value) >= 12 else ''
    return f'{head}…, {len(value)} characters' if head else f'{len(value)} characters'


def find_secrets(text: Optional[str]) -> list[tuple[str, str]]:
    """[(kind, masked)] for each kind of possible secret in ``text``, the
    first hit of each kind."""
    if not text:
        return []
    out = []
    for label, rx, group in _SECRETS:
        for m in rx.finditer(text):
            value = m.group(group)
            if label == 'password':
                if _REDACTED.match(value):
                    continue
                masked = mask_secret(value, show_head=False)
            elif label == 'private key':
                masked = 'a "BEGIN … PRIVATE KEY" block'
            else:
                masked = mask_secret(value)
            out.append((label, masked))
            break
    return out


def image_sources(text: Optional[str]) -> list[str]:
    if not text:
        return []
    return [*_MD_IMAGE.findall(text), *_HTML_IMAGE.findall(text)]


def markdown_image_id(src: str) -> Optional[str]:
    m = _MD_IMAGE_ID.search(src or '')
    return m.group(1).rsplit('.', 1)[0] if m else None


def finding_ref_numbers(text: Optional[str]) -> set[int]:
    return {int(n) for n in _FINDING_REF.findall(text or '')}


def finding_link_ids(text: Optional[str]) -> set[str]:
    return {x.lower() for x in _FINDING_LINK.findall(text or '')}


class _Text:
    """One piece of text the report prints, and where it lives."""
    __slots__ = ('text', 'field', 'where', 'finding_id', 'section_id', 'evidence_id')

    def __init__(self, text, field, where, finding_id=None, section_id=None, evidence_id=None):
        self.text, self.field, self.where = text, field, where
        self.finding_id, self.section_id, self.evidence_id = finding_id, section_id, evidence_id


async def content_warnings(db: AsyncSession, engagement_id: str, text_sections, included, refs: dict,
                           excluded: Iterable, storage=None, *, figures: Optional[set] = None,
                           variable_values: Optional[dict] = None) -> list[dict]:
    """Warnings (PreflightWarning fields) for the text the report prints.

    ``text_sections``: the layout's text blocks, as objects with ``id``,
    ``title`` and ``content`` (a linked block carrying its library item's
    text); ``included``: the findings in the report (evidence loaded),
    ``refs`` their {id: "F03"}; ``excluded``: the engagement's other
    findings. ``figures``: the evidence ids the report prints as figures
    (None: every image of an included finding marked for the report).
    ``variable_values``: the report variables known now (``variables.issues``)."""
    from models.markdown_image import MarkdownImage
    from utils.reports import variables as _vars
    from utils.reports import xrefs as _xrefs

    texts: list[_Text] = []
    for s in text_sections:
        name = f'“{s.title or "Untitled section"}”'
        texts.append(_Text(s.content, 'Text', name, section_id=s.id))
    block_texts = list(texts)
    evidence = []
    for f in included:
        name = f'{refs[f.id]} {f.title or "Untitled"}'
        for key, label in FINDING_TEXT_FIELDS:
            texts.append(_Text(getattr(f, key, None), label, name, finding_id=f.id))
        for e in (f.evidence or []):
            if e.include_in_report:
                evidence.append((f, name, e))
                texts.append(_Text(e.description, 'Evidence caption', f'{name} (evidence {e.original_filename})',
                                   finding_id=f.id, evidence_id=e.id))

    warnings: list[dict] = []

    def warn(kind, t: _Text, message, field=None):
        warnings.append({'kind': kind, 'message': message, 'finding_id': t.finding_id,
                         'section_id': t.section_id, 'evidence_id': t.evidence_id,
                         'field': field or t.field})

    # ── Images ────────────────────────────────────────────────────────
    wanted: dict[str, list] = {}
    for t in texts:
        if t.evidence_id:
            continue
        for src in image_sources(t.text):
            mid = markdown_image_id(src)
            if mid:
                wanted.setdefault(mid, []).append(t)
            elif not src.startswith('data:'):
                warn('missing_image', t, f'{t.where}: {t.field} links an image from outside RedWire '
                                         f'({src[:60]}), which reports don\'t embed. Upload it instead.')
    rows = {}
    if wanted:
        rows = {r.id: r for r in (await db.execute(select(MarkdownImage).where(
            MarkdownImage.id.in_(list(wanted)),
            (MarkdownImage.engagement_id == engagement_id) | (MarkdownImage.scope == 'library'),
        ))).scalars().all()}

    checks: list[tuple[str, callable]] = []  # (storage key, on-missing)
    for mid, where in wanted.items():
        row = rows.get(mid)
        for t in dict.fromkeys(where):
            if row is None:
                warn('missing_image', t, f'{t.where}: an image in {t.field} no longer exists, so it is left out.')
            else:
                checks.append((row.storage_key, lambda t=t: warn(
                    'missing_image', t, f'{t.where}: an image in {t.field} is missing from storage, so it is left out.')))
    for f, name, e in evidence:
        if not e.filename:
            continue
        t = _Text(None, 'Evidence', name, finding_id=f.id, evidence_id=e.id)
        checks.append((e.filename, lambda t=t, e=e: warn(
            'missing_image', t, f'{t.where}: evidence file {e.original_filename} is missing from storage.')))
    if storage is not None and checks:
        sem = asyncio.Semaphore(8)

        async def exists(key) -> bool:
            async with sem:
                try:
                    return await storage.head_object(key) is not None
                except Exception:  # can't tell (storage down): don't cry wolf
                    logger.warning('Pre-flight: could not check %s', key, exc_info=True)
                    return True
        found = await asyncio.gather(*(exists(k) for k, _ in checks[:MAX_STORAGE_CHECKS]))
        for (_, on_missing), ok in zip(checks, found):
            if not ok:
                on_missing()

    # ── Mentions of findings the report leaves out ──────────────────────
    excluded = list(excluded)
    by_number = {f.report_number: f for f in excluded if getattr(f, 'report_number', None)}
    by_id = {str(f.id).lower(): f for f in excluded}
    included_ids = {str(f.id).lower() for f in included}
    if figures is None:
        figures = {e.id for f in included for e in (f.evidence or [])
                   if e.include_in_report and (e.mime_type or '').lower().startswith('image/')}
    figure_ids = {str(x).lower() for x in figures}
    for t in texts:
        seen_m = set()
        for kind, tid in _xrefs.mentions(t.text):
            if (kind, tid) in seen_m:
                continue
            seen_m.add((kind, tid))
            if kind == 'finding' and tid not in included_ids:
                f = by_id.get(tid)
                what = f'“{f.title or "Untitled"}”' if f is not None else 'a finding'
                warn('excluded_reference', t,
                     f'{t.where}: {t.field} mentions {what}, which this report leaves out; '
                     f'it prints “{_xrefs.EXCLUDED["finding"]}”.')
            elif kind == 'figure' and tid not in figure_ids:
                warn('excluded_reference', t,
                     f'{t.where}: {t.field} mentions a figure this report does not print; '
                     f'it prints “{_xrefs.EXCLUDED["figure"]}”.')
    if by_number or by_id:
        for t in texts:
            if not t.text:
                continue
            seen = set()
            for n in sorted(finding_ref_numbers(t.text)):
                f = by_number.get(n)
                if f is not None and f.id not in seen:
                    seen.add(f.id)
                    warn('excluded_reference', t,
                         f'{t.where}: {t.field} mentions F{n:02d} ({f.title or "Untitled"}), which this report leaves out.')
            for fid in sorted(finding_link_ids(t.text)):
                f = by_id.get(fid)
                if f is not None and f.id not in seen:
                    seen.add(f.id)
                    warn('excluded_reference', t,
                         f'{t.where}: {t.field} links to “{f.title or "Untitled"}”, which this report leaves out.')

    # ── Report variables left as typed ─────────────────────────────────
    for t in block_texts:
        unknown, unavailable = _vars.issues(t.text, variable_values)
        parts = []
        if unknown:
            parts.append(f'unknown {", ".join("{{ " + n + " }}" for n in unknown)}')
        if unavailable:
            parts.append(f'no value for {", ".join("{{ " + n + " }}" for n in unavailable)}')
        if parts:
            warn('unknown_variable', t,
                 f'{t.where}: {"; ".join(parts)}. Left as typed in the report.')

    # ── Possible secrets ───────────────────────────────────────────────
    for t in texts:
        for label, masked in find_secrets(t.text):
            warn('possible_secret', t, f'{t.where}: possible unredacted {label} in {t.field} ({masked}).')
    return warnings


# ── size (the new PDF engine's memory ceiling) ──────────────────────────────

def size_warning(sections, included_findings) -> Optional[dict]:
    """A ``too_large`` warning when a report built with the new PDF engine
    is estimated at over 80% of the pages its memory ceiling allows
    (``PDF_RENDER_MAX_RSS_MB``; docs/report-engine-weasyprint.md 3.3). A
    rough per-finding estimate; None when comfortably below."""
    from utils.reports.paged import TOO_LARGE_ADVICE, estimate_pages, max_pages

    def kind(s):
        return str(getattr(s.section_type, 'value', s.section_type) or '').upper()

    images = sum(1 for f in included_findings for e in (getattr(f, 'evidence', None) or [])
                 if getattr(e, 'include_in_report', False)
                 and (getattr(e, 'mime_type', None) or '').lower().startswith('image/'))
    pages = estimate_pages(len(included_findings), images,
                           sum(1 for s in sections if kind(s) == 'TEXT'),
                           sum(1 for s in sections if kind(s) in ('TESTCASES', 'CLEANUP_ARTIFACTS')))
    limit = max_pages()
    if pages <= 0.8 * limit:
        return None
    return {'kind': 'too_large',
            'message': f'This report is about {pages} pages; the new PDF engine builds up to about '
                       f'{limit} pages in one file{" and may refuse it" if pages > limit else ""}. '
                       f'{TOO_LARGE_ADVICE}'}


def block_notes(sections, report_format: Optional[str] = None, pdf_engine: Optional[str] = None) -> list[dict]:
    """``block_unsupported`` notes: blocks of the layout a format leaves out
    (docs/report-engine-weasyprint.md 9.2: never silently). With a
    ``report_format`` (and, for pdf, the engine it resolves to), only the
    blocks that format skips; without one, every block some document format
    skips, naming those formats. The spreadsheet and the JSON exports are
    data, not documents: they lay out no blocks, so they get no note."""
    from utils.reports import blocks
    from utils.reports.blocks.base import DOCUMENT_FORMATS, FORMAT_LABELS, PDF, PDF_CLASSIC

    if report_format is None:
        wanted = DOCUMENT_FORMATS
    elif report_format == 'pdf':
        wanted = (PDF_CLASSIC,) if pdf_engine == 'reportlab' else (PDF,)
    elif report_format in DOCUMENT_FORMATS:
        wanted = (report_format,)
    else:
        return []
    notes = []
    for sp in blocks.specs(sections):
        block = blocks.get(sp.kind)
        # The formats that print the block as configured (an option such as
        # the attack narrative's timeline can be printed by fewer formats
        # than the kind): a format that prints the kind but not the option
        # prints the block in part.
        full = block.formats_of(sp.options)
        skipped = [f for f in wanted if f not in block.formats]
        partly = [f for f in wanted if f in block.formats and f not in full]
        name = sp.title or block.label
        if skipped:
            where = ', '.join(FORMAT_LABELS[f] for f in skipped)
            notes.append({'kind': 'block_unsupported', 'section_id': sp.section_id,
                          'message': f'“{name}” ({block.label}) is left out of the {where} '
                                     f'{"report" if len(skipped) == 1 else "reports"}: only '
                                     f'{", ".join(FORMAT_LABELS[f] for f in full)} '
                                     f'{"prints" if len(full) == 1 else "print"} it.'})
        elif partly:
            where = ', '.join(FORMAT_LABELS[f] for f in partly)
            what = getattr(block.module, 'partial_what', lambda o: 'part of it')(sp.options)
            notes.append({'kind': 'block_unsupported', 'section_id': sp.section_id,
                          'message': f'“{name}” ({block.label}) is printed in part by the {where} '
                                     f'{"report" if len(partly) == 1 else "reports"}: {what} only by '
                                     f'{", ".join(FORMAT_LABELS[f] for f in full)}.'})
    return notes


async def retest_notes(db: AsyncSession, engagement_id: str, specs) -> list[dict]:
    """``no_baseline`` warnings: a retest results block with no issued
    report to compare with (none issued, none that recorded its finding
    numbers, or the chosen one is not an issued report of this engagement).
    The block then prints that line instead of the comparison."""
    from models.engagement_report import EngagementReport
    from utils.reports.blocks.retest_results import choose_baseline
    retest = [sp for sp in specs if sp.kind == 'retest_results']
    if not retest:
        return []
    rows = (await db.execute(
        select(EngagementReport.id, EngagementReport.finding_numbers)
        .where(EngagementReport.engagement_id == engagement_id, EngagementReport.issued_at.is_not(None))
        .order_by(EngagementReport.issued_at, EngagementReport.id))).all()
    baselines = [{'id': r[0], 'numbers': r[1] if isinstance(r[1], dict) else {}} for r in rows]
    out = []
    for sp in retest:
        base, why = choose_baseline(baselines, sp.options.get('baseline'))
        if base is None:
            out.append({'kind': 'no_baseline', 'section_id': sp.section_id,
                        'message': f'“{sp.title or "Retest results"}”: {why}'})
    return out
