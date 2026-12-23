"""What a report says, separate from how each format lays it out.

``build_report_document`` turns the loaded rows (engagement, layout sections,
findings, test cases, cleanup items) plus the marking profile into one
``ReportDocument``. The PDF, Markdown and interactive HTML renderers in
``utils/reports/`` (``pdf/``, ``markdown_report.py``, ``html_report.py``) each keep their own layout code but take every
decision about *content* from it:

- what is in it at all: the layout's blocks decide (``utils/reports/blocks``).
  A kind of record no block needs (findings, test cases, cleanup) is left out
  entirely, so it can't reach the risk overview, the attack graph, counts,
  the banner or a test case's "discovered findings". A finding is in only if
  some finding block's filters admit it (the disclosure rule,
  ``blocks/filters.py``), and it carries only the fields and evidence some
  finding details block prints, so a format that lays findings out its own
  way (Word, Markdown, HTML, the spreadsheet) can't print
  more than the layout asks for;
- what is counted: a layout with no finding block at all (a letter, a
  brief made of text and key facts) holds no finding, but its counts
  (key facts, the risk overview's figures, ``counts.*`` variables) are of
  every finding picked for the report: ``ReportDocument.counted`` carries
  severity and status only, never a title, asset or evidence. With a
  finding block, counts follow the union of its filters as before
  (``count_only``, ``blocks/filters.py``);
- order: findings most-severe first, then by score (highest first, unscored
  last), then oldest first, then id, so a finding's F-number is the same
  every time the report is generated; test cases as a parent → child tree;
- display ids (``F01``, ``T1``) and hierarchical test-case numbers (``1.2``).
  A finding's number is its position in that order until a report holding
  it is issued, which fixes it for good (``Finding.report_number``); fixed
  numbers are kept, and findings without one get provisional numbers after
  the engagement's highest (``finding_numbers``). The listing order stays
  the severity order, so fixed numbers may read out of sequence;
- which fields a finding / test case / cleanup item shows, under which label;
- statuses (test case attack succeeded / blocked / executed / not executed,
  the client-facing finding status label and its group), score presentation, report-visible custom fields, linked assets and
  findings, included evidence;
- portion marking: each portion's effective mark (explicit → engagement
  default → ceiling clamp; evidence inherits its finding), structural-heading
  marks, and the document banner (the high-water mark of every portion).

These used to be worked out separately by each renderer, and had drifted: the
Markdown export carried no marks or banner, technical details appeared only in
the HTML report, test-case status had three states in one format and four in
another, and test-case display ids didn't match between the PDF's graph and its
test-case section.

Nothing here touches the database or storage; rows must arrive with the
relationships the report uses already loaded (see ``routers/reports.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from scoring.display import outcome_label
from scoring.registry import DEFAULT_MODEL_ID, scoring_registry
from utils.marking import MarkingEngine
from utils.timeutil import utcnow


# ── small shared helpers (also used by the renderers) ─────────────

_SEVERITY_RANK = {'CRITICAL': 5, 'HIGH': 4, 'MEDIUM': 3, 'LOW': 2, 'INFO': 1}
SEVERITY_ORDER = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']


def _v(val) -> str:
    if val is None:
        return 'N/A'
    return val.value if hasattr(val, 'value') else str(val)


def _severity_rank(severity) -> int:
    return _SEVERITY_RANK.get(_v(severity).upper(), 0)


def _title_case(val) -> str:
    return _v(val).replace('_', ' ').title() if val else ''


def _format_report_cf_value(field_type, value) -> Optional[str]:
    """Display string for a custom-field value in a report, or None if empty."""
    if value is None or value == "" or value == []:
        return None
    if field_type == "boolean":
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def _report_cf_rows(defs, custom_fields) -> list:
    """(label, display_value) pairs for report-visible custom fields that have
    a value on this record. ``defs`` is the precomputed show_in_report
    definition list; ``custom_fields`` is the record's JSON dict (may be None)."""
    cf = custom_fields or {}
    rows = []
    for d in (defs or []):
        v = _format_report_cf_value(d.field_type, cf.get(d.field_key))
        if v is not None:
            rows.append((d.label, v))
    return rows


def _score_info(finding) -> dict:
    """How a finding's rating should be presented, given the scoring model that
    produced it. Legacy findings (no ``score_model``) are CVSS 3.1.

    Returns ``label`` (model name, e.g. "USAF Risk Assessment Matrix"),
    ``numeric`` (False for categorical models, whose ``cvss_score`` is only a
    nominal sort key and must not be printed as a score), ``score``,
    ``outcome`` (categorical display label), ``vector`` and ``text`` (one-line
    display string, '' when unscored).
    """
    model_id = getattr(finding, 'score_model', None) or DEFAULT_MODEL_ID
    model = scoring_registry.get(model_id)
    label = model.label if model else 'Score'
    numeric = model is None or model.score_kind == 'numeric'
    score = float(finding.cvss_score) if numeric and finding.cvss_score is not None else None
    outcome = None if numeric else outcome_label(model_id, getattr(finding, 'score_inputs', None))
    vector = finding.cvss_vector or None
    head = f'{score:.1f}' if score is not None else (outcome or '')
    text = f'{head}  |  {vector}' if head and vector else (head or vector or '')
    return {'label': label, 'numeric': numeric, 'score': score, 'outcome': outcome,
            'vector': vector, 'text': text}


def _score_label(findings) -> str:
    """Overall label for scores across several findings: the shared model's name
    when all scored findings use one model, else a generic 'Score'."""
    labels = {_score_info(f)['label'] for f in findings}
    return labels.pop() if len(labels) == 1 else 'Score'


