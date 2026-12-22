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
# Alt text that says nothing about the picture.
_GENERIC_ALT = ('', 'image', 'img', 'screenshot', 'picture', 'photo')
_FILE_NAME = re.compile(r'[^\s/\\]{1,200}\.(?:png|jpe?g|gif|webp|bmp|tiff?)', re.I)

# Tagged PDF (docs/report-engine-weasyprint.md 7.5) over sanitised author
# HTML (attributes double-quoted, no nested links):
# - a link holds text only: WeasyPrint gives every element inside <a> a link
#   annotation of its own, outside the Link structure element (PDF/UA 7.18.5);
_LINK = re.compile(r'(<a\b[^>]*>)(.*?)(</a>)', re.S)
_TAG = re.compile(r'<[^>]+>')
_IMG_ALT = re.compile(r'<img\b[^>]*?\balt="([^"]*)"[^>]*>')
# - header cells say what they head (markdown tables: the header row);
_TH = re.compile(r'<th(?=[\s>])(?![^>]*\bscope=)')
# - author headings continue the document's outline without skipping a
#   level (PDF/UA 7.4.2): see ``relevel_headings``.
_HEADING = re.compile(r'<(/?)h([1-6])(?=[\s>])')


def text_only_links(html: str) -> str:
    """Inline markup inside a link dropped, its text kept (an image inside a
    link keeps its alt text)."""
    def sub(m: re.Match) -> str:
        inner = _IMG_ALT.sub(lambda i: i.group(1), m.group(2))
        return m.group(1) + _TAG.sub('', inner) + m.group(3)
    return _LINK.sub(sub, html)


def scope_header_cells(html: str) -> str:
    return _TH.sub('<th scope="col"', html)


def relevel_headings(html: str, base: int) -> str:
    """Author headings moved under the heading they print beneath (level
    ``base``; 0 when there is none): the shallowest becomes ``base + 1`` and
    none goes more than one level deeper than the one before it. Levels stop
    at 6."""
    levels = [int(m.group(2)) for m in _HEADING.finditer(html) if not m.group(1)]
    if not levels:
        return html
    top = min(levels)
    state = {'prev': base, 'open': []}

    def sub(m: re.Match) -> str:
        if m.group(1):
            new = state['open'].pop() if state['open'] else int(m.group(2))
            return f'</h{new}'
        new = min(6, max(1, base + 1 + int(m.group(2)) - top), state['prev'] + 1)
        state['prev'] = new
        state['open'].append(new)
        return f'<h{new}'
    return _HEADING.sub(sub, html)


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
        # Evidence asset key → the number it first printed under (figure
        # mentions resolve to it).
        self.by_key: dict = {}

    def next(self, key: Optional[str] = None) -> int:
        self.n += 1
        if key:
            self.by_key.setdefault(key, self.n)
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


# A figure mention's placeholder in the built HTML until every figure has its
# number: private-use characters around a per-render nonce and a slot index.
_SLOT_OPEN, _SLOT_CLOSE = '\ue000', '\ue001'


class _Xrefs:
    """Finding and figure mentions (``utils/reports/xrefs.py``) as this
    engine prints them: a finding as an internal link to its entry
    (``#F03``, when a finding details block prints it; else its reference as
    text), a figure as "Figure N" linked to it.

    Figure numbers are known only once every block is built (a mention may
    come before its figure), so a figure mention is written as a placeholder
    and ``fill`` puts the number in the finished HTML. A figure the document
    does not print (a preview's first few findings) reads as its label."""

    def __init__(self, data: dict, finding_anchor: dict):
        import secrets
        self.findings = {str(k).lower(): v for k, v in (data.get('findings') or {}).items()}
        self.figures = {str(k).lower(): v for k, v in (data.get('figures') or {}).items()}
        self.finding_anchor = finding_anchor
        self.nonce = secrets.token_hex(8)
        self.slots: list[tuple] = []
        self._slot_re = re.compile(re.escape(_SLOT_OPEN + self.nonce) + r':(\d{1,6})' + re.escape(_SLOT_CLOSE))

    def __call__(self, kind: str, tid: str, inner: str) -> str:
        from utils.reports import xrefs
        if kind == 'finding':
            ref = self.findings.get(tid)
            if ref is None:
                return xrefs.text(xrefs.EXCLUDED['finding'])
            anchor = self.finding_anchor.get(ref)
            return xrefs.link(f'#{anchor}', ref) if anchor else xrefs.text(ref)
        fig = self.figures.get(tid)
        if fig is None:
            return xrefs.text(xrefs.EXCLUDED['figure'])
        self.slots.append((fig.get('key'), str(fig.get('label') or '')))
        return f'{_SLOT_OPEN}{self.nonce}:{len(self.slots) - 1}{_SLOT_CLOSE}'

    def fill(self, html: str, numbers: dict) -> str:
        """``numbers``: asset key → figure number (``_Figures.by_key``)."""
        from utils.reports import xrefs
        if not self.slots:
            return html

        def sub(m: re.Match) -> str:
            i = int(m.group(1))
            if i >= len(self.slots):
                return ''
            key, label = self.slots[i]
            n = numbers.get(key) if key else None
            return xrefs.link(f'#fig-{n}', f'Figure {n}') if n else xrefs.text(label)
        return self._slot_re.sub(sub, html)


