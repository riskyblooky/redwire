"""Findings in detail: one entry per finding, with its fields, custom fields,
attack path and evidence. Its ``severities`` and ``status_groups`` filters
are part of the disclosure rule (``filters.py``), and its ``fields`` and
``evidence`` choices decide what the content model carries for every format
(``content.py``: the union over the layout's detail blocks)."""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import Field, StringConstraints, field_validator

from utils.reports.blocks.base import DOCUMENT_FORMATS, CommonOptions
from utils.reports.blocks.filters import SEVERITIES, STATUS_GROUPS

kind = 'finding_details'
label = 'Finding details'
description = 'Each finding in full: description, impact, steps, recommendations, evidence and attack path.'
needs = ('findings', 'chain')
formats = DOCUMENT_FORMATS
template = 'finding_details'

Severity = Literal['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']
StatusGroup = Literal['open', 'progress', 'remediated', 'accepted']
FIELD_PATTERN = (r'^(description|impact|steps_to_reproduce|technical_details|mitigations|fix_verification|references'
                 r'|cf:[a-z0-9_]{1,64})$')
FieldKey = Annotated[str, StringConstraints(pattern=FIELD_PATTERN)]
STANDARD_FIELDS = ('description', 'impact', 'steps_to_reproduce', 'technical_details', 'mitigations', 'fix_verification',
                   'references')
# How to confirm the fix follows the fix; it prints only when filled in.
DEFAULT_FIELDS = ['description', 'impact', 'mitigations', 'fix_verification', 'steps_to_reproduce', 'technical_details',
                  'references']
_RANK = {s: i for i, s in enumerate(SEVERITIES)}


def _dedupe(v):
    seen, out = set(), []
    for x in v or []:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


class Options(CommonOptions):
    severities: list[Severity] = Field(list(SEVERITIES), max_length=5,
                                       description='Severities shown. A finding that no findings block shows is left '
                                                   'out of the whole report, counts included.')
    status_groups: list[StatusGroup] = Field(list(STATUS_GROUPS), max_length=4,
                                             description='Statuses shown. A finding that no findings block shows is left '
                                                         'out of the whole report, counts included.')
    fields: list[FieldKey] = Field(list(DEFAULT_FIELDS), max_length=40,
                                   description='Fields, in the order they print. If you pick no custom fields, '
                                               'every custom field shown in reports prints after these.')
    field_labels: dict[FieldKey, Annotated[str, StringConstraints(max_length=80)]] = Field(
        {}, max_length=40, description='Print a field under a different heading.')
    layout: Literal['page_each', 'flow'] = Field('page_each', description='Start every finding on a new page, '
                                                                         'or run them on one after another.')
    compact_from: Optional[Literal['MEDIUM', 'LOW', 'INFO']] = Field(
        'LOW', description='Findings of this severity and below flow on without a page of their own and '
                           'without an attack path. None: every finding gets the full layout.')
    evidence: Literal['inline', 'appendix', 'none'] = Field('inline', description='Evidence under each finding, '
                                                                                  'in an appendix after them, or '
                                                                                  'not at all.')
    show_assets: bool = Field(True, description='The affected assets line.')
    show_vector: bool = Field(True, description='The score vector next to the score.')
    show_history: bool = Field(True, description='Under a finding linked to the same finding in an earlier '
                                                 'engagement of the client: "Previously reported as F04 in ...".')
    attack_path: bool = Field(False, description="Each finding's attack path graph (when the theme's attack "
                                                 "graph switch is on).")

    _dd = field_validator('severities', 'status_groups', 'fields')(_dedupe)


def _score_text(score: dict, show_vector: bool) -> str:
    if show_vector:
        return score['text'] or '—'
    if score['numeric']:
        return '—' if score['value'] is None else f"{score['value']:.1f}"
    return score['outcome'] or '—'


def _entries(f: dict, opts: dict, rich, fmark) -> list:
    """Fields and custom fields in the block's order, labels overridden."""
    fields = list(opts.get('fields') or [])
    labels = opts.get('field_labels') or {}
    std = {fld['key']: fld for fld in f['fields'] if (fld.get('text') or '').strip()}
    cfs = f['custom_fields']
    named_cf = [k for k in fields if k.startswith('cf:')]
    out = []
    for key in fields:
        if key.startswith('cf:'):
            for cf in cfs:
                if cf.get('key') == key[3:]:
                    out.append({'kind': 'plain', 'key': key, 'label': labels.get(key) or cf['label'],
                                'value': cf['value']})
        elif key in std:
            out.append({'kind': 'rich', 'key': key, 'label': labels.get(key) or std[key]['label'],
                        'html': rich(std[key]['text'], fmark, level=2)})
    if not named_cf:
        out += [{'kind': 'plain', 'key': f"cf:{cf.get('key', '')}",
                 'label': labels.get(f"cf:{cf.get('key', '')}") or cf['label'], 'value': cf['value']} for cf in cfs]
    return out


