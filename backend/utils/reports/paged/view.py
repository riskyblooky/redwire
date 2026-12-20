"""The paged templates' view model, built from a render job.

Every decision that is not plain looping lives here, not in the templates:
which blocks print, which mark goes where (inline, strips above / below at
the profile's anchors, per-row cells), figure numbering, anchors, the
contents, the header / footer zones, and turning author markdown into
sanitised HTML (``richtext``) with app images pointed at ``rw-asset:`` keys.

It runs in the render process on plain data (``job.build_job``'s output),
so it imports nothing from the database or the object store, and can be
unit-tested without rendering a PDF.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from markupsafe import Markup

from utils.reports import richtext
from utils.reports.paged import style

_ALIGN = {'LEFT': 'l', 'CENTER': 'c', 'RIGHT': 'r'}
_SEVERITIES = ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO')
_HEX = re.compile(r'[0-9A-F]{6}')
_STATUS_CLASS = {'progress': 'rw-st-progress', 'remediated': 'rw-st-remediated', 'accepted': 'rw-st-accepted'}


class _Marks:
    """Mark colours → indexed classes (``rw-mc-<n>``), so a level colour
    reaches CSS only as a validated token, never inside a style attribute."""

    def __init__(self):
        self.colours: dict[str, int] = {}

    def __call__(self, token: str, color: str) -> dict:
        if not token:
            return {'token': '', 'cls': ''}
        c = (color or '').upper().lstrip('#')
        if not _HEX.fullmatch(c):
            c = 'B91C1C'
        idx = self.colours.setdefault(c, len(self.colours))
        return {'token': token, 'cls': f'rw-mc-{idx}'}

    def tokens(self) -> dict:
        return {f'rw-mark-{i}': f'#{c}' for c, i in self.colours.items()}


def strips(mark: dict, anchors, *, caption_as: Optional[tuple] = None) -> tuple[list, list]:
    """(above, below) mark strips for one object at the profile's anchors,
    as ``pdf/marking.py`` places them: one per distinct position, CAPTION
    skipped (images: the caption carries the mark) or mapped to bottom right
    (tables, ``caption_as=('BOTTOM', 'RIGHT')``)."""
    if not mark['token']:
        return [], []
    above, below, seen = [], [], set()
    for a in anchors or []:
        if a == 'CAPTION':
            if not caption_as:
                continue
            vert, horiz = caption_as
        else:
            parts = str(a).split('_')
            if len(parts) != 2 or parts[0] not in ('TOP', 'BOTTOM') or parts[1] not in _ALIGN:
                continue
            vert, horiz = parts
        if (vert, horiz) in seen:
            continue
        seen.add((vert, horiz))
        (above if vert == 'TOP' else below).append({**mark, 'align': _ALIGN[horiz]})
    return above, below


class _Rich:
    """Author markdown → sanitised HTML with our image keys."""

    def __init__(self, md_images: dict, assets: dict):
        self.md_images = md_images      # markdown image id → asset key
        self.assets = assets            # checked asset key → path
        self.seq = 0

    def _resolve(self, image_id: str):
        key = self.md_images.get(image_id)
        return f'rw-asset:{key}' if key and key in self.assets else None

    def _allowed(self, src: str) -> bool:
        return src.startswith('rw-asset:') and src[len('rw-asset:'):] in self.assets

    def __call__(self, text: str) -> Markup:
        if not text or not text.strip():
            return Markup('')
        self.seq += 1
        html = richtext.render(
            text, f'p{self.seq}',
            rewrite_images=lambda h: richtext.rewrite_markdown_image_srcs(h, self._resolve),
            image_src=self._allowed, log_name='paged report')
        # Sanitised: only allowlisted tags and attributes survive.
        return Markup(html)


def _field_text(rich_field) -> str:
    return (rich_field or {}).get('text') or ''


def build_view(job: dict, assets: dict, dropped: Optional[dict] = None) -> dict:
    """The template context. ``assets`` are the checked files (key → path);
    a staged image that failed its check is in ``dropped``."""
    ctx = job['context']
    paged = job['paged']
    marking = paged.get('marking') or {}
    marks = _Marks()
    rich = _Rich(job.get('markdown_images') or {}, assets)
    image_anchors = marking.get('image_anchors') or []
    table_anchors = marking.get('table_anchors') or []
    per_row = bool(marking.get('per_row'))
    theme = paged['theme']
    show_filenames = bool(theme.get('show_filenames', True))
    structural = marks(ctx['marking']['structural_mark'], ctx['marking'].get('structural_mark_color', ''))

    contents: list = []
    blocks: list = []
    figure_no = 0

    def table_marks(which):
        t = paged['tables'][which]
        m = marks(t['token'], t['color'])
        return (m,) + strips(m, table_anchors, caption_as=('BOTTOM', 'RIGHT'))

    for si, sec in enumerate(ctx['sections'], 1):
        kind = sec['kind']
        heading = marks(sec['heading_mark'], sec.get('heading_mark_color', ''))
        block = {'kind': kind.lower(), 'id': f'sec-{si}', 'title': sec['title'] or kind.title(),
                 'mark': heading, 'page_break': bool(sec['page_break_before'])}
        block['bm'] = f"{heading['token']} {block['title']}".strip()
        contents.append({'href': f"#{block['id']}", 'level': 1, 'ref': '', 'mark': heading,
                         'title': block['title']})
        if kind == 'TEXT':
            block['html'] = rich(_field_text(sec['content']))
        elif kind == 'FINDINGS':
            tmark, top, bottom = table_marks('findings')
            rows, findings = [], []
            for f in ctx['findings']:
                fmark = marks(f['mark'], f.get('mark_color', ''))
                sev = f['severity'] if f['severity'] in _SEVERITIES else 'INFO'
                score = f['score']
                rows.append({'ref': f['ref'], 'href': f"#{f['ref']}", 'title': f['title'], 'mark': fmark,
                             'severity': sev.lower(), 'severity_label': f['severity_label'],
                             'score': ('—' if score['value'] is None else f"{score['value']:.1f}")
                             if score['numeric'] else (score['outcome'] or '—'),
                             'status': f['status_label']})
                above, below = strips(fmark, table_anchors, caption_as=('BOTTOM', 'RIGHT'))
                evidence = []
                for e in f['evidence']:
                    emark = marks(e['mark'], e.get('mark_color', ''))
                    caption = e['caption'] if show_filenames else (e['description'] or '')
                    item = {'mark': emark, 'caption': caption, 'filename': e['filename'],
                            'caption_mark': 'CAPTION' in image_anchors}
                    key = (e.get('image') or {}).get('$image') if e['is_image'] else None
                    if key and key in assets:
                        figure_no += 1
                        ea, eb = strips(emark, image_anchors)
                        item.update(kind='image', src=f'rw-asset:{key}', id=f'fig-{figure_no}',
                                    number=figure_no, above=ea, below=eb,
                                    alt=e['description'] or f"Screenshot: {e['filename'] or 'evidence'}")
                    elif e['is_image']:
                        item.update(kind='missing')
                    else:
                        item.update(kind='file')
                    evidence.append(item)
                findings.append({
                    'ref': f['ref'], 'title': f['title'], 'mark': fmark,
                    'bm': f"{f['ref']}  {(fmark['token'] + ' ') if fmark['token'] else ''}{f['title']}",
                    'severity': sev.lower(), 'severity_label': f['severity_label'],
                    'status': f['status_label'],
                    'status_cls': _STATUS_CLASS.get(f['status_group'], ''),
                    'score_label': score['label'] or 'Score', 'score': score['text'] or '—',
                    'assets': f['asset_names'] or 'N/A', 'category': f['category'],
                    'fields': [{'label': fld['label'], 'key': fld['key'], 'html': rich(fld['text'])}
                               for fld in f['fields'] if (fld.get('text') or '').strip()],
                    'custom_fields': f['custom_fields'],
                    'evidence': evidence, 'above': above, 'below': below,
                })
                contents.append({'href': f"#{f['ref']}", 'level': 2, 'ref': f['ref'], 'mark': fmark,
                                 'title': f['title']})
            block.update(rows=rows, findings=findings, table_mark=tmark, above=top, below=bottom)
        elif kind == 'TESTCASES':
            tmark, top, bottom = table_marks('testcases')
            block.update(rows=[{
                'ref': t['ref'], 'number': t['number'], 'depth': min(int(t['depth']), 6),
                'title': t['title'], 'mark': marks(t['mark'], t.get('mark_color', '')),
                'category': t['category'], 'status': t['status_label'], 'detection': t['detection'],
                'findings': t['finding_refs'],
            } for t in ctx['testcases']], table_mark=tmark, above=top, below=bottom,
                show_detection=bool(ctx['counts']['shows_detection']))
        elif kind == 'CLEANUP_ARTIFACTS':
            tmark, top, bottom = table_marks('cleanup')
            block.update(kind='cleanup', rows=[{
                'title': c['title'], 'mark': marks(c['mark'], c.get('mark_color', '')),
                'type': c['type'], 'status': c['status'], 'location': c['location'],
                'assets': c['asset_names'],
            } for c in ctx['cleanup']], table_mark=tmark, above=top, below=bottom)
        else:
            continue
        blocks.append(block)

    legend = [{'name': lg['name'], 'cls': f"rw-lg-{lg['index']}"} for lg in marking.get('legend', [])]
    tokens = {**paged['tokens'], **marks.tokens()}
    # Every text the document prints, to decide whether the CJK face is needed.
    from utils.reports.font_catalog import font_face_css, needs_cjk
    cjk = needs_cjk(json.dumps(ctx, ensure_ascii=False), json.dumps(paged, ensure_ascii=False))
    families = set()
    for name in ('rw-font-body', 'rw-font-head', 'rw-font-mono'):
        val = tokens.get(name, '')
        if style.valid(name, val):
            families.update(re.findall(r"'(RW [A-Za-z ]+)'", val))
    css = {
        'fonts': Markup(font_face_css(sorted(families), cjk=cjk)),
        'tokens': Markup(style.token_css(tokens)),
        'rules': Markup(style.indexed_rules(len(marks.colours), len(legend))),
    }
    cover = dict(paged['cover'])
    cover.update(logo='logo' in assets, legend=legend if marking.get('show_legend') else [],
                 distribution=marking.get('distribution', ''))
    return {
        'lang': paged.get('lang', 'en'), 'meta': paged['meta'], 'banner': paged.get('banner'),
        'draft': bool(job.get('draft')), 'zones': theme['zones'], 'theme': theme, 'cover': cover,
        'structural_mark': structural, 'per_row': per_row,
        'contents': contents, 'blocks': blocks, 'css': css,
        'dropped': sorted((dropped or {}).keys()),
    }