def finding_sort_key(f):
    """The report's finding order: most severe first, then the highest score
    (unscored last), then the oldest, then id. Every part is stored on the
    finding, so the same findings always get the same F-numbers. A
    categorical model's ``cvss_score`` is its nominal sort key, which is what
    it is for."""
    score = getattr(f, 'cvss_score', None)
    created = getattr(f, 'created_at', None)
    return (-_severity_rank(f.severity),
            score is None, -(float(score) if score is not None else 0.0),
            created is None, created.isoformat() if created is not None else '',
            str(getattr(f, 'id', '') or ''))


def finding_numbers(ordered, last_number=None) -> dict:
    """{finding id: report number} for findings already in report order.

    A finding with a permanent number (``report_number``, fixed when a
    report holding it was issued) keeps it; the rest get provisional numbers
    after the engagement's highest ever given out (``last_number``,
    ``Engagement.last_report_number``), in order. Nothing fixed yet: 1, 2,
    3 ... by position, as before numbers could be fixed."""
    fixed = [n for n in (getattr(f, 'report_number', None) for f in ordered) if n is not None]
    nxt = max([last_number or 0, *fixed])
    out = {}
    for f in ordered:
        n = getattr(f, 'report_number', None)
        if n is None:
            nxt += 1
            n = nxt
        out[f.id] = n
    return out


def ref_width(numbers) -> int:
    """Digits a report's finding numbers are padded to: enough for the
    largest, at least 2 (F01 ... F99, then F001 ...)."""
    return max(2, len(str(max(numbers, default=0))))


def finding_ref(number: int, width: int = 2) -> str:
    return f'F{number:0{width}d}'


def finding_refs(ordered, last_number=None) -> dict:
    """{finding id: "F03"} for findings already in report order."""
    nums = finding_numbers(ordered, last_number)
    width = ref_width(nums.values())
    return {fid: finding_ref(n, width) for fid, n in nums.items()}


# Template placeholder text that must not reach a client. The seeded layout
# marks its guidance "[PLACEHOLDER: ...]"; the older seed's sentences (still
# in layouts imported from it) are recognised by their wording.
_PLACEHOLDER_RE = re.compile(
    r'\\?\[\s*placeholder\b'                      # [PLACEHOLDER: ...] (the editor may escape the "[")
    r'|replace this placeholder'
    r'|list in-scope assets and any explicit exclusions'
    r'|briefly outline the testing methodology, tools,? and frameworks used'
    r'|summari[sz]e remediation priorities, recommended next steps',
    re.IGNORECASE)


def has_placeholder(text) -> bool:
    """Whether markdown still holds template placeholder text."""
    return bool(text) and bool(_PLACEHOLDER_RE.search(' '.join(str(text).split())))


# Finding status → the report's status group (open / progress / remediated /
# accepted), as configured per status (utils/status_roles).
def finding_status_group(status, statuses=None) -> str:
    from utils.status_roles import DEFAULT_FINDING_STATUSES
    return (statuses or DEFAULT_FINDING_STATUSES).report_group(status)


def finding_status_label(status, statuses=None) -> str:
    """What the client reads as a finding's status (see
    ``FindingStatuses.report_label``): "Open" while the team is still working
    on it, else the configured label."""
    from utils.status_roles import DEFAULT_FINDING_STATUSES
    return (statuses or DEFAULT_FINDING_STATUSES).report_label(status)


# Test-case status: key → display label. The stored verdict is whether the
# attack worked (is_successful), which "Pass" / "Fail" made clients read
# backwards ("Pass" in green looked like their defence passed).
TESTCASE_STATUS_LABELS = {
    'pass': 'Attack succeeded',
    'fail': 'Attack blocked',
    'exec': 'Executed · no verdict',
    'none': 'Not executed',
}


def testcase_summary_line(summary: dict) -> str:
    """'4 test cases · 3 executed · 2 attacks succeeded · 1 blocked'."""
    total, ok = summary['total'], summary['passed']
    return (f'{total} test case{"s" if total != 1 else ""} · {summary["executed"]} executed · '
            f'{ok} attack{"s" if ok != 1 else ""} succeeded · {summary["failed"]} blocked')


def testcase_status(tc) -> str:
    if getattr(tc, 'is_successful', None) is True:
        return 'pass'
    if getattr(tc, 'is_successful', None) is False:
        return 'fail'
    if getattr(tc, 'is_executed', None):
        return 'exec'
    return 'none'


# ── the document ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Mark:
    """One portion's effective classification. ``token`` is the inline mark
    ('(S//NF)', 'TLP:AMBER'), '' when marking is off or the profile is
    banner-only; ``color`` tints marks drawn on images and tables."""
    level: Optional[str] = None
    suffix: Optional[str] = None
    token: str = ''
    color: str = '#B91C1C'

    def __bool__(self) -> bool:
        return bool(self.level)

    @property
    def pair(self) -> tuple:
        return (self.level, self.suffix)


NO_MARK = Mark()


@dataclass(frozen=True)
class Banner:
    level: str
    text: str
    bg: str
    fg: str


@dataclass
class Field:
    """A markdown body field (description, impact, ...)."""
    key: str
    label: str
    markdown: str


@dataclass
class EvidenceItem:
    src: Any
    id: str
    storage_key: Optional[str]
    mime: str
    description: str
    filename: str
    mark: Mark

    @property
    def is_image(self) -> bool:
        return self.mime.startswith('image/')


@dataclass
class AssetRef:
    name: str
    asset_type: str