def _evidence(v, f: dict) -> list:
    from utils.reports import stamp as _stamp
    from utils.reports.paged.view import _EVIDENCE_MAX_H_PT, strips
    out = []
    for e in f['evidence']:
        emark = v.mark_of(e)
        desc = e['description'] or ''
        caption = '  '.join(p for p in (desc, f"[{e['filename']}]" if v.show_filenames and e['filename'] else '')
                            if p)
        item = {'mark': emark, 'caption': caption, 'filename': e['filename'], 'description': desc,
                'caption_mark': 'CAPTION' in v.image_anchors, 'show_filename': v.show_filenames}
        key = (e.get('image') or {}).get('$image') if e['is_image'] else None
        if key and key in v.assets:
            n = v.figures.next(key)
            ea, eb = strips(emark, v.image_anchors)
            labels: list = []
            if v.stamp_images and emark['token']:
                key, labels = v.figures.stamp(key, emark, _stamp.stamp_anchors(v.image_anchors), _EVIDENCE_MAX_H_PT)
            # The PDF's text alternative: the description, else the file's
            # name (only when the theme prints file names), else the number.
            alt = desc.strip() or (f"Screenshot: {e['filename']}" if v.show_filenames and e['filename']
                                   else f'Screenshot, figure {n}')
            item.update(kind='image', src=f'rw-asset:{key}', id=f'fig-{n}', number=n, above=ea, below=eb,
                        stamps=labels, alt=alt)
        elif e['is_image']:
            item.update(kind='missing')
        else:
            item.update(kind='file')
        out.append(item)
    return out


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _SEVERITIES, _STATUS_CLASS, _svg, strips
    opts = b.get('options') or {}
    findings = v.limited(v.findings_for(opts))
    if not findings and (opts.get('hide_when_empty') or not opts.get('show_title', True)):
        # Continuing a summary (no title of its own): the summary already
        # said there are none.
        return None
    block = v.frame(b, template)
    compact_from = opts.get('compact_from')
    compact_rank = _RANK.get(compact_from, 99) if compact_from else 99
    evidence_mode = opts.get('evidence') or 'inline'
    out, appendix = [], []
    for f in findings:
        fmark = v.mark_of(f)
        sev = f['severity'] if f['severity'] in _SEVERITIES else 'INFO'
        compact = _RANK.get(sev, 4) >= compact_rank
        anchor = v.anchor_for(f['ref'])
        above, below = strips(fmark, v.table_anchors, caption_as=('BOTTOM', 'RIGHT'))
        entries = _entries(f, opts, v.rich, fmark)
        evidence = []
        if evidence_mode == 'inline':
            evidence = _evidence(v, f)
        attack_path = None
        if opts.get('attack_path') and v.show_graph and not compact:
            attack_path = _svg(_svgmod.finding_graph_svg(v.ctx, f['ref'], chain=v.chain_t, tokens=v.tokens,
                                                         width=v.width_pt - 8))
        score = f['score']
        out.append({
            'ref': f['ref'], 'anchor': anchor, 'title': f['title'], 'mark': fmark,
            'bm': f"{f['ref']}  {(fmark['token'] + ' ') if fmark['token'] else ''}{f['title']}",
            'severity': sev.lower(), 'severity_label': f['severity_label'], 'status': f['status_label'],
            'status_cls': _STATUS_CLASS.get(f['status_group'], ''),
            'score_label': score['label'] or 'Score', 'score': _score_text(score, bool(opts.get('show_vector', True))),
            'assets': (f['asset_names'] or 'N/A') if opts.get('show_assets', True) else None,
            'category': f['category'], 'entries': entries, 'attack_path': attack_path, 'evidence': evidence,
            'previously': list(f.get('previously') or []) if opts.get('show_history', True) else [],
            'above': above, 'below': below,
            'flow': opts.get('layout') == 'flow' or compact, 'compact': compact,
        })
        v.contents.append({'href': f'#{anchor}', 'level': 2, 'ref': f['ref'], 'mark': fmark, 'title': f['title']})
    if evidence_mode == 'appendix':
        for f, item in zip(findings, out):
            ev = _evidence(v, f)
            if ev:
                appendix.append({'ref': f['ref'], 'title': f['title'], 'mark': item['mark'], 'evidence': ev})
    block.update(findings=out, appendix=appendix, severity_bar=bool(v.theme.get('show_severity_bar', True)),
                 subhead=not block['show_title'],
                 empty='No findings recorded for this engagement.')
    return block
