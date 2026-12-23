"""``ReportDocument`` → the plain context a Word template renders from.

The output is only str / int / float / bool / None, dicts and lists, plus
two marker dicts (``variables.rich`` for markdown fields and
``variables.image_ref`` for evidence images) that the sandboxed render step
turns into Word content. No ORM row, dataclass or callable gets through:
every value is picked field by field here, and the whole structure is pickled
into the render process, so anything else would fail loudly.

The shape is documented, path by path, in ``variables.VARIABLES``;
``tests/test_docx_templates.py`` checks the two agree.
"""

from __future__ import annotations

import re
from typing import Optional

from utils.reports.common import _SEV_COLORS, _SEV_THEME_KEY, _t
from utils.reports.content import SEVERITY_ORDER, ReportDocument
from utils.reports.word.variables import block_body, image_ref, rich

# Characters XML 1.0 can't carry; a stray one in a finding would make the
# whole document unreadable to Word.
_XML_ILLEGAL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]')

_STATUS_GROUPS = ('open', 'progress', 'remediated', 'accepted')


def clean(value) -> str:
    if value is None:
        return ''
    return _XML_ILLEGAL.sub('', value if isinstance(value, str) else str(value))


def _hex(color: Optional[str], fallback: str) -> str:
    c = (color or fallback or '').lstrip('#')
    return c.upper() if re.fullmatch(r'[0-9A-Fa-f]{6}', c) else fallback.lstrip('#').upper()


def _mark_color(mark) -> str:
    """A mark's level colour (``Mark.color``), hex without '#', beside each
    ``mark``; '' when the portion is unmarked."""
    return _hex(mark.color, '#B91C1C') if mark.token else ''


def _long_date(d) -> str:
    if not d:
        return ''
    return f'{d.day} {d.strftime("%B %Y")}'


def _title(val) -> str:
    v = getattr(val, 'value', val)
    return clean(v).replace('_', ' ').title() if v else ''


def _fields(item, spec: list[tuple[str, str]]) -> tuple[dict, list]:
    """Every documented rich field (empty ones too, so the keys are stable)
    plus the non-empty ones in order, as ``fields``."""
    present = {f.key: f for f in item.fields}
    by_key = {}
    ordered = []
    for key, label in spec:
        f = present.get(key)
        r = rich(key, f.label if f else label, clean(f.markdown) if f else '')
        by_key[key] = r
        if f:
            ordered.append(r)
    return by_key, ordered


def _evidence(e, images: dict) -> dict:
    """One evidence item (a finding's or a test case's)."""
    return {
        'caption': clean(e.description or e.filename), 'description': clean(e.description),
        'filename': clean(e.filename), 'mark': clean(e.mark.token),
        'mark_color': _mark_color(e.mark), 'is_image': e.is_image,
        'image': image_ref(images.get(e.id)) if e.is_image else None,
    }