class _Rich:
    """Author markdown → sanitised HTML with our image keys, each app image
    wrapped as a numbered figure carrying its portion's mark, and finding /
    figure mentions as internal links (``_Xrefs``)."""

    def __init__(self, md_images: dict, assets: dict, figures: _Figures, image_anchors, xref=None,
                 names: Optional[dict] = None):
        self.md_images = md_images      # markdown image id → asset key
        self.assets = assets            # checked asset key → path
        self.figures = figures
        self.image_anchors = list(image_anchors or [])
        self.xref = xref
        # Asset key → the uploaded file's name, for alt text (only when the
        # theme prints file names).
        self.names = names or {}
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
        alt_text = alt if alt.strip().lower() not in _GENERIC_ALT else ''
        name = self.names.get(m.group(2))
        # The PDF's text alternative: the author's alt text, else the file's
        # name, else the figure number (the caption reads "Figure n."). The
        # editor writes the pasted file's name as the alt text: said as such.
        if alt_text and _FILE_NAME.fullmatch(alt_text.strip()):
            described = f'Image: {alt_text.strip()}'
        else:
            described = alt_text or (f'Image: {name}' if name else f'Image, figure {n}')
        return (f'<span class="rw-mdfig" id="fig-{n}">'
                f'<span class="rw-stamp-box"><img class="rw-mdfig-img" src="rw-asset:{escape(key)}" '
                f'alt="{escape(described)}">{over}</span>'
                f'<span class="rw-caption"><span class="rw-figno">Figure {n}.</span>'
                f'{(" " + str(escape(alt_text))) if alt_text else ""}</span></span>')

    def __call__(self, text: str, mark: Optional[dict] = None, level: int = 1) -> Markup:
        """``level``: the heading the text prints under (1 a chapter, 2 a
        finding or a sub-heading, 0 none); author headings continue from it."""
        if not text or not text.strip():
            return Markup('')
        self.seq += 1
        # The placeholder characters are ours alone.
        text = text.replace(_SLOT_OPEN, '').replace(_SLOT_CLOSE, '')
        html = richtext.render(
            text, f'p{self.seq}',
            rewrite_images=lambda h: richtext.rewrite_markdown_image_srcs(h, self._resolve),
            image_src=self._allowed, xref=self.xref, log_name='paged report')
        # Sanitised: only allowlisted tags and attributes survive. Our figure
        # markup is built from escaped values and our own keys.
        html = relevel_headings(scope_header_cells(text_only_links(html)), level)
        html = _ASSET_IMG.sub(lambda m: self._figure(m, mark), html)
        return Markup(html)


def _field_text(rich_field) -> str:
    return (rich_field or {}).get('text') or ''


def _svg(s: Optional[str]) -> Optional[Markup]:
    """svg.py output: built from numbers and escaped labels only."""
    return Markup(s) if s else None


