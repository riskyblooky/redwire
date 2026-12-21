"""The paged templates' view model, built from a render job.

Every decision that is not plain looping lives here, not in the templates:
which blocks print, which mark goes where (inline, strips above / below at
the profile's anchors, per-row cells, stamps over images), figure numbering
in document order, anchors, the contents, the header / footer zones, the
charts (``svg.py``), and turning author markdown into sanitised HTML
(``richtext``) with app images pointed at ``rw-asset:`` keys.

It runs in the render process on plain data (``job.build_job``'s output),
so it imports nothing from the database or the object store, and can be
unit-tested without rendering a PDF. The two things that touch files (image
sizes and burning a mark into a bitmap) come in as callables from
``worker.py``; without them the view still builds, with text-only stamps.
"""
from __future__ import annotations

import html as _html
import json
import re
from typing import Callable, Optional

from markupsafe import Markup, escape

from utils.reports import richtext
from utils.reports.paged import style

_ALIGN = {'LEFT': 'l', 'CENTER': 'c', 'RIGHT': 'r'}
_SEVERITIES = ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO')
_HEX = re.compile(r'[0-9A-F]{6}')
_STATUS_CLASS = {'progress': 'rw-st-progress', 'remediated': 'rw-st-remediated', 'accepted': 'rw-st-accepted'}
# Test-case verdict → class (from the client's side: an attack that worked is
# the problem, one that was blocked is the defence working), as pdf/sections.
_TC_STATUS_CLASS = {'pass': 'rw-tc-pass', 'fail': 'rw-tc-fail', 'exec': 'rw-tc-exec', 'none': 'rw-tc-none'}
# Content width per page size in points (20 mm side margins), for charts and
# for sizing the text stamped over an image.
CONTENT_WIDTH_PT = {'letter': 612.0 - 113.39, 'a4': 595.28 - 113.39}
# Largest image heights (blocks.css / base.css), in points.
_EVIDENCE_MAX_H_PT = 140 * 72 / 25.4
_INLINE_MAX_H_PT = 120 * 72 / 25.4
# The burned-in label face (stamp.py) and the text over it.
STAMP_FAMILY = 'RW Liberation Sans'

# Sanitised <img> tags pointing at a job asset (the sanitiser writes
# attributes double-quoted and escaped).
_ASSET_IMG = re.compile(r'<img\b([^>]*?)\bsrc="rw-asset:([A-Za-z0-9-]+)"([^>]*?)/?>')
_ALT = re.compile(r'\balt="([^"]*)"')


class _Marks:
    """Mark colours → indexed classes (``rw-mc-<n>``), so a level colour
    reaches CSS only as a validated token, never inside a style attribute."""

    def __init__(self):
        self.colours: dict[str, int] = {}

    def __call__(self, token: str, color: str) -> dict:
        if not token:
            return {'token': '', 'cls': '', 'color': ''}
        c = (color or '').upper().lstrip('#')
        if not _HEX.fullmatch(c):
            c = 'B91C1C'
        idx = self.colours.setdefault(c, len(self.colours))
        return {'token': token, 'cls': f'rw-mc-{idx}', 'color': f'#{c}'}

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
        if vert == 'TOP':
            above.append({**mark, 'align': _ALIGN[horiz]})
        else:
            # Kept on the page of the object it marks (content.css).
            below.append({**mark, 'align': _ALIGN[horiz], 'cls': f"{mark['cls']} rw-tm-below".strip()})
    return above, below


def _pct(x: float) -> str:
    return f'{max(0.0, min(100.0, x)):.3f}%'