@dataclass
class FindingItem:
    src: Any
    id: str
    ref: str                  # F01
    title: str
    severity: str             # CRITICAL ... INFO
    status: str               # raw status value (the status key)
    status_group: str         # open | progress | remediated | accepted
    status_label: str         # what the client reads: "Open" while in work, else the configured label
    score: dict               # _score_info()
    category: str
    assets: list[AssetRef]
    fields: list[Field]
    custom_fields: list[tuple[str, str]]
    evidence: list[EvidenceItem]
    mark: Mark
    # Field keys of custom_fields, in the same order (finding blocks name
    # custom fields as cf:<key>).
    custom_field_keys: list[str] = field(default_factory=list)


# Blocks that print counts of the findings (in a count-only layout, of
# ``ReportDocument.counted``).
COUNT_BLOCKS = ('key_facts', 'risk_overview')


@dataclass(frozen=True)
class CountedFinding:
    """What a count knows of a finding: its severity and status, nothing
    that names or describes it. ``level`` is its effective classification
    (the banner covers what was counted)."""
    severity: str             # CRITICAL ... INFO
    status: str               # the status key
    status_group: str         # open | progress | remediated | accepted
    status_label: str         # what the client reads
    level: Optional[str] = None
    # Which finding it is, never printed: the retest comparison counts the
    # findings new since its baseline (blocks/retest_results.py).
    id: Optional[str] = None


@dataclass
class LinkedFinding:
    ref: Optional[str]        # always set: only findings in this report are linked
    title: str
    severity: str


@dataclass
class TestcaseItem:
    src: Any
    id: str
    ref: str                  # T1 (tree order)
    number: str               # 1.2 (position in the tree)
    depth: int
    parent_ref: Optional[str]
    title: str
    category: str
    status: str               # pass | fail | exec | none
    fields: list[Field]
    assets: list[str]
    findings: list[LinkedFinding]
    mark: Mark
    # Whether the blue team caught it: the configured result's label and its
    # outcome (detected | partial | missed | not_assessed).
    detection: str = ''
    detection_outcome: str = 'not_assessed'
    # The configured result's key, and when a result was first recorded
    # (``TestCase.executed_at``, naive UTC; None: no result, or recorded
    # before the time was kept).
    detection_key: str = ''
    executed_at: Any = None
    # Evidence attached to the test case that the report prints (included in
    # reports, and a test cases block prints evidence). Its mark is its own,
    # else the test case's.
    evidence: list = field(default_factory=list)

    @property
    def status_label(self) -> str:
        return TESTCASE_STATUS_LABELS[self.status]


@dataclass
class CleanupItem:
    src: Any
    id: str
    title: str
    artifact_type: str
    status: str
    location: str
    fields: list[Field]
    assets: list[str]
    finding_refs: list[str]
    mark: Mark


@dataclass
class SectionBlock:
    """A section as the formats built before blocks see it: one of the four
    old kinds, derived from the layout's blocks (a findings summary and
    finding details make one FINDINGS section, at the first of them). Blocks
    of other kinds are not here; those formats print the old fixed parts
    (cover, contents, overview, graph) where they always did, when the
    layout has the block (``ReportDocument.shows``)."""
    src: Any
    kind: str                 # TEXT | FINDINGS | TESTCASES | CLEANUP_ARTIFACTS
    title: str
    content: str              # markdown (TEXT sections)
    heading_mark: Mark        # explicit section mark, else the structural mark
    mark: Mark                # the section content's effective mark
    page_break_before: bool


@dataclass
class BlockItem:
    """One block of the layout, in order (the paged engine prints these)."""
    spec: Any                 # blocks.BlockSpec
    kind: str                 # registry kind (text, finding_details, ...)
    title: str
    content: str              # markdown: the block's own, or its library item's (variables filled in)
    options: dict             # resolved (defaults filled in)
    heading_mark: Mark
    mark: Mark
    page_break_before: bool
    # The text as typed (mentions already current), before variables.
    raw: str = ''
    section: Any = None       # the SectionBlock the old formats print it as

    @property
    def section_id(self):
        return self.spec.section_id