class BlockView:
    """What every block's ``build`` (``utils/reports/blocks/<kind>.py``)
    works with: the job's plain data plus the shared, order-dependent state
    (marks → classes, figure numbers, the contents, heading numbers,
    finding anchors). Blocks are built in document order, so numbering and
    anchors come out as they print."""

    def __init__(self, job: dict, assets: dict, *, probe: Optional[Callable] = None,
                 burn: Optional[Callable] = None):
        self.job = job
        self.ctx = ctx = job['context']
        self.paged = paged = job['paged']
        self.assets = assets
        self.marking = marking = paged.get('marking') or {}
        self.marks = _Marks()
        self.theme = theme = paged['theme']
        self.page_size = theme['page_size'] if theme['page_size'] in CONTENT_WIDTH_PT else 'letter'
        self.width_pt = CONTENT_WIDTH_PT[self.page_size]
        self.image_anchors = marking.get('image_anchors') or []
        self.table_anchors = marking.get('table_anchors') or []
        self.per_row = bool(marking.get('per_row'))
        self.stamp_images = bool(marking.get('stamp'))
        self.figures = _Figures(assets, self.marks, page_size=self.page_size, stamp_burn=self.stamp_images,
                                probe=probe, burn=burn)
        # Finding ref → its anchor in the document (the first detail block
        # that prints it), known before any block is built so a summary or a
        # mention can link forward.
        self.finding_anchor: dict = dict(paged.get('finding_anchors') or {})
        self.xrefs = _Xrefs(paged.get('xref') or {}, self.finding_anchor)
        self.show_filenames = bool(theme.get('show_filenames', True))
        self.rich = _Rich(job.get('markdown_images') or {}, assets, self.figures, self.image_anchors,
                          xref=self.xrefs,
                          names=(job.get('markdown_image_names') or {}) if self.show_filenames else {})
        self.show_graph = bool(theme.get('show_attack_graph', True))
        self.show_overview = bool(theme.get('show_risk_overview', True))
        self.tokens = paged['tokens']
        self.structural = self.marks(ctx['marking']['structural_mark'], ctx['marking'].get('structural_mark_color', ''))
        dm = paged.get('default_mark') or {}
        self.default_mark = self.marks(dm.get('token', ''), dm.get('color', ''))
        self.agg_above, self.agg_below = strips(self.default_mark, self.table_anchors, caption_as=('BOTTOM', 'RIGHT'))
        chain = paged.get('chain')
        self.chain_t = ((chain['vault_nodes'], chain['edges'], {tuple(p) for p in chain['dupes']})
                        if chain else None)
        # Level → rank, to pick a table's mark (the highest of its rows).
        self.ranks = paged.get('mark_ranks') or {}
        # A preview prints only the first few records of a long block.
        self.limit = paged.get('limit_items')
        # Things a block left out that the author should know (a generated
        # report's warning; never printed).
        self.notes: list[str] = []
        self.contents: list = []
        self._heading_no = 0
        self._number_all = bool((paged.get('layout') or {}).get('number_headings'))
        self._anchors_used: set = set()

    # ── shared helpers ──────────────────────────────────────────────────

    def mark_of(self, item: dict, prefix: str = '') -> dict:
        return self.marks(item.get(prefix + 'mark', ''), item.get(prefix + 'mark_color', ''))

    def heading(self, b: dict, *, level: int = 1, listed: bool = True) -> dict:
        """The block's heading: id, title (numbered when asked), mark,
        bookmark text, and whether it prints. A printed heading is listed in
        the contents."""
        hmark = self.marks(b.get('heading_mark', ''), b.get('heading_mark_color', ''))
        opts = b.get('options') or {}
        title = b.get('title') or ''
        show = bool(opts.get('show_title', True)) and bool(title)
        if show and (opts.get('numbered') or (self._number_all and b['kind'] not in ('cover', 'contents'))):
            self._heading_no += 1
            title = f'{self._heading_no}. {title}'
        if show and listed:
            self.contents.append({'href': f"#{b['id']}", 'level': level, 'ref': '', 'mark': hmark, 'title': title})
        return {'id': b['id'], 'title': title, 'mark': hmark, 'show_title': show,
                'bm': f"{hmark['token']} {title}".strip()}

    def title_level(self, b: dict) -> int:
        """The heading level text directly under the block's title prints
        under: 1 when the block prints its title, else 0."""
        opts = b.get('options') or {}
        return 1 if (bool(opts.get('show_title', True)) and bool(b.get('title') or '')) else 0

    def frame(self, b: dict, template: str, **extra) -> dict:
        """The block dict a template gets: kind (template name), heading,
        page break and landscape classes, plus ``extra``."""
        opts = b.get('options') or {}
        return {'kind': template, **self.heading(b), 'page_break': bool(b.get('page_break')),
                'landscape': bool(opts.get('landscape')), **extra}

    def table_mark(self, items: list) -> tuple:
        """(mark, strips above, strips below) for a table of ``items``: the
        highest-ranked row mark, carrying its suffix."""
        best, best_rank = None, -1
        for it in items:
            if not it.get('mark'):
                continue
            r = self.ranks.get(it.get('mark_level') or '', 0)
            if r > best_rank:
                best, best_rank = it, r
        m = self.marks(best['mark'], best.get('mark_color', '')) if best else self.marks('', '')
        return (m,) + strips(m, self.table_anchors, caption_as=('BOTTOM', 'RIGHT'))

    def findings_for(self, opts: dict) -> list:
        """The document's findings this block's own filters admit."""
        from utils.reports.blocks.filters import admits
        return [f for f in self.ctx['findings'] if admits(opts, f['severity'], f['status_group'])]

    def anchor_for(self, ref: str) -> str:
        """A unique anchor for a finding printed in detail: its ref the
        first time, ``ref-2`` ... after."""
        n, anchor = 1, ref
        while anchor in self._anchors_used:
            n += 1
            anchor = f'{ref}-{n}'
        self._anchors_used.add(anchor)
        return anchor

    def severity_rows(self, findings: list) -> list:
        counts = {s: 0 for s in _SEVERITIES}
        for f in findings:
            counts[f['severity'] if f['severity'] in counts else 'INFO'] += 1
        labels = {r['severity']: r for r in self.ctx['counts']['severity_rows']}
        return [{**labels.get(s, {'severity': s, 'label': s.title()}), 'count': counts[s]} for s in _SEVERITIES]

    def limited(self, items: list) -> list:
        return items[: self.limit] if self.limit else items