class _Figures:
    """Every embedded image in document order (evidence and markdown
    images alike), numbered as Word and the other formats number them, and
    the marks drawn over them.

    ``probe(key) -> (w, h)`` gives an asset's pixel size; ``burn(key,
    {anchor: mark}, colour) -> key`` writes a copy with the mark burned into
    the bitmap and returns its asset key (None when it could not). Both come
    from the render process; without them stamps are text only."""

    def __init__(self, assets: dict, marks: _Marks, *, page_size: str, stamp_burn: bool,
                 probe: Optional[Callable] = None, burn: Optional[Callable] = None):
        self.assets = assets
        self.marks = marks
        self.n = 0
        self.width_pt = CONTENT_WIDTH_PT.get(page_size, CONTENT_WIDTH_PT['letter'])
        self.stamp_burn = stamp_burn
        self.probe = probe
        self.burn = burn
        self.stamped = 0

    def next(self) -> int:
        self.n += 1
        return self.n

    def stamp(self, key: str, mark: dict, anchors, max_h_pt: float) -> tuple[str, list]:
        """(asset key to print, overlay labels) for an image carrying
        ``mark`` at ``anchors`` (``stamp.stamp_anchors``: the overlay anchors,
        TOP_LEFT when there are none)."""
        from utils.reports import stamp as _stamp
        marks_by_anchor = _stamp.marks_for(mark['token'], anchors)
        if not marks_by_anchor:
            return key, []
        if self.stamp_burn and self.burn is not None:
            burned = self.burn(key, marks_by_anchor, mark['color'])
            if burned:
                key = burned
                self.stamped += 1
        size = self.probe(key) if self.probe is not None else None
        if not size:
            # No size known: a plain label in the corner.
            return key, [{**mark, 'cls_pos': f"rw-stamp-{a.lower().replace('_', '-')}", 'style': ''}
                         for a in marks_by_anchor]
        w, h = size
        (cw, ch), _off, placements = _stamp.plan_stamps(w, h, marks_by_anchor)
        # The image's printed width: its natural size (1 px = 0.75 pt) held
        # to the column width and the largest height, as the stylesheet does.
        disp_w = min(w * 0.75, self.width_pt, max_h_pt * w / h if h else self.width_pt)
        scale = disp_w / (cw or 1)
        labels = []
        for p in placements:
            x0, y0, x1, y1 = p.box
            fs = max(3.0, p.size * scale)
            # Numbers we computed, never text: positions over the image.
            labels.append({**mark, 'cls_pos': '', 'style': Markup(
                f'left:{_pct(100 * x0 / cw)};top:{_pct(100 * y0 / ch)};'
                f'width:{_pct(100 * (x1 - x0) / cw)};height:{_pct(100 * (y1 - y0) / ch)};'
                f'font-size:{fs:.2f}pt;line-height:{(y1 - y0) * scale:.2f}pt')})
        return key, labels


class _Rich:
    """Author markdown → sanitised HTML with our image keys, each app image
    wrapped as a numbered figure carrying its portion's mark."""

    def __init__(self, md_images: dict, assets: dict, figures: _Figures, image_anchors):
        self.md_images = md_images      # markdown image id → asset key
        self.assets = assets            # checked asset key → path
        self.figures = figures
        self.image_anchors = list(image_anchors or [])
        self.seq = 0

    def _resolve(self, image_id: str):
        key = self.md_images.get(image_id)
        return f'rw-asset:{key}' if key and key in self.assets else None

    def _allowed(self, src: str) -> bool:
        return src.startswith('rw-asset:') and src[len('rw-asset:'):] in self.assets

    def _figure(self, m: re.Match, mark: Optional[dict]) -> str:
        from utils.reports import stamp as _stamp
        key = m.group(2)
        altm = _ALT.search(m.group(1) + m.group(3))
        alt = _html.unescape(altm.group(1)) if altm else ''
        n = self.figures.next()
        labels: list = []
        if mark and mark['token']:
            # Inline images inherit the portion's mark and are always marked
            # over the picture (pdf/text.py): at the overlay anchors, or the
            # top left corner when the profile only marks captions. The mark
            # is on the picture, so the caption carries none (row 18: one
            # mark per inline image).
            key, labels = self.figures.stamp(key, mark, _stamp.stamp_anchors(self.image_anchors),
                                             _INLINE_MAX_H_PT)
        over = ''.join(
            f'<span class="rw-stamp {escape(lb["cls"])} {lb["cls_pos"]}"'
            + (f' style="{lb["style"]}"' if lb['style'] else '') + f'>{escape(lb["token"])}</span>'
            for lb in labels)
        alt_text = alt if alt and alt.lower() not in ('image', 'screenshot', 'img') else ''
        return (f'<span class="rw-mdfig" id="fig-{n}">'
                f'<span class="rw-stamp-box"><img class="rw-mdfig-img" src="rw-asset:{escape(key)}" '
                f'alt="{escape(alt or "Image")}">{over}</span>'
                f'<span class="rw-caption"><span class="rw-figno">Figure {n}.</span>'
                f'{(" " + str(escape(alt_text))) if alt_text else ""}</span></span>')

    def __call__(self, text: str, mark: Optional[dict] = None) -> Markup:
        if not text or not text.strip():
            return Markup('')
        self.seq += 1
        html = richtext.render(
            text, f'p{self.seq}',
            rewrite_images=lambda h: richtext.rewrite_markdown_image_srcs(h, self._resolve),
            image_src=self._allowed, log_name='paged report')
        # Sanitised: only allowlisted tags and attributes survive. Our figure
        # markup is built from escaped values and our own keys.
        html = _ASSET_IMG.sub(lambda m: self._figure(m, mark), html)
        return Markup(html)