@dataclass
class ReportDocument:
    engagement: Any
    title: str
    client: str
    engagement_name: str
    generated_on: date
    marking: Optional[MarkingEngine]
    sections: list[SectionBlock]
    findings: list[FindingItem]
    testcases: list[TestcaseItem]
    cleanup: list[CleanupItem]
    banner: Optional[Banner]
    structural_mark: Mark     # unmarked structural headings
    default_mark: Mark        # aggregates (severity chart) carry the engagement default
    severity_counts: dict[str, int] = field(default_factory=dict)
    # The report's reference ("RT-2026-014") and version ("1.0"): set per
    # report (the generate request), else the theme's deprecated
    # report_reference / report_version. '' when neither has one.
    reference: str = ''
    version: str = ''
    # DRAFT or FINAL: what this document is. The generate request's draft
    # option sets it (formats that print the draft watermark); a document
    # built otherwise is FINAL.
    status: str = 'FINAL'
    # The layout's blocks in order, the structural parts it has, layout-wide
    # settings, and records some blocks need beyond findings / test cases /
    # cleanup (assets, team, issued reports), loaded by the route.
    blocks: list = field(default_factory=list)
    parts: set = field(default_factory=set)
    layout_settings: dict = field(default_factory=dict)
    extras: dict = field(default_factory=dict)
    # Variables (utils/reports/variables.py): the theme and the linked client
    # row their values come from, the title as typed, the values in use, and
    # what could not be filled in ({where, section_id, unknown, unavailable}).
    theme: Any = None
    client_row: Any = None
    raw_title: str = ''
    subtitle: str = ''
    variable_values: dict = field(default_factory=dict)
    variable_issues: list = field(default_factory=list)
    # What mentions can point at (utils/reports/xrefs.Targets).
    targets: Any = None
    # The block preview: the record kinds (FINDINGS, TESTCASES…) the whole
    # layout has, for counts; None: those of ``sections``.
    record_kinds: Any = None
    # What counts count (key facts, the risk overview, counts.* variables):
    # the findings in the document, or, in a layout with no finding block
    # (``count_only``), every finding picked for the report, as severity and
    # status only (blocks/filters.py). None: derived from ``findings``.
    counted: Optional[list] = None
    count_only: bool = False
    # The configured finding statuses and detection results the document
    # was built with (blocks that group or compare by them).
    finding_statuses: Any = None
    detection_results: Any = None
    # The block preview (only the author sees it): an unknown or empty
    # variable stays as typed so it can be spotted. Off for a generated
    # document, where it prints as nothing (utils/reports/variables.py).
    show_unresolved: bool = False

    def shows(self, part: str) -> bool:
        """Whether the layout has a block of this structural kind (cover,
        contents, risk_overview, attack_narrative). The formats built before
        blocks print those parts in their fixed place only when it does."""
        return part in self.parts

    @property
    def finding_attack_path(self) -> bool:
        """Whether a finding details block asks for each finding's attack
        path (the old formats have one details layout; any block asking is
        enough)."""
        return any(b.kind == 'finding_details' and b.options.get('attack_path') for b in self.blocks)

    def use_report_identity(self, reference=None, version=None, draft=None) -> None:
        """Apply the report's own reference / version (the generate
        request's). A value left blank keeps the theme's. ``draft`` (not
        None) sets the status: DRAFT or FINAL."""
        reference = ' '.join(str(reference or '').split())
        version = ' '.join(str(version or '').split())
        changed = bool(reference or version)
        if reference:
            self.reference = reference
        if version:
            self.version = version
        if draft is not None:
            status = 'DRAFT' if draft else 'FINAL'
            changed = changed or status != self.status
            self.status = status
        if changed:
            self.resolve_variables()

    @property
    def is_draft(self) -> bool:
        return self.status == 'DRAFT'

    # ── variables in text (docs/report-engine-weasyprint.md 9.4) ──────────

    def resolve_variables(self) -> None:
        """Fill the report variables into the title, the cover subtitle and
        every text block, from what the document holds now. Called when the
        document is built and again when the report's reference / version
        are set. A token with no value, or an unknown one, prints as nothing
        (as typed with ``show_unresolved``, the preview) and is recorded in
        ``variable_issues``."""
        from utils.reports import variables as _vars
        from utils.reports.word.context import serialize_report
        self.title = self.raw_title
        self.subtitle = ''
        ctx = serialize_report(self, theme=self.theme, client=self.client_row)
        values = _vars.values_from_context(ctx)
        issues: list = []

        def note(where, section_id, r):
            if r.unknown or r.unavailable:
                issues.append({'where': where, 'section_id': section_id,
                               'unknown': list(r.unknown), 'unavailable': list(r.unavailable)})

        blank = not self.show_unresolved
        r = _vars.resolve(self.raw_title, values, rich=False, blank=blank)
        note('the cover title', None, r)
        if blank:
            from utils.reports.common import _DEFAULTS
            self.title = (r.text or '').strip() or _DEFAULTS['cover_title']
        else:
            self.title = r.text or self.raw_title
        values['report.title'] = self.title or None
        raw_sub = (layout_cover_text(self.layout_settings, 'cover_subtitle')
                   or (str(getattr(self.theme, 'cover_subtitle', None) or '') if self.theme is not None else ''))
        r = _vars.resolve(raw_sub, values, rich=False, blank=blank)
        note('the cover subtitle', None, r)
        self.subtitle = r.text or ''
        values['report.subtitle'] = self.subtitle or None
        for b in self.blocks:
            if b.kind != 'text':
                continue
            r = _vars.resolve(b.raw, values, rich=True, blank=blank)
            note(f'“{b.title or "Text"}”', b.section_id, r)
            b.content = r.text or ''
            if b.section is not None:
                b.section.content = b.content
        self.variable_values = values
        self.variable_issues = issues

    def resolve_plain(self, text) -> str:
        """Plain text from the theme (a header / footer zone) with the
        report variables filled in; what could not be prints as nothing (as
        typed in the preview)."""
        if not text:
            return text or ''
        from utils.reports import variables as _vars
        return _vars.resolve(str(text), self.variable_values or {}, rich=False,
                             blank=not self.show_unresolved).text or ''

    @property
    def banner_level(self) -> Optional[str]:
        return self.banner.level if self.banner else None

    @property
    def testcase_summary(self) -> dict:
        st = [t.status for t in self.testcases]
        out = [t.detection_outcome for t in self.testcases]
        return {'total': len(st), 'executed': sum(1 for t in self.testcases if getattr(t.src, 'is_executed', None)),
                'passed': st.count('pass'), 'failed': st.count('fail'),
                'detected': out.count('detected'), 'partial': out.count('partial'), 'missed': out.count('missed')}

    @property
    def shows_detection(self) -> bool:
        """Detection appears in a report only once some test case has a verdict."""
        return any(t.detection_outcome != 'not_assessed' for t in self.testcases)

    @property
    def detection_summary(self) -> str:
        s = self.testcase_summary
        return f'{s["detected"]} detected · {s["partial"]} partially detected · {s["missed"]} not detected'

    def table_mark(self, marks) -> Mark:
        """The mark for a table or aggregate of portions: the highest-ranked
        one, carrying its suffix."""
        best, best_rank = NO_MARK, -1
        for m in marks:
            if not m or not self.marking:
                continue
            r = self.marking._rank(m.level)
            if r > best_rank:
                best, best_rank = m, r
        return best

    def layout_entries(self) -> list[tuple]:
        """The layout in order as the HTML and Word reports walk it:
        ``('section', SectionBlock)`` for the four old kinds (a findings
        summary and finding details make one FINDINGS section, at the first
        of them) and ``('block', index, BlockItem)`` for every other block
        (``index`` into ``blocks``). A document built without blocks gives
        its sections only."""
        if not self.blocks:
            return [('section', s) for s in self.sections]
        sections = iter(self.sections)
        out: list = []
        findings_seen = False
        for i, b in enumerate(self.blocks):
            legacy_kind = _LEGACY_KIND.get(b.kind)
            if legacy_kind is None:
                out.append(('block', i, b))
                continue
            if legacy_kind == 'FINDINGS':
                if findings_seen:
                    continue
                findings_seen = True
            s = next(sections, None)
            if s is not None:
                out.append(('section', s))
        out.extend(('section', s) for s in sections)
        return out

    def includes(self, kind: str) -> bool:
        """Whether the layout has a section of this kind (TEXT, FINDINGS,
        TESTCASES, CLEANUP_ARTIFACTS)."""
        return any(s.kind == kind for s in self.sections)

    def finding(self, finding_id) -> Optional[FindingItem]:
        return self._findings_by_id.get(finding_id)

    def testcase(self, tc_id) -> Optional[TestcaseItem]:
        return self._testcases_by_id.get(tc_id)

    @property
    def tally(self) -> list:
        """The findings counts are of (``CountedFinding``): ``counted``
        when set, else the findings the document holds."""
        if self.counted is not None:
            return self.counted
        return [counted_of(f) for f in self.findings]

    def __post_init__(self):
        self._findings_by_id = {f.id: f for f in self.findings}
        self._testcases_by_id = {t.id: t for t in self.testcases}


