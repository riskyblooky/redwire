"""The seven starting layouts (docs/report-engine-weasyprint.md 9.7).

Seeded as system layout templates (``report_layout_templates.is_system``),
found by ``slug``, each naming the engagement types it is the starting
layout for (``engagement_types``; the Reporting tab offers it, preselected,
to an engagement of that type with no layout yet).

``ensure_starting_layouts(db)`` runs at every start (``seed_defaults``). It
creates a missing template and **repairs** an existing one without undoing
what an administrator did to it:

- a template is never deleted, renamed, re-described or reordered;
- a block is never deleted, and its title, text, options, marking and page
  break are never changed: the repair rule works only on blocks the seed
  has never offered before. Every seed block has a key (``<slug>/<key>``)
  recorded in the seed ledger (``utils/seed_ledger.py``, kind
  ``starting_layout_blocks``) once offered, so a block an administrator
  removed is not brought back;
- a seed block not yet offered (a block kind added in a later release, such
  as the phase 4 kinds below) is added once, after the block that precedes
  it in the seed (or at the end), unless the template already has an
  equivalent (same kind; for text, same title or library item), in which
  case it is only recorded;
- a block whose ``block_type`` the registry doesn't know (written by
  another version) and whose title matches a seed block gets that block's
  type and options; every block's ``section_type`` is realigned with its
  type (the old engines read it);
- layout-wide ``settings`` gain the keys the seed sets and the template
  lacks (``kind`` for the letters, ``cover_title`` for the executive
  brief), existing values are kept (a cover title cleared in the editor
  is stored as null and stays cleared). The other layouts' cover titles
  (2.9, ``ledger_settings``) are applied once, ledger key
  ``<slug>@settings.cover_title``, and only while the template's title is
  unset (missing, null or empty), so an administrator's title is kept;
  ``engagement_types`` is filled only when it was never set (NULL; an
  emptied list is a choice).

Blocks of a kind the registry doesn't know yet are left out when seeding
and added by the repair once the kind exists (``DEFERRED`` lists what is
waiting; empty since M10 added ``detection_results``, ``attack_coverage``
and ``retest_results``, which an install seeded before reaches by repair).

A repair never changes an existing block's options, with one exception
(``OPTION_UPGRADES``): when a later release changes what a seed block's
option *defaulted to in the seed*, a block whose options are still exactly
the old seed's gets the new ones, once (ledger key
``<slug>/<key>@<name>``). A block whose options were edited is left
alone. M10: the red team layout's attack narrative, seeded as the graph
before the timeline existed, becomes ``mode: both``. ``TEXT_UPGRADES`` does
the same for a seed text block's text (2.9: counts worded to read right for
any number), when the text is still exactly the old seed's.

A layout imported into an engagement is a copy (``report_layouts.py``
``import_layout_from_template``): no repair reaches it.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select

LEDGER_KIND = 'starting_layout_blocks'

# What the seed would print but can't yet: kind → what it waits for.
DEFERRED: dict = {}

# (slug, block key, name, the options the seed used to store, the new ones):
# a block still holding exactly the old seed options gets the new ones once.
OPTION_UPGRADES = (
    ('red-team', 'attack_narrative', 'mode=both', {'mode': 'graph'}, {'mode': 'both'}),
)


@dataclass(frozen=True)
class SeedBlock:
    key: str                          # stable within its layout: <slug>/<key> in the ledger
    kind: str
    title: str
    options: dict = field(default_factory=dict)
    content: str = ''
    ref: Optional[str] = None         # a library item's slug (seed_defaults.SYSTEM_CONTENT_ITEMS)
    page_break: bool = False


@dataclass(frozen=True)
class SeedLayout:
    slug: str
    name: str
    description: str
    blocks: tuple
    settings: dict = field(default_factory=dict)
    # Seed names of engagement types (seed_defaults._DEFAULT_CONFIGURABLE_TYPES),
    # and words that pick the installation's own names for the same types.
    engagement_types: tuple = ()
    type_words: tuple = ()
    # Settings keys a repair applies once (ledger key ``<slug>@settings.<key>``)
    # and only while the template's own value is unset (missing, null or
    # empty: the editor stores every key, null when blank). Other keys are
    # merged in whenever the template lacks them.
    ledger_settings: tuple = ()


# ── text ────────────────────────────────────────────────────────────────────

# Counts read right for any number (2.9: "1 were detected", "1 findings"):
# a figure follows a label or stands as an adjective, never before a noun
# or verb that would have to agree with it.
_COUNTS = ('Findings by severity: {{ counts.critical }} critical, {{ counts.high }} high, {{ counts.medium }} '
           'medium, {{ counts.low }} low and {{ counts.info }} informational ({{ counts.findings }} in total)')

_EXEC_SUMMARY = (
    '{{ client.name }} engaged the assessment team to carry out the assessment {{ engagement.name }} '
    '({{ engagement.type }}) between {{ engagement.start_date }} and {{ engagement.end_date }}.\n\n'
    + _COUNTS + '. Still open: {{ counts.open }}.\n\n'
    '**[PLACEHOLDER: the overall conclusion in two or three sentences, for a non-technical reader: how '
    'exposed the organisation is, the risks that matter most, and what to do first.]**')

_RED_TEAM_SUMMARY = (
    '{{ client.name }} engaged the red team to emulate a determined adversary against its organisation '
    'between {{ engagement.start_date }} and {{ engagement.end_date }}, and to measure how far an attacker '
    'could get and how much of it was detected.\n\n'
    'Test cases run: {{ counts.testcases.total }}. Attacks that succeeded: {{ counts.testcases.passed }}; '
    'detected: {{ counts.testcases.detected }}; not detected: {{ counts.testcases.missed }}. '
    + _COUNTS + '.\n\n'
    '**[PLACEHOLDER: the objectives, whether they were reached, and the defensive gaps that mattered most.]**')

_BRIEF_ANSWER = (
    '**[PLACEHOLDER: the answer in one paragraph: how secure is {{ client.name }} against the threats this '
    'assessment looked at, and what is the single most important thing to do?]**\n\n'
    'The assessment {{ engagement.name }} ({{ engagement.type }}) ran from {{ engagement.start_date }} to '
    '{{ engagement.end_date }} and identified {{ counts.critical }} critical and {{ counts.high }} high '
    'findings, listed below.')

_BRIEF_NEXT = (
    '1. **[PLACEHOLDER: the first action, who owns it and by when.]**\n'
    '2. **[PLACEHOLDER: the second action.]**\n'
    '3. Retest the critical and high findings once they are fixed.')

_RETEST_OPENING = (
    'Dear {{ client.contact_name }},\n\n'
    'Following the assessment {{ engagement.name }} ({{ engagement.type }}), the assessment team retested '
    'the findings reported to {{ client.name }} to confirm whether they have been fixed. '
    'The table below gives each finding its status after the retest. Remediated now: '
    '{{ counts.remediated }} of {{ counts.findings }}.')

_SIGN_OFF = ('Yours sincerely,\n\n'
             '**[PLACEHOLDER: name, role and organisation of the signatory.]**')

_ATTESTATION_OPENING = (
    'To whom it may concern,\n\n'
    '{{ client.name }} engaged **[PLACEHOLDER: your organisation]** to carry out the assessment '
    '{{ engagement.name }} ({{ engagement.type }}) between {{ engagement.start_date }} and '
    '{{ engagement.end_date }}.\n\n'
    '**[PLACEHOLDER: what was tested, in one or two sentences: the systems, applications or sites in scope, '
    'and the approach.]**')

_ATTESTATION_STATEMENT = (
    _COUNTS + '. Recorded as remediated: {{ counts.remediated }}.\n\n'
    'This letter confirms that the assessment described above took place. It does not describe individual '
    'findings, which have been reported to {{ client.name }} separately, and it does not certify that the '
    'systems tested are free of vulnerabilities.\n\n' + _SIGN_OFF)


# The seed texts of 2.8, before the counts read right for any number: a
# seeded block still holding exactly one of these gets the new text, once
# (TEXT_UPGRADES).
_OLD_COUNTS = ('{{ counts.findings }} findings: {{ counts.critical }} critical, {{ counts.high }} high, '
               '{{ counts.medium }} medium, {{ counts.low }} low and {{ counts.info }} informational')
_OLD_EXEC_SUMMARY = (
    '{{ client.name }} engaged the assessment team to carry out the assessment {{ engagement.name }} '
    '({{ engagement.type }}) between {{ engagement.start_date }} and {{ engagement.end_date }}.\n\n'
    'The assessment identified ' + _OLD_COUNTS + '. {{ counts.open }} remain open.\n\n'
    '**[PLACEHOLDER: the overall conclusion in two or three sentences, for a non-technical reader: how '
    'exposed the organisation is, the risks that matter most, and what to do first.]**')
_OLD_RED_TEAM_SUMMARY = (
    '{{ client.name }} engaged the red team to emulate a determined adversary against its organisation '
    'between {{ engagement.start_date }} and {{ engagement.end_date }}, and to measure how far an attacker '
    'could get and how much of it was detected.\n\n'
    'The team ran {{ counts.testcases.total }} test cases: {{ counts.testcases.passed }} attacks succeeded, '
    '{{ counts.testcases.detected }} were detected and {{ counts.testcases.missed }} were not. '
    'The exercise identified ' + _OLD_COUNTS + '.\n\n'
    '**[PLACEHOLDER: the objectives, whether they were reached, and the defensive gaps that mattered most.]**')
_OLD_RETEST_OPENING = (
    'Dear {{ client.contact_name }},\n\n'
    'Following the assessment {{ engagement.name }} ({{ engagement.type }}), the assessment team retested '
    'the findings reported to {{ client.name }} to confirm whether they have been fixed. '
    'The table below gives each finding its status after the retest: {{ counts.remediated }} of '
    '{{ counts.findings }} are now remediated.')
_OLD_ATTESTATION_STATEMENT = (
    'The assessment identified ' + _OLD_COUNTS + '. Of these, {{ counts.remediated }} are recorded as '
    'remediated.\n\n'
    'This letter confirms that the assessment described above took place. It does not describe individual '
    'findings, which have been reported to {{ client.name }} separately, and it does not certify that the '
    'systems tested are free of vulnerabilities.\n\n' + _SIGN_OFF)

# (slug, block key, name, the text the seed used to store, the new one): a
# block still holding exactly the old seed text gets the new one once
# (ledger key ``<slug>/<key>@<name>``); an edited text is left alone.
TEXT_UPGRADES = (
    *((slug, 'summary', 'counts-wording', _OLD_EXEC_SUMMARY, _EXEC_SUMMARY)
      for slug in ('external-pentest', 'internal-pentest', 'web-application')),
    ('red-team', 'summary', 'counts-wording', _OLD_RED_TEAM_SUMMARY, _RED_TEAM_SUMMARY),
    ('retest-letter', 'opening', 'counts-wording', _OLD_RETEST_OPENING, _RETEST_OPENING),
    ('attestation-letter', 'statement', 'counts-wording', _OLD_ATTESTATION_STATEMENT, _ATTESTATION_STATEMENT),
)


def _t(key, title, content='', ref=None, show_title=True, page_break=False):
    return SeedBlock(key, 'text', title, {} if show_title else {'show_title': False}, content, ref, page_break)


def _b(key, kind, title, options=None, page_break=False):
    return SeedBlock(key, kind, title, dict(options or {}), '', None, page_break)


_COVER = _b('cover', 'cover', 'Cover')
_CONTENTS = _b('contents', 'contents', 'Contents')
_SEVERITY = _b('severity_definitions', 'severity_definitions', 'Severity definitions', page_break=True)
_DOC_CONTROL = _b('document_control', 'document_control', 'Document control', page_break=True)
_FIX_PRIORITIES = _b('fix_priorities', 'fix_priorities', 'Fixes that break the attack paths',
                     {'hide_when_empty': True})
_DETAILS_PAGED = _b('finding_details', 'finding_details', 'Findings in detail',
                    {'layout': 'page_each', 'compact_from': 'LOW'}, page_break=True)


def _pentest_blocks(*, internal: bool) -> tuple:
    out = [
        _COVER, _CONTENTS,
        _t('summary', 'Executive summary', _EXEC_SUMMARY),
        _b('key_facts', 'key_facts', 'Key facts'),
        # Its own page (until 2.9 the overview always took one; the
        # 2.9 migration gave every existing overview this page break).
        _b('risk_overview', 'risk_overview', 'Risk overview', page_break=True),
        _b('findings_summary', 'findings_summary', 'Summary of findings', page_break=True),
    ]
    if internal:
        out.append(_b('attack_narrative', 'attack_narrative', 'Attack narrative', {'mode': 'graph'}))
        # 2.8: an install seeded before gets it by repair, after the narrative.
        out.append(_FIX_PRIORITIES)
    out += [
        _t('method', 'Scope and method', ref='methodology', page_break=True),
        _b('scope_assets', 'scope_assets', 'Systems in scope'),
        _DETAILS_PAGED, _SEVERITY,
    ]
    if internal:
        out.append(_b('test_cases', 'test_cases', 'Appendix: test cases', page_break=True))
    out.append(_DOC_CONTROL)
    return tuple(out)


STARTING_LAYOUTS: tuple = (
    SeedLayout(
        'external-pentest', 'External penetration test',
        'Starting layout for an external (internet-facing) penetration test: summary, key facts, risk '
        'overview, findings, scope and method, each finding on its own page.',
        _pentest_blocks(internal=False),
        settings={'cover_title': 'External Penetration Test Report'}, ledger_settings=('cover_title',),
        engagement_types=('External Penetration Test',), type_words=('external',)),
    SeedLayout(
        'internal-pentest', 'Internal penetration test',
        'As the external layout, with the attack narrative after the findings summary and the test cases '
        'as an appendix.',
        _pentest_blocks(internal=True),
        settings={'cover_title': 'Internal Penetration Test Report'}, ledger_settings=('cover_title',),
        engagement_types=('Internal Penetration Test',), type_words=('internal',)),
    SeedLayout(
        'web-application', 'Web application test',
        'Starting layout for a web application test: findings with description, impact, steps and fix.',
        (
            _COVER, _CONTENTS,
            _t('summary', 'Summary', _EXEC_SUMMARY),
            _b('risk_overview', 'risk_overview', 'Risk overview', page_break=True),
            _b('findings_summary', 'findings_summary', 'Summary of findings', page_break=True),
            _b('scope_assets', 'scope_assets', 'Applications in scope'),
            _t('method', 'Method', ref='methodology', page_break=True),
            _b('finding_details', 'finding_details', 'Findings in detail', {
                'fields': ['description', 'impact', 'steps_to_reproduce', 'mitigations', 'fix_verification',
                           'references'],
                'field_labels': {'mitigations': 'How to fix'}}, page_break=True),
            _SEVERITY,
        ),
        settings={'cover_title': 'Web Application Security Assessment'}, ledger_settings=('cover_title',),
        engagement_types=('Web Application Test',), type_words=('web app',)),
    SeedLayout(
        'red-team', 'Red team',
        'Starting layout for a red team exercise: the attack narrative, findings flowing on, the test cases '
        'with detection results, and the cleanup record.',
        (
            _COVER, _CONTENTS,
            _t('summary', 'Executive summary', _RED_TEAM_SUMMARY),
            _b('key_facts', 'key_facts', 'Key facts', {'facts': [
                {'figure': 'testcases'}, {'figure': 'attacks_succeeded'}, {'figure': 'missed'},
                {'figure': 'findings'}]}),
            _b('attack_narrative', 'attack_narrative', 'Attack narrative', {'mode': 'both'}, page_break=True),
            _FIX_PRIORITIES,
            # Phase 4 (M10): an install seeded before M10 gets these by repair.
            _b('detection_results', 'detection_results', 'Detection results', page_break=True),
            _b('attack_coverage', 'attack_coverage', 'ATT&CK coverage', page_break=True),
            _b('findings_summary', 'findings_summary', 'Summary of findings', page_break=True),
            _b('finding_details', 'finding_details', 'Findings in detail', {'layout': 'flow'}),
            _b('test_cases', 'test_cases', 'Test cases', page_break=True),
            _b('cleanup', 'cleanup', 'Cleanup', page_break=True),
            _DOC_CONTROL,
        ),
        settings={'cover_title': 'Red Team Assessment Report'}, ledger_settings=('cover_title',),
        engagement_types=('Red Team', 'Purple Team'), type_words=('red team', 'purple team')),
    SeedLayout(
        'retest-letter', 'Retest letter',
        'A letter giving each finding its status after a retest.',
        (
            _t('opening', 'Retest results', _RETEST_OPENING),
            # Phase 4 (M10): an install seeded before M10 gets it by repair.
            # Under the opening (titled "Retest results" itself): no heading of its own.
            _b('retest_results', 'retest_results', 'Retest results', {'show_title': False}),
            _b('findings_summary', 'findings_summary', 'Findings and their status', {
                'columns': ['ref', 'title', 'severity', 'status'], 'show_distribution': False,
                'show_title': False}),
            _t('sign_off', 'Sign-off', _SIGN_OFF, show_title=False),
        ),
        # A letter prints no cover: the title is the PDF's Title and Subject.
        settings={'kind': 'letter', 'cover_title': 'Retest Letter'}, ledger_settings=('cover_title',)),
    SeedLayout(
        'executive-brief', 'Executive brief',
        'Two pages for leadership: the answer, key facts, the risk overview, the critical and high findings '
        'and next steps.',
        (
            _COVER,
            _t('answer', 'The answer', _BRIEF_ANSWER),
            _b('key_facts', 'key_facts', 'Key facts'),
            _b('risk_overview', 'risk_overview', 'Risk overview', {'show_exposure': False}),
            _b('findings_summary', 'findings_summary', 'Critical and high findings', {
                'severities': ['CRITICAL', 'HIGH'], 'columns': ['ref', 'title', 'severity', 'score', 'status'],
                'show_distribution': False}),
            _t('next_steps', 'Next steps', _BRIEF_NEXT),
        ),
        # The title is "Executive brief" whatever the theme's title is. Two
        # pages: a letterhead on the first page in place of a full-page cover
        # (2.9; applied once to a seeded brief whose kind was never set).
        settings={'cover_title': 'Executive brief', 'kind': 'letter'}, ledger_settings=('kind',)),
    SeedLayout(
        'attestation-letter', 'Attestation letter',
        'A letter confirming the testing took place, for third parties: who tested what and when, and the '
        'number of findings by severity. It has no findings block, so no finding title, asset or evidence '
        'can reach it.',
        (
            _t('opening', 'Attestation of security testing', _ATTESTATION_OPENING),
            _b('facts_severity', 'key_facts', 'Findings by severity', {'facts': [
                {'figure': 'critical'}, {'figure': 'high'}, {'figure': 'medium'}, {'figure': 'low'}]}),
            _b('facts_totals', 'key_facts', 'Totals', {'show_title': False, 'facts': [
                {'figure': 'info'}, {'figure': 'findings', 'label': 'Total findings'},
                {'figure': 'remediated', 'label': 'Fixed'}]}),
            _t('statement', 'Statement', _ATTESTATION_STATEMENT, show_title=False),
        ),
        settings={'kind': 'letter', 'cover_title': 'Attestation Letter'}, ledger_settings=('cover_title',)),
)

SLUGS = tuple(layout.slug for layout in STARTING_LAYOUTS)


def by_slug(slug: str) -> Optional[SeedLayout]:
    return next((x for x in STARTING_LAYOUTS if x.slug == slug), None)


# ── seeding and repair ──────────────────────────────────────────────────────

def engagement_types_for(layout: SeedLayout, installed: list[str]) -> list[str]:
    """The seed's type names, plus the installation's own engagement types
    (configurable types) that name the same thing ("External Pentest")."""
    out = list(layout.engagement_types)
    for name in installed:
        low = name.lower()
        if any(w in low for w in layout.type_words) and name not in out:
            out.append(name)
    return out


def _seedable(sb: SeedBlock) -> bool:
    """Whether this version can store the block: its kind exists and its
    options validate."""
    from utils.reports import blocks
    if blocks.get(sb.kind) is None:
        return False
    try:
        blocks.validate_options(sb.kind, sb.options)
    except blocks.BlockOptionsError:
        return False
    return True


def _row_fields(sb: SeedBlock, library: dict) -> dict:
    from utils.reports.blocks.legacy import section_type_for
    from models.report_layout import SectionType
    ref_id = library.get(sb.ref) if sb.ref else None
    content = sb.content
    if sb.ref and not ref_id:
        # The library item is gone (or not seeded yet): its starter text,
        # so the block is still useful.
        from seed_defaults import SYSTEM_CONTENT_ITEMS
        content = next((c() for slug, _n, _d, _t2, c in SYSTEM_CONTENT_ITEMS if slug == sb.ref), '')
    st = section_type_for(sb.kind)
    return {'block_type': sb.kind, 'section_type': SectionType(st) if st else None, 'title': sb.title,
            'content': '' if ref_id else content, 'content_ref_id': ref_id, 'options': dict(sb.options) or None,
            'page_break_before': bool(sb.page_break)}


def _matches(row, sb: SeedBlock, library: dict) -> bool:
    """Whether a template row stands for a seed block (for a block the
    ledger has no record of)."""
    if (row.block_type or 'text') != sb.kind:
        return False
    if sb.kind != 'text':
        return True
    if sb.ref and row.content_ref_id and row.content_ref_id == library.get(sb.ref):
        return True
    return (row.title or '').strip().lower() == sb.title.strip().lower()


async def _library_ids(db) -> dict:
    from models.report_content_item import ReportContentItem
    rows = (await db.execute(select(ReportContentItem.slug, ReportContentItem.id)
                             .where(ReportContentItem.slug.is_not(None)))).all()
    return {slug: id_ for slug, id_ in rows}


async def _installed_engagement_types(db) -> list[str]:
    from models.configurable_type import ConfigurableType
    return list((await db.execute(select(ConfigurableType.name)
                                  .where(ConfigurableType.category == 'engagement')
                                  .order_by(ConfigurableType.sort_order, ConfigurableType.name))).scalars().all())


@dataclass
class SeedResult:
    created: list = field(default_factory=list)       # slugs
    added_blocks: list = field(default_factory=list)  # "<slug>/<key>"
    fixed_blocks: int = 0
    upgraded_options: list = field(default_factory=list)  # "<slug>/<key>@<name>"
    upgraded_texts: list = field(default_factory=list)    # "<slug>/<key>@<name>"
    settings_added: list = field(default_factory=list)    # "<slug>@<setting>"

    def __bool__(self):
        return bool(self.created or self.added_blocks or self.fixed_blocks or self.upgraded_options
                    or self.upgraded_texts or self.settings_added)

    def summary(self) -> str:
        parts = []
        if self.created:
            parts.append(f"+{len(self.created)} ({', '.join(self.created)})")
        if self.added_blocks:
            parts.append(f"+{len(self.added_blocks)} blocks ({', '.join(self.added_blocks)})")
        if self.fixed_blocks:
            parts.append(f'{self.fixed_blocks} blocks repaired')
        if self.upgraded_options:
            parts.append(f"options updated ({', '.join(self.upgraded_options)})")
        if self.upgraded_texts:
            parts.append(f"texts updated ({', '.join(self.upgraded_texts)})")
        if self.settings_added:
            parts.append(f"settings added ({', '.join(self.settings_added)})")
        return '; '.join(parts)


async def ensure_starting_layouts(db) -> SeedResult:
    """Create the starting layouts that are missing and repair the others
    (module docstring). Flushes; the caller commits."""
    from sqlalchemy.orm import selectinload
    from models.report_layout import SectionType
    from models.report_layout_template import ReportLayoutTemplate, ReportLayoutTemplateSection
    from utils.reports import blocks
    from utils.reports.blocks.legacy import section_type_for
    from utils.seed_ledger import SeedLedger

    result = SeedResult()
    library = await _library_ids(db)
    installed = await _installed_engagement_types(db)
    ledger = await SeedLedger.open(db, LEDGER_KIND, ReportLayoutTemplate)
    existing = {t.slug: t for t in (await db.execute(
        select(ReportLayoutTemplate).where(ReportLayoutTemplate.slug.in_(SLUGS))
        .options(selectinload(ReportLayoutTemplate.sections))
        .execution_options(populate_existing=True))).scalars().all()}

    for layout in STARTING_LAYOUTS:
        tpl = existing.get(layout.slug)
        if tpl is None:
            tpl = ReportLayoutTemplate(
                id=str(uuid.uuid4()), name=layout.name, description=layout.description, slug=layout.slug,
                is_system=True, settings=dict(layout.settings) or None,
                engagement_types=engagement_types_for(layout, installed))
            db.add(tpl)
            n = 0
            for sb in layout.blocks:
                if not _seedable(sb):
                    continue
                db.add(ReportLayoutTemplateSection(id=str(uuid.uuid4()), template_id=tpl.id, sort_order=n,
                                                   **_row_fields(sb, library)))
                n += 1
                ledger.mark(f'{layout.slug}/{sb.key}')
            for slug, key, name, *_ in (*OPTION_UPGRADES, *TEXT_UPGRADES):
                if slug == layout.slug:
                    ledger.mark(f'{slug}/{key}@{name}')
            for key in layout.ledger_settings:
                ledger.mark(f'{layout.slug}@settings.{key}')
            result.created.append(layout.slug)
            continue

        # Repair (module docstring): never delete, never change a block an
        # administrator may have edited.
        if not tpl.is_system:
            tpl.is_system = True
        merged = dict(tpl.settings or {})
        for key, value in layout.settings.items():
            if key not in layout.ledger_settings:
                merged.setdefault(key, value)
                continue
            lkey = f'{layout.slug}@settings.{key}'
            if ledger.has(lkey):
                continue
            current = merged.get(key)
            if not (isinstance(current, str) and current.strip()):
                merged[key] = value
                result.settings_added.append(f'{layout.slug}@{key}')
            ledger.mark(lkey)
        if merged != (tpl.settings or {}):
            tpl.settings = merged
        if tpl.engagement_types is None and layout.engagement_types:
            tpl.engagement_types = engagement_types_for(layout, installed)
        rows = sorted(tpl.sections, key=lambda r: r.sort_order)
        titles = {sb.title.strip().lower(): sb for sb in layout.blocks if _seedable(sb)}
        for row in rows:
            if blocks.get(row.block_type or 'text') is None:
                sb = titles.get((row.title or '').strip().lower())
                if sb is not None:
                    row.block_type = sb.kind
                    row.options = dict(sb.options) or None
                    result.fixed_blocks += 1
            st = section_type_for(row.block_type or 'text')
            want = SectionType(st) if st else None
            if row.section_type != want:
                row.section_type = want
                result.fixed_blocks += 1
        changed = False
        anchor = None          # the row the previous seed block stands for
        for sb in layout.blocks:
            key = f'{layout.slug}/{sb.key}'
            match = next((r for r in rows if _matches(r, sb, library)), None)
            if ledger.has(key) or not _seedable(sb):
                anchor = match or anchor
                continue
            if match is None:
                new = ReportLayoutTemplateSection(id=str(uuid.uuid4()), template_id=tpl.id, sort_order=0,
                                                  **_row_fields(sb, library))
                at = rows.index(anchor) + 1 if anchor is not None else len(rows)
                rows.insert(at, new)
                db.add(new)
                match = new
                changed = True
                result.added_blocks.append(key)
            ledger.mark(key)
            anchor = match
        if changed:
            for i, r in enumerate(rows):
                r.sort_order = i
        for slug, key, name, old, new in OPTION_UPGRADES:
            ukey = f'{slug}/{key}@{name}'
            sb = next((b for b in layout.blocks if b.key == key), None)
            if slug != layout.slug or sb is None or ledger.has(ukey):
                continue
            match = next((r for r in rows if _matches(r, sb, library)), None)
            if match is not None and dict(match.options or {}) == old:
                match.options = dict(new)
                result.upgraded_options.append(ukey)
            ledger.mark(ukey)
        for slug, key, name, old, new in TEXT_UPGRADES:
            ukey = f'{slug}/{key}@{name}'
            sb = next((b for b in layout.blocks if b.key == key), None)
            if slug != layout.slug or sb is None or ledger.has(ukey):
                continue
            match = next((r for r in rows if _matches(r, sb, library)), None)
            if match is not None and not match.content_ref_id and (match.content or '').strip() == old.strip():
                match.content = new
                result.upgraded_texts.append(ukey)
            ledger.mark(ukey)
    await ledger.save()
    await db.flush()
    return result