def serialize_report(doc: ReportDocument, *, theme=None, layout_name: str = '', client=None,
                     finding_statuses=None, evidence_image_keys: Optional[dict] = None) -> dict:
    """The plain template context for ``doc``.

    ``client`` is the linked client row (only ``name`` / ``contact_name``
    are read). ``evidence_image_keys`` maps an evidence id to the key of its
    fetched image in the images map; evidence without one gets ``image: None``.
    """
    from utils.reports.content import _FINDING_FIELDS, _TESTCASE_FIELDS, _CLEANUP_FIELDS
    from utils.status_roles import DEFAULT_FINDING_STATUSES

    statuses = finding_statuses or DEFAULT_FINDING_STATUSES
    images = evidence_image_keys or {}
    eng = doc.engagement

    def sev_color(sev: str) -> str:
        key = _SEV_THEME_KEY.get(sev)
        return _hex(_t(theme, key) if key else None, _SEV_COLORS.get(sev, '#64748B'))

    # The layout decides what the client receives, as in the HTML report:
    # a kind the layout doesn't list contributes nothing, not even counts.
    kinds = getattr(doc, 'record_kinds', None) or {s.kind for s in doc.sections}
    f_items = doc.findings if 'FINDINGS' in kinds else []
    t_items = doc.testcases if 'TESTCASES' in kinds else []
    c_items = doc.cleanup if 'CLEANUP_ARTIFACTS' in kinds else []

    # Finding history: one line per earlier finding a finding is linked to,
    # from the link's snapshot (utils/finding_history.report_line). It
    # prints under the finding, with the finding's own mark.
    from utils.finding_history import report_line
    history = (getattr(doc, 'extras', None) or {}).get('history') or {}
    hist_links = history.get('links') or {}
    if not any(b.kind == 'finding_details' and (b.options or {}).get('show_history', True)
               for b in getattr(doc, 'blocks', None) or []):
        hist_links = {}

    findings = []
    for f in f_items:
        by_key, ordered = _fields(f, _FINDING_FIELDS)
        score = f.score or {}
        findings.append({
            'ref': f.ref, 'title': clean(f.title), 'severity': f.severity,
            'severity_label': f.severity.title(), 'severity_color': sev_color(f.severity),
            # status_label is what the client reads ("Open" while in work,
            # never the internal "Draft"); internal_status_label is the
            # configured name, for internal-only templates.
            'status': clean(f.status), 'status_label': clean(f.status_label),
            'internal_status_label': clean(statuses.label(f.status)) if f.status else '',
            'status_group': clean(f.status_group),
            'score': {'label': clean(score.get('label')), 'numeric': bool(score.get('numeric')),
                      'value': score.get('score'), 'outcome': clean(score.get('outcome')),
                      'vector': clean(score.get('vector')), 'text': clean(score.get('text'))},
            'category': clean(f.category),
            'assets': [{'name': clean(a.name), 'type': clean(a.asset_type)} for a in f.assets],
            'asset_names': ', '.join(clean(a.name) for a in f.assets),
            **by_key,
            'fields': ordered,
            'custom_fields': [{'key': clean(key), 'label': clean(label), 'value': clean(value)}
                              for (label, value), key in zip(f.custom_fields, f.custom_field_keys
                                                             or [''] * len(f.custom_fields))],
            'evidence': [_evidence(e, images) for e in f.evidence],
            'previously': [clean(report_line(r.get('relation'), r.get('ref'), r.get('engagement_name'),
                                             r.get('engagement_date')))
                           for r in hist_links.get(f.id) or []],
            'mark': clean(f.mark.token), 'mark_color': _mark_color(f.mark), 'mark_level': clean(f.mark.level),
        })

    testcases = []
    for t in t_items:
        by_key, ordered = _fields(t, _TESTCASE_FIELDS)
        testcases.append({
            'ref': t.ref, 'number': t.number, 'depth': t.depth, 'parent_ref': t.parent_ref or '',
            'title': clean(t.title), 'category': clean(t.category), 'status': t.status,
            'status_label': t.status_label, 'detection': clean(t.detection),
            'detection_outcome': t.detection_outcome,
            'assets': [clean(a) for a in t.assets], 'asset_names': ', '.join(clean(a) for a in t.assets),
            'findings': [{'ref': lf.ref or '', 'title': clean(lf.title), 'severity': lf.severity}
                         for lf in t.findings],
            'finding_refs': ', '.join(lf.ref for lf in t.findings if lf.ref),
            **by_key, 'fields': ordered,
            'evidence': [_evidence(e, images) for e in getattr(t, 'evidence', None) or []],
            'mark': clean(t.mark.token), 'mark_color': _mark_color(t.mark), 'mark_level': clean(t.mark.level),
        })

    cleanup = []
    for c in c_items:
        by_key, ordered = _fields(c, _CLEANUP_FIELDS)
        cleanup.append({
            'title': clean(c.title), 'type': clean(c.artifact_type), 'status': clean(c.status),
            'location': clean(c.location), 'assets': [clean(a) for a in c.assets],
            'asset_names': ', '.join(clean(a) for a in c.assets),
            'finding_refs': list(c.finding_refs), **by_key, 'fields': ordered,
            'mark': clean(c.mark.token), 'mark_color': _mark_color(c.mark), 'mark_level': clean(c.mark.level),
        })

    # The layout in order: the four old kinds, and BLOCK for every other
    # block Word prints (its body is filled in by the generator from the
    # block's view model: word/generator.py, utils/reports/portable.py).
    from utils.reports.blocks.base import DOCX
    from utils.reports.portable import body_title, prints_as_body
    sections = []
    for entry in doc.layout_entries():
        if entry[0] == 'block':
            b = entry[2]
            if not prints_as_body(b, DOCX):
                continue
            sections.append({
                'kind': 'BLOCK', 'block': b.kind, 'title': clean(body_title(b)),
                'content': rich('content', clean(b.title), ''), 'body': block_body([]),
                'mark': clean(b.mark.token), 'mark_color': _mark_color(b.mark),
                'heading_mark': clean(b.heading_mark.token), 'heading_mark_color': _mark_color(b.heading_mark),
                'page_break_before': bool(b.page_break_before),
            })
            continue
        s = entry[1]
        sections.append({
            'kind': s.kind, 'block': '', 'title': clean(s.title),
            'content': rich('content', clean(s.title), clean(s.content) if s.kind == 'TEXT' else ''),
            'body': block_body([]),
            'mark': clean(s.mark.token), 'mark_color': _mark_color(s.mark),
            'heading_mark': clean(s.heading_mark.token), 'heading_mark_color': _mark_color(s.heading_mark),
            'page_break_before': bool(s.page_break_before),
        })

    # Counts over what this report contains: its findings, or, in a layout
    # with no finding block (count-only), every finding picked for the
    # report, as severity and status only (content.CountedFinding).
    count_only = bool(getattr(doc, 'count_only', False))
    if count_only:
        tally = [(c.severity, clean(c.status), clean(c.status_label), clean(c.status_group))
                 for c in (doc.counted or [])]
    else:
        tally = [(f['severity'], f['status'], f['status_label'], f['status_group']) for f in findings]
    sev_counts = {s: 0 for s in SEVERITY_ORDER}
    status_counts: dict[str, int] = {}
    status_label_counts: dict[str, list] = {}   # client label → [first status key, count]
    group_counts = {g: 0 for g in _STATUS_GROUPS}
    for sev, st, st_label, grp in tally:
        sev_counts[sev] = sev_counts.get(sev, 0) + 1
        status_counts[st] = status_counts.get(st, 0) + 1
        row = status_label_counts.setdefault(st_label, [st, 0])
        row[1] += 1
        group_counts[grp] = group_counts.get(grp, 0) + 1
    tc_status = [t['status'] for t in testcases]
    tc_out = [t['detection_outcome'] for t in testcases]
    executed = sum(1 for t in t_items if getattr(t.src, 'is_executed', None))

    m = doc.marking
    banner = doc.banner
    marking = {
        'enabled': m is not None,
        'banner': clean(banner.text) if banner else '',
        'banner_level': clean(banner.level) if banner else '',
        'banner_color': _hex(banner.bg, '#FFFFFF') if banner else '',
        'banner_text_color': _hex(banner.fg, '#000000') if banner else '',
        'distribution_statement': clean(getattr(m, 'distribution_statement', None)) if m else '',
        'default_mark': clean(doc.default_mark.token),
        'default_mark_color': _mark_color(doc.default_mark),
        'structural_mark': clean(doc.structural_mark.token),
        'structural_mark_color': _mark_color(doc.structural_mark),
    }

    client_name = clean(getattr(client, 'name', None)) or clean(doc.client)
    return {
        'report': {
            'title': clean(doc.title),
            # Variables filled in (content.ReportDocument.resolve_variables).
            # A document's own subtitle, even empty (a subtitle made only of
            # variables with no value prints nothing, never the raw text).
            'subtitle': clean(doc.subtitle if hasattr(doc, 'subtitle')
                              else (getattr(theme, 'cover_subtitle', None) if theme else None)),
            'date': _long_date(doc.generated_on), 'date_iso': doc.generated_on.isoformat(),
            # The report's own (generate request), else the theme's (deprecated).
            'version': clean(doc.version),
            'ref': clean(doc.reference),
            # Draft or Final: what this document is (the generate request's
            # draft option, for the formats that print it).
            'status': 'Draft' if getattr(doc, 'status', 'FINAL') == 'DRAFT' else 'Final',
            'layout': clean(layout_name),
            # The structural parts the layout has (cover, contents,
            # risk_overview, attack_narrative), for a template to honour.
            'parts': sorted(getattr(doc, 'parts', None) or []),
        },
        'engagement': {
            'name': clean(doc.engagement_name), 'client': clean(doc.client),
            'type': _title(getattr(eng, 'engagement_type', None)),
            'status': _title(getattr(eng, 'status', None)),
            'start_date': _long_date(getattr(eng, 'start_date', None)),
            'end_date': _long_date(getattr(eng, 'end_date', None)),
            'description': rich('description', 'Description', clean(getattr(eng, 'description', None))),
            'scope': rich('scope', 'Scope', clean(getattr(eng, 'scope', None))),
            'objectives': rich('objectives', 'Objectives', clean(getattr(eng, 'objectives', None))),
        },
        'client': {'name': client_name, 'contact_name': clean(getattr(client, 'contact_name', None))},
        # What became of the earlier engagement's findings (the latest one
        # with something recorded): blocks/previous_findings.variables.
        'history': _history_vars(doc),
        'marking': marking,
        'sections': sections,
        'findings': findings,
        'testcases': testcases,
        'cleanup': cleanup,
        'counts': {
            'findings': len(tally),
            # Counts of findings the report doesn't hold (a layout with no
            # finding block): print numbers, never look for the findings.
            'count_only': count_only,
            'severity': sev_counts,
            'severity_rows': [{'severity': s, 'label': s.title(), 'count': sev_counts[s],
                               'color': sev_color(s)} for s in SEVERITY_ORDER],
            'status': status_counts,
            # One row per status as the client reads it (Draft and In Review
            # both read "Open", so they share a row).
            'status_rows': [{'status': k, 'label': label, 'count': n}
                            for label, (k, n) in status_label_counts.items()],
            'status_group': group_counts,
            # Flat aliases (report text variables take dotted names, not
            # lookups: utils/reports/variables.py).
            'critical': sev_counts['CRITICAL'], 'high': sev_counts['HIGH'], 'medium': sev_counts['MEDIUM'],
            'low': sev_counts['LOW'], 'info': sev_counts['INFO'],
            'open': group_counts.get('open', 0), 'remediated': group_counts.get('remediated', 0),
            'testcases': {
                'total': len(testcases), 'executed': executed,
                'passed': tc_status.count('pass'), 'failed': tc_status.count('fail'),
                'detected': tc_out.count('detected'), 'partial': tc_out.count('partial'),
                'missed': tc_out.count('missed'),
            },
            'shows_detection': any(o != 'not_assessed' for o in tc_out),
            # Whether the report holds test cases at all (some block needs
            # them): a figure of test cases prints only then, so a layout
            # without one never shows "0 test cases".
            'shows_testcases': 'TESTCASES' in kinds,
            'cleanup': len(cleanup),
        },
    }


def _history_vars(doc) -> dict:
    from utils.reports.blocks.previous_findings import variables
    out = variables(doc)
    return {k: clean(v) if isinstance(v, str) else v for k, v in out.items()}


_MD_IMAGE_RE = re.compile(r'/markdown-images/([0-9A-Za-z-]{8,64})')


def markdown_image_ids(ctx) -> set[str]:
    """Ids of every app-hosted markdown image a context's rich fields (and
    the markdown in block bodies) use."""
    from utils.reports.word.variables import BLOCK, RICH
    found: set[str] = set()

    def walk(v):
        if isinstance(v, dict):
            if RICH in v:
                found.update(_MD_IMAGE_RE.findall(v.get('text') or ''))
                return
            if BLOCK in v:
                for part in v.get('parts') or []:
                    found.update(_MD_IMAGE_RE.findall(part.get('md') or ''))
                    for row in part.get('rows') or []:
                        for c in (row.get('cells') or []) if isinstance(row, dict) else []:
                            found.update(_MD_IMAGE_RE.findall((c or {}).get('md') or ''))
                return
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(ctx)
    return found