# Longest cover title / subtitle a layout may set (schemas/report_layout.py,
# as the theme's).
COVER_TEXT_MAX = 500


def layout_cover_text(settings, key: str) -> str:
    """A layout's ``cover_title`` / ``cover_subtitle`` setting, one line,
    '' when unset (the theme's then applies)."""
    value = (settings or {}).get(key) if isinstance(settings, dict) else None
    return ' '.join(str(value).split())[:COVER_TEXT_MAX] if isinstance(value, str) else ''


def counted_of(f: 'FindingItem') -> CountedFinding:
    return CountedFinding(f.severity, f.status, f.status_group, f.status_label, f.mark.level, id=f.id)


_FINDING_FIELDS = [
    ('description', 'Description'),
    ('impact', 'Impact'),
    ('steps_to_reproduce', 'Steps to Reproduce'),
    ('technical_details', 'Technical Details'),
    ('mitigations', 'Recommendations'),
    ('fix_verification', 'How to confirm the fix'),
    ('references', 'References'),
]
_TESTCASE_FIELDS = [
    ('description', 'Description'),
    ('steps', 'Steps'),
    ('expected_result', 'Expected Result'),
    ('actual_result', 'Actual Result'),
    ('notes', 'Notes'),
]
_CLEANUP_FIELDS = [
    ('description', 'Description'),
    ('cleanup_notes', 'Cleanup Notes'),
]


def _fields(obj, spec) -> list[Field]:
    out = []
    for key, label in spec:
        val = getattr(obj, key, None)
        if val:
            out.append(Field(key, label, str(val)))
    return out


class _Marker:
    """Effective marks under one profile (or none)."""

    def __init__(self, engine: Optional[MarkingEngine]):
        self.engine = engine

    def mark(self, level, suffix) -> Mark:
        e = self.engine
        if not e:
            return NO_MARK
        lvl, suf = e.resolve(level, suffix)
        if not lvl:
            return NO_MARK
        b = e.banner(lvl)
        return Mark(lvl, suf, e.portion_mark(lvl, suf), b[1] if b else '#B91C1C')

    def of(self, entity) -> Mark:
        return self.mark(getattr(entity, 'classification_level', None),
                         getattr(entity, 'classification_suffix', None))

    def structural(self) -> Mark:
        """Unmarked structural headings: the profile's lowest level, or the
        engagement default when static_heading_marks is INHERIT."""
        e = self.engine
        if not e:
            return NO_MARK
        if e.static_heading_mode == 'INHERIT':
            return self.mark(None, None)
        lvl = e.lowest_level()
        if not lvl:
            return NO_MARK
        b = e.banner(lvl)
        return Mark(lvl, None, e.portion_mark(lvl, None), b[1] if b else '#B91C1C')


_LEGACY_KIND = {'text': 'TEXT', 'findings_summary': 'FINDINGS', 'finding_details': 'FINDINGS',
                'test_cases': 'TESTCASES', 'cleanup': 'CLEANUP_ARTIFACTS'}