def _field_text(rich_field) -> str:
    return (rich_field or {}).get('text') or ''


def _svg(s: Optional[str]) -> Optional[Markup]:
    """svg.py output: built from numbers and escaped labels only."""
    return Markup(s) if s else None


def build_view(job: dict, assets: dict, dropped: Optional[dict] = None, *,
               probe: Optional[Callable] = None, burn: Optional[Callable] = None) -> dict:
    """The template context. ``assets`` are the checked files (key → path);
    a staged image that failed its check is in ``dropped``. ``probe`` and
    ``burn``: see ``_Figures``."""
    from utils.reports import svg as _svgmod
    from utils.reports.content import testcase_summary_line

    ctx = job['context']
    paged = job['paged']
    marking = paged.get('marking') or {}
    marks = _Marks()
    theme = paged['theme']
    page_size = theme['page_size'] if theme['page_size'] in CONTENT_WIDTH_PT else 'letter'
    width_pt = CONTENT_WIDTH_PT[page_size]
    image_anchors = marking.get('image_anchors') or []
    table_anchors = marking.get('table_anchors') or []
    per_row = bool(marking.get('per_row'))
    stamp_images = bool(marking.get('stamp'))
    figures = _Figures(assets, marks, page_size=page_size, stamp_burn=stamp_images, probe=probe, burn=burn)
    rich = _Rich(job.get('markdown_images') or {}, assets, figures, image_anchors)
    show_filenames = bool(theme.get('show_filenames', True))
    show_graph = bool(theme.get('show_attack_graph', True))
    tokens_in = paged['tokens']
    structural = marks(ctx['marking']['structural_mark'], ctx['marking'].get('structural_mark_color', ''))
    dm = paged.get('default_mark') or {}
    default_mark = marks(dm.get('token', ''), dm.get('color', ''))
    chain = paged.get('chain')
    chain_t = ((chain['vault_nodes'], chain['edges'], {tuple(p) for p in chain['dupes']})
               if chain else None)
    kinds = {s['kind'] for s in ctx['sections']}

    contents: list = []
    blocks: list = []

    def table_marks(which):
        t = paged['tables'][which]
        m = marks(t['token'], t['color'])
        return (m,) + strips(m, table_anchors, caption_as=('BOTTOM', 'RIGHT'))

    def heading(bid: str, title: str, mark: dict) -> dict:
        contents.append({'href': f'#{bid}', 'level': 1, 'ref': '', 'mark': mark, 'title': title})
        return {'id': bid, 'title': title, 'mark': mark, 'bm': f"{mark['token']} {title}".strip()}

    # ── summaries of the findings (only when the layout has findings: R7) ──
    findings_ctx = ctx['findings'] if 'FINDINGS' in kinds else []
    sev_rows = [{'severity': r['severity'].lower(), 'label': r['label'], 'count': r['count']}
                for r in ctx['counts']['severity_rows']]
    agg_above, agg_below = strips(default_mark, table_anchors, caption_as=('BOTTOM', 'RIGHT'))
    if findings_ctx and theme.get('show_risk_overview', True):
        figs = _svgmod.key_figures(ctx)
        rating = figs[0]
        blocks.append({
            'kind': 'overview', **heading('risk-overview', 'Risk Overview', structural),
            'rating': rating['value'], 'rating_sev': rating['severity'].lower(), 'rating_note': rating['note'],
            'tiles': [{'value': f['value'], 'label': f['label'], 'key': f['key']} for f in figs[1:]],
            'donut': _svg(_svgmod.severity_donut_svg(ctx['counts']['severity_rows'], len(findings_ctx),
                                                    tokens=tokens_in, size=104.0)),
            'legend': sev_rows,
            'exposure': _svg(_svgmod.asset_exposure_svg(_svgmod.asset_exposure(ctx), tokens=tokens_in,
                                                        width=width_pt)),
            'above': agg_above, 'below': agg_below,
        })
    if findings_ctx and show_graph:
        graph = _svgmod.attack_graph_svg(ctx, chain=chain_t, tokens=tokens_in, width=width_pt)
        if graph:
            blocks.append({'kind': 'attack_graph', **heading('attack-graph', 'Attack Graph', structural),
                           'svg': _svg(graph)})

    for si, sec in enumerate(ctx['sections'], 1):
        kind = sec['kind']
        hmark = marks(sec['heading_mark'], sec.get('heading_mark_color', ''))
        title = sec['title'] or kind.replace('_', ' ').title()
        block = {'kind': kind.lower(), **heading(f'sec-{si}', title, hmark),
                 'page_break': bool(sec['page_break_before'])}
        smark = marks(sec.get('mark', ''), sec.get('mark_color', ''))
        if kind == 'TEXT':
            block['html'] = rich(_field_text(sec['content']), smark)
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
                             'status': f['status_label'],
                             'status_cls': _STATUS_CLASS.get(f['status_group'], '')})
                above, below = strips(fmark, table_anchors, caption_as=('BOTTOM', 'RIGHT'))
                fields = [{'label': fld['label'], 'key': fld['key'], 'html': rich(fld['text'], fmark)}
                          for fld in f['fields'] if (fld.get('text') or '').strip()]
                evidence = []
                for e in f['evidence']:
                    emark = marks(e['mark'], e.get('mark_color', ''))
                    desc = e['description'] or ''
                    caption = '  '.join(p for p in (desc, f"[{e['filename']}]" if show_filenames and
                                                    e['filename'] else '') if p)
                    item = {'mark': emark, 'caption': caption, 'filename': e['filename'],
                            'description': desc, 'caption_mark': 'CAPTION' in image_anchors,
                            'show_filename': show_filenames}
                    key = (e.get('image') or {}).get('$image') if e['is_image'] else None
                    if key and key in assets:
                        n = figures.next()
                        ea, eb = strips(emark, image_anchors)
                        labels: list = []
                        if stamp_images and emark['token']:
                            from utils.reports import stamp as _stamp
                            key, labels = figures.stamp(key, emark, _stamp.stamp_anchors(image_anchors),
                                                        _EVIDENCE_MAX_H_PT)
                        item.update(kind='image', src=f'rw-asset:{key}', id=f'fig-{n}', number=n,
                                    above=ea, below=eb, stamps=labels,
                                    alt=desc or f"Screenshot: {e['filename'] or 'evidence'}")
                    elif e['is_image']:
                        item.update(kind='missing')
                    else:
                        item.update(kind='file')
                    evidence.append(item)
                attack_path = None
                if show_graph:
                    attack_path = _svg(_svgmod.finding_graph_svg(ctx, f['ref'], chain=chain_t, tokens=tokens_in,
                                                                 width=width_pt - 8))
                findings.append({
                    'ref': f['ref'], 'title': f['title'], 'mark': fmark,
                    'bm': f"{f['ref']}  {(fmark['token'] + ' ') if fmark['token'] else ''}{f['title']}",
                    'severity': sev.lower(), 'severity_label': f['severity_label'],
                    'status': f['status_label'],
                    'status_cls': _STATUS_CLASS.get(f['status_group'], ''),
                    'score_label': score['label'] or 'Score', 'score': score['text'] or '—',
                    'assets': f['asset_names'] or 'N/A', 'category': f['category'],
                    'fields': fields,
                    'custom_fields': f['custom_fields'],
                    'attack_path': attack_path,
                    'evidence': evidence, 'above': above, 'below': below,
                })
                contents.append({'href': f"#{f['ref']}", 'level': 2, 'ref': f['ref'], 'mark': fmark,
                                 'title': f['title']})
            block.update(rows=rows, findings=findings, table_mark=tmark, above=top, below=bottom,
                         distribution={'bar': _svg(_svgmod.severity_bar_svg(ctx['counts']['severity_rows'],
                                                                            tokens=tokens_in, width=width_pt)),
                                       'legend': sev_rows, 'above': agg_above, 'below': agg_below},
                         severity_bar=bool(theme.get('show_severity_bar', True)))
        elif kind == 'TESTCASES':
            tmark, top, bottom = table_marks('testcases')
            rows, details = [], []
            show_det = bool(ctx['counts']['shows_detection'])
            for t in ctx['testcases']:
                tm = marks(t['mark'], t.get('mark_color', ''))
                depth = min(int(t['depth']), 6)
                rows.append({'ref': t['ref'], 'number': t['number'], 'depth': depth, 'title': t['title'],
                             'mark': tm, 'category': t['category'], 'status': t['status_label'],
                             'status_cls': _TC_STATUS_CLASS.get(t['status'], 'rw-tc-none'),
                             'detection': t['detection'], 'findings': t['finding_refs']})
                meta = []
                if t['category']:
                    meta.append({'label': 'CATEGORY', 'value': t['category']})
                if show_det and t['detection']:
                    meta.append({'label': 'DETECTION', 'value': t['detection']})
                if t['asset_names']:
                    meta.append({'label': 'ASSETS', 'value': t['asset_names']})
                if t['findings']:
                    meta.append({'label': 'DISCOVERED FINDINGS', 'value': ', '.join(
                        f"{lf['ref']} {lf['title']} ({lf['severity'].title()})".strip() for lf in t['findings'])})
                above, below = strips(tm, table_anchors, caption_as=('BOTTOM', 'RIGHT'))
                details.append({
                    'id': f"tc-{t['ref']}", 'number': t['number'], 'title': t['title'], 'mark': tm,
                    'depth': depth, 'status': t['status_label'],
                    'status_cls': _TC_STATUS_CLASS.get(t['status'], 'rw-tc-none'), 'meta': meta,
                    'fields': [{'label': fld['label'].upper(), 'html': rich(fld['text'], tm)}
                               for fld in t['fields'] if (fld.get('text') or '').strip()],
                    'above': above, 'below': below,
                })
            summary = testcase_summary_line(ctx['counts']['testcases'])
            if show_det:
                c = ctx['counts']['testcases']
                summary += (f" · {c['detected']} detected · {c['partial']} partially detected · "
                            f"{c['missed']} not detected")
            block.update(rows=rows, details=details, table_mark=tmark, above=top, below=bottom,
                         show_detection=show_det, summary=summary if rows else '')
        elif kind == 'CLEANUP_ARTIFACTS':
            tmark, top, bottom = table_marks('cleanup')
            rows, details = [], []
            for i, c in enumerate(ctx['cleanup'], 1):
                cm = marks(c['mark'], c.get('mark_color', ''))
                rows.append({'title': c['title'], 'mark': cm, 'type': c['type'], 'status': c['status'],
                             'location': c['location'] or 'N/A', 'assets': c['asset_names']})
                meta = [{'label': lbl, 'value': val} for lbl, val in (
                    ('TYPE', c['type']), ('STATUS', c['status']), ('LOCATION', c['location']),
                    ('ASSETS', c['asset_names'])) if val]
                fields = [{'label': fld['label'].upper(), 'html': rich(fld['text'], cm)}
                          for fld in c['fields'] if (fld.get('text') or '').strip()]
                if meta or fields:
                    above, below = strips(cm, table_anchors, caption_as=('BOTTOM', 'RIGHT'))
                    details.append({'id': f'ca-{i}', 'number': i, 'title': c['title'], 'mark': cm,
                                    'meta': meta, 'fields': fields, 'above': above, 'below': below})
            block.update(kind='cleanup', rows=rows, details=details, table_mark=tmark, above=top, below=bottom)
        else:
            contents.pop()
            continue
        blocks.append(block)

    legend = [{'name': lg['name'], 'cls': f"rw-lg-{lg['index']}"} for lg in marking.get('legend', [])]
    tokens = {**tokens_in, **marks.tokens()}
    # Every text the document prints, to decide whether the CJK face is needed.
    from utils.reports.font_catalog import font_face_css, needs_cjk
    cjk = needs_cjk(json.dumps(ctx, ensure_ascii=False), json.dumps(paged, ensure_ascii=False))
    families = {STAMP_FAMILY} if figures.n else set()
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
        'header_logo': 'logo' in assets,
        'structural_mark': structural, 'per_row': per_row,
        'contents': contents, 'blocks': blocks, 'css': css,
        'figures': figures.n, 'stamped': figures.stamped,
        'dropped': sorted((dropped or {}).keys()),
    }