# The theme logo's text alternative. RedWire records no organisation name,
# so it says whose logo it is rather than naming it.
LOGO_ALT = "Issuer's logo"

# Blocks a letter leaves out: its letterhead takes the cover's place, and a
# letter has no contents.
LETTER_SKIPS = ('cover', 'contents')


def build_view(job: dict, assets: dict, dropped: Optional[dict] = None, *,
               probe: Optional[Callable] = None, burn: Optional[Callable] = None) -> dict:
    """The template context. ``assets`` are the checked files (key → path);
    a staged image that failed its check is in ``dropped``. ``probe`` and
    ``burn``: see ``_Figures``. Each block in ``job['paged']['blocks']`` is
    built by its kind's module (``utils/reports/blocks``), in order."""
    from utils.reports import blocks as _blocks

    v = BlockView(job, assets, probe=probe, burn=burn)
    ctx, paged = v.ctx, v.paged
    # A letter (layout setting kind: letter) has a letterhead on its first
    # page instead of a cover, and no contents: those blocks don't print.
    letter = (paged.get('layout') or {}).get('kind') == 'letter'
    out: list = []
    for b in paged['blocks']:
        block = _blocks.get(b['kind'])
        if block is None or (letter and b['kind'] in LETTER_SKIPS):
            continue
        built = block.build(v, b)
        if built:
            out.append(built)

    marking = v.marking
    legend = [{'name': lg['name'], 'cls': f"rw-lg-{lg['index']}"} for lg in marking.get('legend', [])]
    tokens = {**v.tokens, **v.marks.tokens()}
    # Every text the document prints, to decide whether the CJK face is needed.
    from utils.reports.font_catalog import font_face_css, needs_cjk
    cjk = needs_cjk(json.dumps(ctx, ensure_ascii=False), json.dumps(paged, ensure_ascii=False))
    families = {STAMP_FAMILY} if v.figures.n else set()
    for name in ('rw-font-body', 'rw-font-head', 'rw-font-mono'):
        val = tokens.get(name, '')
        if style.valid(name, val):
            families.update(re.findall(r"'(RW [A-Za-z ]+)'", val))
    css = {
        'fonts': Markup(font_face_css(sorted(families), cjk=cjk)),
        'tokens': Markup(style.token_css(tokens)),
        'rules': Markup(style.indexed_rules(len(v.marks.colours), len(legend))),
    }
    cover = dict(paged['cover'])
    cover.update(logo='logo' in assets, legend=legend if marking.get('show_legend') else [],
                 distribution=marking.get('distribution', ''))
    theme = v.theme
    return {
        'lang': paged.get('lang', 'en'), 'meta': paged['meta'], 'banner': paged.get('banner'),
        'draft': bool(job.get('draft')), 'zones': theme['zones'], 'theme': theme, 'cover': cover,
        'header_logo': 'logo' in assets, 'letter': letter,
        # The theme logo's text alternative (cover, letterhead, running head).
        'logo_alt': LOGO_ALT,
        # Not in a block preview (one block, not the letter's first page).
        'letterhead': letter and not v.limit,
        'structural_mark': v.structural, 'per_row': v.per_row,
        'contents': v.contents, 'blocks': out, 'css': css,
        'figures': v.figures.n, 'stamped': v.figures.stamped,
        # Figure mentions' numbers, put in by worker.build_html once the
        # whole document is built.
        'fill_xrefs': lambda html: v.xrefs.fill(html, v.figures.by_key),
        'dropped': sorted((dropped or {}).keys()),
        'notes': v.notes,
    }