def finding_content_plan(block_specs) -> dict:
    """What the layout's finding blocks print, as one plan for the content
    model: which standard fields (and their labels), which custom fields
    (``None`` = every report-visible one) and whether evidence. The union
    over the finding details blocks; with no details block, nothing beyond
    the summary's columns."""
    details = [sp.options for sp in block_specs if sp.kind == 'finding_details']
    if not details:
        return {'fields': set(), 'labels': {}, 'custom': set(), 'evidence': False}
    fields: set = set()
    labels: dict = {}
    custom: Optional[set] = set()
    for o in details:
        keys = list(o.get('fields') or [])
        fields.update(k for k in keys if not k.startswith('cf:'))
        named = {k[3:] for k in keys if k.startswith('cf:')}
        if not named:
            custom = None
        elif custom is not None:
            custom |= named
        for k, lbl in (o.get('field_labels') or {}).items():
            if lbl and k not in labels:
                labels[k] = lbl
    return {'fields': fields, 'labels': labels, 'custom': custom,
            'evidence': any((o.get('evidence') or 'inline') != 'none' for o in details)}


def testcase_evidence_wanted(block_specs) -> bool:
    """Whether some test cases block prints evidence (its ``evidence``
    option is not ``none``). Without one, a test case carries no evidence
    in any format."""
    return any((sp.options.get('evidence') or 'inline') != 'none'
               for sp in block_specs if sp.kind == 'test_cases')


def _evidence_rows(owner, loaded: Optional[dict]):
    """An owner's evidence rows: from ``loaded`` (owner id → rows, loaded
    for the report by ``block_inputs``) when given, else the owner's own
    ``evidence`` when it was loaded with it (a relationship left unloaded
    raises on access: no evidence)."""
    if loaded is not None:
        return list(loaded.get(getattr(owner, 'id', None)) or [])
    try:
        return list(getattr(owner, 'evidence', None) or [])
    except Exception:  # silent: an unloaded async relationship raises on access (MissingGreenlet etc.): no evidence
        return []


def _evidence_items(rows, mk, owner_mark) -> list:
    """The rows included in reports, as ``EvidenceItem``: each with its own
    mark, else its owner's."""
    out = []
    for e in rows:
        if not getattr(e, 'include_in_report', False):
            continue
        out.append(EvidenceItem(
            src=e, id=e.id, storage_key=getattr(e, 'filename', None),
            mime=(getattr(e, 'mime_type', None) or '').lower(),
            description=getattr(e, 'description', None) or '',
            filename=getattr(e, 'original_filename', None) or '',
            mark=mk.of(e) if getattr(e, 'classification_level', None) else owner_mark))
    return out


def build_report_document(engagement, sections, findings, testcases, cleanup_artifacts=None,
                          theme=None, marking_profile=None, finding_custom_fields=None,
                          default_title='Red Team Assessment Report',
                          finding_statuses=None, detection_results=None, content_items=None,
                          extras=None, layout_settings=None, client=None,
                          context_sections=None) -> ReportDocument:
    """``sections``: the layout's section rows (blocks), or an old in-memory
    section list without block types (expanded as the migration expands
    stored layouts). ``content_items``: library item id → markdown, for text
    blocks that link one. ``extras``: records blocks need beyond the three
    lists (``assets``, ``team``, ``reports``). ``client``: the engagement's
    linked client row (``client.*`` variables). ``context_sections`` (the
    block preview): the whole layout, which decides what the report holds
    (findings, their numbers, counts, mention targets) while ``sections``
    are the blocks printed.

    Text the report prints is made current here: finding and figure
    mentions get their labels in this report (``xrefs.py``) in text blocks
    and in finding / test case / cleanup fields, and the report variables
    are filled into text blocks, the title and the subtitle
    (``ReportDocument.resolve_variables``)."""
    from utils.reports import xrefs as _xrefs
    from utils.reports import blocks as _blocks
    from utils.reports.blocks import filters as _filters
    from utils.reports.blocks.filters import admits_any

    engine = MarkingEngine(marking_profile, engagement) if marking_profile else None
    mk = _Marker(engine)
    structural = mk.structural()

    # The layout decides what the client receives: a kind of record no block
    # needs contributes nothing (not to the overview, the attack graph,
    # counts, the banner, or a test case's linked findings), and a finding is
    # in only if some finding block's filters admit it (the disclosure rule).
    block_specs = _blocks.specs(sections)
    ctx_specs = block_specs if context_sections is None else _blocks.specs(context_sections)
    need = _blocks.needs(ctx_specs)
    finding_filters = _blocks.finding_block_options(ctx_specs)
    count_only = _filters.count_only(finding_filters)
    counted = None
    if count_only:
        # No finding block: nothing about a finding is printed, but counts
        # are of every finding picked for the report (the route's
        # selection: excluded statuses already gone). Severity and status
        # only; the finding rows go no further than this.
        counted = [CountedFinding(
            severity=_v(f.severity).upper(), status=_v(getattr(f, 'status', None)),
            status_group=finding_status_group(getattr(f, 'status', None), finding_statuses),
            status_label=finding_status_label(getattr(f, 'status', None), finding_statuses),
            level=mk.of(f).level, id=getattr(f, 'id', None)) for f in (findings or [])]
        findings = []
    else:
        findings = [f for f in (findings or [])
                    if admits_any(finding_filters, _v(f.severity).upper(),
                                  finding_status_group(getattr(f, 'status', None), finding_statuses))]
    if 'testcases' not in need:
        testcases = []
    if 'cleanup' not in need:
        cleanup_artifacts = []
    plan = finding_content_plan(ctx_specs)
    finding_fields = [(k, plan['labels'].get(k, lbl)) for k, lbl in _FINDING_FIELDS if k in plan['fields']]

    # Findings in a stable order (finding_sort_key), so F-numbers don't move
    # between two generations of the same report.
    ordered = sorted(findings or [], key=finding_sort_key)
    # Numbers: permanent ones kept, the rest provisional after the highest.
    refs = finding_refs(ordered, getattr(engagement, 'last_report_number', None))
    f_items: list[FindingItem] = []
    cf_defs = [d for d in (finding_custom_fields or [])
               if plan['custom'] is None or d.field_key in plan['custom']]
    for f in ordered:
        fmark = mk.of(f)
        cf = getattr(f, 'custom_fields', None) or {}
        cf_rows = [(lbl, val, d.field_key) for d, (lbl, val) in
                   ((d, (d.label, _format_report_cf_value(d.field_type, cf.get(d.field_key)))) for d in cf_defs)
                   if val is not None]
        evidence = _evidence_items(getattr(f, 'evidence', None) or [], mk, fmark) if plan['evidence'] else []
        f_items.append(FindingItem(
            src=f, id=f.id, ref=refs[f.id], title=f.title or 'Untitled',
            severity=_v(f.severity).upper(), status=_v(getattr(f, 'status', None)),
            status_group=finding_status_group(getattr(f, 'status', None), finding_statuses),
            status_label=finding_status_label(getattr(f, 'status', None), finding_statuses),
            score=_score_info(f), category=_v(getattr(f, 'category', None)) if getattr(f, 'category', None) else '',
            assets=[AssetRef(a.name, _title_case(getattr(a, 'asset_type', None)) or 'Asset')
                    for a in (getattr(f, 'assets', None) or [])],
            fields=_fields(f, finding_fields),
            custom_fields=[(lbl, val) for lbl, val, _k in cf_rows],
            custom_field_keys=[k for _l, _v2, k in cf_rows],
            evidence=evidence, mark=fmark))
    f_ref = {f.id: f.ref for f in f_items}

    # Test cases as a tree: siblings by (category, title), depth-first.
    testcases = list(testcases or [])
    id_set = {t.id for t in testcases}
    kids: dict = {}
    for t in testcases:
        parent = getattr(t, 'parent_id', None)
        kids.setdefault(parent if parent in id_set else None, []).append(t)
    for lst in kids.values():
        lst.sort(key=lambda t: (_v(t.category), (t.title or '')))
    walk: list = []

    def _walk(parent, prefix, depth):
        for i, t in enumerate(kids.get(parent, []), 1):
            num = f'{prefix}{i}'
            walk.append((t, num, depth))
            _walk(t.id, num + '.', depth + 1)
    _walk(None, '', 0)
    t_ref = {t.id: f'T{i}' for i, (t, _n, _d) in enumerate(walk, 1)}

    # Test case evidence (a test cases block prints it): loaded for the
    # report by block_inputs (``extras['testcase_evidence']``), else the
    # rows' own relationship when it came loaded.
    t_marks = {t.id: mk.of(t) for t, _n, _d in walk}
    t_evidence: dict = {}
    if testcase_evidence_wanted(ctx_specs):
        loaded = (extras or {}).get('testcase_evidence')
        for t, _n, _d in walk:
            t_evidence[t.id] = _evidence_items(_evidence_rows(t, loaded), mk, t_marks[t.id])

    # What mentions can point at: the findings, and the evidence the report
    # prints as images (findings' and test cases').
    targets = _xrefs.Targets.of(f_items, [(t_ref[tid], ev) for tid, ev in t_evidence.items()])

    def _current(fields):
        for fld in fields:
            fld.markdown = _xrefs.normalise(fld.markdown, targets)
        return fields
    for f in f_items:
        _current(f.fields)

    from utils.status_roles import DEFAULT_DETECTION_RESULTS, DETECTION_DEFAULT_KEY
    dr = detection_results or DEFAULT_DETECTION_RESULTS
    t_items = []
    for t, num, depth in walk:
        parent = getattr(t, 'parent_id', None)
        t_items.append(TestcaseItem(
            src=t, id=t.id, ref=t_ref[t.id], number=num, depth=depth,
            parent_ref=t_ref.get(parent), title=t.title or 'Untitled',
            category=_v(t.category) if t.category else '', status=testcase_status(t),
            fields=_current(_fields(t, _TESTCASE_FIELDS)),
            assets=[a.name for a in (getattr(t, 'assets', None) or [])],
            # Only findings this report includes: a test case must not carry
            # the title of a finding the layout or the selection left out.
            findings=[LinkedFinding(f_ref[x.id], x.title or 'Untitled', _v(x.severity).upper())
                      for x in (getattr(t, 'findings', None) or []) if x.id in f_ref],
            mark=t_marks[t.id], evidence=t_evidence.get(t.id, []),
            detection=dr.label(getattr(t, 'detection_result', None) or DETECTION_DEFAULT_KEY),
            detection_outcome=dr.outcome(getattr(t, 'detection_result', None) or DETECTION_DEFAULT_KEY),
            detection_key=str(getattr(t, 'detection_result', None) or DETECTION_DEFAULT_KEY),
            executed_at=getattr(t, 'executed_at', None)))

    c_items = []
    for ca in (cleanup_artifacts or []):
        c_items.append(CleanupItem(
            src=ca, id=getattr(ca, 'id', None), title=ca.title or 'Artifact',
            artifact_type=_title_case(ca.artifact_type), status=_title_case(ca.status) or 'Pending',
            location=ca.location or '', fields=_current(_fields(ca, _CLEANUP_FIELDS)),
            assets=[a.name for a in (getattr(ca, 'assets', None) or [])],
            finding_refs=[f_ref[x.id] for x in (getattr(ca, 'findings', None) or []) if x.id in f_ref],
            mark=mk.of(ca)))

    b_items: list[BlockItem] = []
    s_items: list[SectionBlock] = []
    for sp in block_specs:
        smark = mk.of(sp)
        explicit = bool(sp.classification_level)
        content = sp.content or ''
        if sp.kind == 'text' and sp.content_ref_id and content_items and sp.content_ref_id in content_items:
            content = content_items[sp.content_ref_id] or ''
        if sp.kind == 'text':
            content = _xrefs.normalise(content, targets) or ''
        item = BlockItem(spec=sp, kind=sp.kind, title=sp.title or '', content=content, options=sp.options,
                         heading_mark=smark if explicit else structural, mark=smark,
                         page_break_before=bool(sp.page_break_before), raw=content)
        b_items.append(item)
        legacy_kind = _LEGACY_KIND.get(sp.kind)
        if legacy_kind is None or (legacy_kind == 'FINDINGS' and any(x.kind == 'FINDINGS' for x in s_items)):
            continue
        s_items.append(SectionBlock(
            src=sp.src, kind=legacy_kind, title=item.title, content=content if legacy_kind == 'TEXT' else '',
            heading_mark=item.heading_mark, mark=smark, page_break_before=item.page_break_before))
        if legacy_kind == 'TEXT':
            item.section = s_items[-1]

    # Banner: the high-water mark of every portion in the document.
    banner = None
    if engine:
        levels = [getattr(engagement, 'default_classification_level', None)]
        levels += [b.mark.level for b in b_items]
        for f in f_items:
            levels.append(f.mark.level)
            levels += [e.mark.level for e in f.evidence]
        levels += [t.mark.level for t in t_items]
        levels += [e.mark.level for t in t_items for e in t.evidence]
        levels += [c.mark.level for c in c_items]
        # What a count-only layout prints counts of: a figure about a
        # finding is marked no lower than the finding (the safe side). Only
        # when the layout prints a count (key facts, the risk overview, a
        # ``counts.`` variable in a block): a text-only layout's banner
        # stays the engagement default (marking gate R7).
        if counted and any(b.kind in COUNT_BLOCKS or 'counts.' in (b.content or '') for b in b_items):
            levels += [c.level for c in counted]
        # A retest comparison prints a line (number and status, never a
        # title) for every finding of its baseline, in the document or not:
        # those findings' marks count too (blocks/retest_results.py).
        if any(b.kind == 'retest_results' for b in b_items):
            levels += [mk.mark(r.get('classification_level'), r.get('classification_suffix')).level
                       for r in ((extras or {}).get('retest') or {}).get('findings', {}).values()]
        # Earlier findings the previous findings block lists or counts, and
        # those the repeat findings figure counts (their snapshot marks).
        hist = (extras or {}).get('history') or {}
        if hist:
            picked = ({c.id for c in counted or [] if c.id} if count_only else {f.id for f in f_items})
            prev_block = any(b.kind == 'previous_findings' for b in b_items)
            repeat = any((b.kind == 'risk_overview' and b.options.get('show_repeat'))
                         or (b.kind == 'key_facts' and any((x or {}).get('figure') == 'repeat'
                                                           for x in b.options.get('facts') or []))
                         or 'history.' in (b.content or '') for b in b_items)
            if prev_block or repeat:
                levels += [mk.mark(r.get('classification_level'), r.get('classification_suffix')).level
                           for fid, rows in (hist.get('links') or {}).items() if fid in picked for r in rows
                           if r.get('relation') != 'RELATED']
            if prev_block:
                levels += [mk.mark(r.get('classification_level'), r.get('classification_suffix')).level
                           for r in hist.get('verifications') or []]
        top = engine.highest(levels)
        b = engine.banner(top) if top else None
        if b:
            banner = Banner(top, *b)

    counts = {s: 0 for s in SEVERITY_ORDER}
    for c in (counted if count_only else [counted_of(f) for f in f_items]):
        counts[c.severity] = counts.get(c.severity, 0) + 1

    # The layout's own cover title (settings.cover_title) wins over the
    # theme's, so an executive brief reads "Executive brief" whatever theme
    # prints it; variables are filled in either way (resolve_variables).
    title = (layout_cover_text(layout_settings, 'cover_title')
             or (getattr(theme, 'cover_title', None) if theme else None) or default_title)
    doc = ReportDocument(
        engagement=engagement, title=title, client=getattr(engagement, 'client_name', None) or '',
        engagement_name=getattr(engagement, 'name', None) or '', generated_on=utcnow().date(),
        marking=engine, sections=s_items, findings=f_items, testcases=t_items, cleanup=c_items,
        banner=banner, structural_mark=structural, default_mark=mk.mark(None, None),
        severity_counts=counts, blocks=b_items,
        parts={sp.kind for sp in block_specs if sp.kind in _blocks.STRUCTURAL},
        layout_settings=dict(layout_settings or {}), extras=dict(extras or {}),
        # Deprecated on the theme (set per report now): the fallback.
        reference=' '.join(str(getattr(theme, 'report_reference', None) or '').split()) if theme else '',
        version=' '.join(str(getattr(theme, 'report_version', None) or '').split()) if theme else '',
        theme=theme, client_row=client, raw_title=title, targets=targets,
        # The record kinds the document holds, for the serialised context:
        # those of the layout's old-kind blocks, and test cases whenever a
        # block brings them in (detection results, ATT&CK coverage, the
        # narrative's timeline), so counts.testcases.* agree with them.
        record_kinds=({_LEGACY_KIND[sp.kind] for sp in ctx_specs if sp.kind in _LEGACY_KIND}
                      | ({'TESTCASES'} if 'testcases' in need else set())),
        counted=counted, count_only=count_only,
        finding_statuses=finding_statuses, detection_results=dr)
    doc.resolve_variables()
    return doc
