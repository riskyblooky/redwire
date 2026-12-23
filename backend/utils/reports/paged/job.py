"""Build a paged render job in the web worker.

The job is plain data (dicts, lists, strings, numbers): the serialised
report context Word templates get (``word/context.py::serialize_report``),
plus what only the paged engine needs (banner and legend colours, mark
anchors, the theme's page options and header / footer zones, the colour
tokens), plus the table of staged image files. It is pickled into the
render process, which has no database or object store.

Theme colours come through ``css_tokens(theme)``: the seam where the new
look's token derivation (``utils/reports/tokens.py``, being built in
parallel) plugs in. Until that module exists, ``legacy_tokens`` returns
today's colours from the theme row.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from utils.reports.common import _DEFAULTS, _SEV_COLORS, _SEV_THEME_KEY, _t
from utils.reports.content import ReportDocument
from utils.reports.paged import assets as _assets

logger = logging.getLogger(__name__)

_HEX6 = re.compile(r'#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})')


def hex6(color, fallback: str) -> str:
    """``#RRGGBB`` from a stored colour ('#abc' expanded), else ``fallback``."""
    m = _HEX6.fullmatch(str(color or '').strip())
    if not m:
        return fallback
    v = m.group(1)
    if len(v) == 3:
        v = ''.join(c * 2 for c in v)
    return '#' + v.upper()


def legacy_tokens(theme) -> dict[str, str]:
    """Today's theme colours and font, as paged-engine tokens."""
    from utils.reports.font_catalog import css_stack, font_pair, pair_for_legacy
    pair = font_pair(pair_for_legacy(_t(theme, 'font_family')))
    sev = {s: hex6(_t(theme, k), _SEV_COLORS[s]) for s, k in _SEV_THEME_KEY.items()}
    try:
        size = float(_t(theme, 'font_size_body') or 10)
    except (TypeError, ValueError):
        size = 10.0
    size = min(12.0, max(8.0, size)) * 0.92
    d = _DEFAULTS
    return {
        'rw-brand': hex6(_t(theme, 'primary_color'), d['primary_color']),
        'rw-on-brand': '#FFFFFF',
        'rw-brand-text': hex6(_t(theme, 'primary_color'), d['primary_color']),
        'rw-ink': hex6(_t(theme, 'header_text_color'), d['header_text_color']),
        'rw-body': hex6(_t(theme, 'body_text_color'), d['body_text_color']),
        'rw-mute': hex6(_t(theme, 'muted_text_color'), d['muted_text_color']),
        'rw-rule': hex6(_t(theme, 'table_grid_color'), d['table_grid_color']),
        'rw-wash': hex6(_t(theme, 'table_alt_row_bg'), d['table_alt_row_bg']),
        'rw-zebra': hex6(_t(theme, 'table_alt_row_bg'), d['table_alt_row_bg']),
        'rw-table-head-bg': hex6(_t(theme, 'table_header_bg'), d['table_header_bg']),
        'rw-table-head-fg': hex6(_t(theme, 'table_header_text'), d['table_header_text']),
        'rw-cover-bg': hex6(_t(theme, 'cover_bg_color'), d['cover_bg_color']),
        'rw-cover-fg': '#FFFFFF',
        'rw-cover-mute': '#CBD5E1',
        'rw-cover-accent': hex6(_t(theme, 'primary_color'), d['primary_color']),
        'rw-critical': sev['CRITICAL'], 'rw-high': sev['HIGH'], 'rw-medium': sev['MEDIUM'],
        'rw-low': sev['LOW'], 'rw-info': sev['INFO'], 'rw-on-severity': '#FFFFFF',
        'rw-font-body': css_stack(pair.body, cjk=True),
        'rw-font-head': css_stack(pair.heading, cjk=True),
        'rw-font-mono': css_stack(pair.mono, cjk=True),
        'rw-size': f'{size:.1f}pt',
        'rw-leading': '1.45',
        'rw-space': '1',
    }


def css_tokens(theme) -> dict[str, str]:
    """The theme's tokens. ``utils.reports.tokens.css_tokens`` when that
    module exists (the new look), else today's colours. Either way the
    result only reaches CSS through ``style.token_css``'s whitelist."""
    base = legacy_tokens(theme)
    try:
        from utils.reports.tokens import css_tokens as derived  # type: ignore[attr-defined]
    except ImportError:
        return base
    try:
        new = derived(theme) or {}
    except Exception:
        logger.warning('paged report: theme token derivation failed; using the theme colours', exc_info=True)
        return base
    return {**base, **{str(k).lstrip('-'): v for k, v in dict(new).items()}}


def cover_style_of(theme) -> str:
    """The theme's cover style (dark / light / band / image), resolved by
    ``tokens.py`` so a legacy row maps the same way its colours do."""
    try:
        from utils.reports.tokens import COVER_STYLES, DEFAULT_COVER_STYLE, theme_token_set
        style = theme_token_set(theme).choices.get('cover_style')
        return style if style in COVER_STYLES else DEFAULT_COVER_STYLE
    except Exception:
        logger.warning('paged report: cover style could not be resolved', exc_info=True)
        return 'dark'


def _zones(theme, doc: ReportDocument) -> dict:
    """The six header / footer zone texts, worked out as the old ReportLab
    engine did. Plain text: it reaches
    the page through HTML attributes and ``string-set``, never CSS text."""
    h_left = _t(theme, 'header_left') or _t(theme, 'header_text') or doc.engagement_name
    ver = f'v{doc.version}' if doc.version[:1].isdigit() else doc.version
    h_right = _t(theme, 'header_right') or ' · '.join(p for p in (doc.reference, ver) if p)
    # With marking on, the classification lives in the banner: the legacy
    # footer_text ("CONFIDENTIAL") would be a second, conflicting marking.
    legacy_footer = None if (doc.marking and doc.banner) else _t(theme, 'footer_text')
    # Report variables in a zone ({{ report.ref }}, {{ engagement.name }})
    # are filled in as plain text (utils/reports/variables.py).
    z = doc.resolve_plain
    return {
        'hl': z(str(h_left or '')), 'hc': z(str(_t(theme, 'header_center') or '')), 'hr': z(str(h_right or '')),
        'fl': z(str(_t(theme, 'footer_left') or legacy_footer or '')),
        'fc': z(str(_t(theme, 'footer_center') or '')), 'fr': z(str(_t(theme, 'footer_right') or '')),
    }


# What a block printed with an empty title used to be called (the old
# engines' fallback for the four old kinds).
_FALLBACK_TITLE = {'text': 'Text', 'findings_summary': 'Findings', 'finding_details': 'Findings',
                   'test_cases': 'Testcases', 'cleanup': 'Cleanup Artifacts'}


def block_jobs(doc: ReportDocument, ctx: dict, limit: Optional[int] = None,
               prepare_only: Optional[set] = None) -> tuple[list, dict]:
    """The layout's blocks as plain dicts for the render process, and
    each finding's anchor (the first finding details block that prints it),
    so a summary earlier in the document can link forward. ``prepare_only``:
    the block indexes (into ``doc.blocks``) whose data is worked out; the
    others get none (the HTML and Word reports build only some blocks)."""
    from utils.reports import blocks as _blocks
    from utils.reports.blocks.filters import admits
    from utils.reports.word.context import _mark_color
    out, anchors = [], {}
    for i, item in enumerate(doc.blocks, 1):
        block = _blocks.get(item.kind)
        if block is None:
            continue
        try:
            data = block.prepare(doc, item.spec) if prepare_only is None or i - 1 in prepare_only else {}
        except Exception:
            logger.warning('paged report: block %s could not prepare its data', item.kind, exc_info=True)
            data = {}
        out.append({
            'kind': item.kind, 'id': f'blk-{i}',
            'title': item.title or _FALLBACK_TITLE.get(item.kind, block.label),
            'options': dict(item.options), 'page_break': bool(item.page_break_before),
            'content': item.content or '',
            'heading_mark': item.heading_mark.token, 'heading_mark_color': _mark_color(item.heading_mark),
            'mark': item.mark.token, 'mark_color': _mark_color(item.mark),
            'data': data,
        })
        if item.kind == 'finding_details':
            admitted = [f for f in ctx['findings'] if admits(item.options, f['severity'], f['status_group'])]
            for f in (admitted[:limit] if limit else admitted):
                anchors.setdefault(f['ref'], f['ref'])
    return out, anchors


def _findings_with_evidence_shown(doc: ReportDocument, limit) -> list:
    """The findings whose evidence the render may print: all of them, or
    with a ``limit`` (a block preview prints the first few findings of each
    details block) only those, so a preview fetches no image it won't show."""
    if not limit:
        return list(doc.findings)
    from utils.reports.blocks.filters import admits
    keep: dict = {}
    for b in doc.blocks:
        if b.kind != 'finding_details':
            continue
        shown = [f for f in doc.findings if admits(b.options, f.severity, f.status_group)][:limit]
        keep.update((f.id, f) for f in shown)
    return [f for f in doc.findings if f.id in keep]


def build_job(gen, directory: Optional[str], prepare_only: Optional[set] = None) -> dict:
    """The render job for ``gen`` (a ``PagedReportGenerator``), staging its
    images into ``directory`` (the job's private temp dir). With no
    ``directory`` nothing is fetched or staged: the job's data only, for the
    HTML and Word reports, which build some blocks' view models from it
    (``utils/reports/portable.py``; ``prepare_only``: see ``block_jobs``)."""
    from utils.reports.word.context import markdown_image_ids, serialize_report
    from utils.timeutil import utcnow
    from version import VERSION

    doc: ReportDocument = gen.doc
    theme = gen.theme

    # Evidence images: keys are ours (ev-1, ev-2 ...), never database ids.
    # Only findings the layout's blocks admit are in doc.findings, carrying
    # evidence only when a finding details block prints it; test cases carry
    # theirs only when a test cases block prints it.
    ev_items, ev_keys = [], {}
    limit = getattr(gen, 'limit_items', None)
    owners = (_findings_with_evidence_shown(doc, limit) if doc.findings else []) + \
        (doc.testcases[:limit] if limit else list(doc.testcases))
    for owner in owners:
        for e in owner.evidence:
            if e.is_image and e.storage_key and e.id not in ev_keys:
                key = f'ev-{len(ev_keys) + 1}'
                ev_keys[e.id] = key
                ev_items.append((key, e.storage_key))
    ctx = serialize_report(doc, theme=theme, layout_name=getattr(gen, 'layout_name', '') or '',
                           finding_statuses=gen.finding_statuses, evidence_image_keys=ev_keys)
    md_items, md_map, md_names = [], {}, {}
    for image_id in sorted(markdown_image_ids(ctx)):
        info = gen.markdown_image_map.get(image_id)
        if info and (info.get('content_type') or '').startswith('image/'):
            key = f'md-{len(md_map) + 1}'
            md_map[image_id] = key
            md_items.append((key, info.get('storage_key')))
            # The uploaded file's name: an image's text alternative when the
            # author gave none (view._Rich).
            if info.get('filename'):
                md_names[key] = str(info['filename'])[:255]
    if directory is None:
        staged, missing = {}, []
    else:
        staged, missing = _assets.stage(gen.storage, ev_items + md_items, directory)

    show_cover = bool(_t(theme, 'show_cover_page'))
    # The logo prints on the cover and in the running header.
    logo = _assets.stage_logo(_t(theme, 'logo_base64'), directory) if directory is not None else None
    if logo:
        staged['logo'] = logo
    # Cover style (theme v2, section 8.1); the picture only for 'image'.
    cover_style = cover_style_of(theme)
    if show_cover and cover_style == 'image' and directory is not None:
        import os as _os
        sub = _os.path.join(directory, 'cover')
        _os.makedirs(sub, mode=0o700, exist_ok=True)
        photo = _assets.stage_logo(_t(theme, 'cover_background_base64'), sub)
        if photo:
            staged['cover-bg'] = photo

    m = doc.marking
    tokens = css_tokens(theme)
    banner = None
    if doc.banner:
        banner = {'text': doc.banner.text, 'tlp': bool(m and m.is_tlp)}
        tokens['rw-banner-bg'] = hex6(doc.banner.bg, '#1E293B')
        tokens['rw-banner-fg'] = hex6(doc.banner.fg, '#FFFFFF')
    marking = None
    if m is not None:
        legend = []
        for i, (abbr, full, bg, fg) in enumerate(m.legend_entries()):
            legend.append({'name': full or abbr, 'index': i})
            tokens[f'rw-legend-{i}-bg'] = hex6(bg, '#1E293B')
            tokens[f'rw-legend-{i}-fg'] = hex6(fg, '#FFFFFF')
        marking = {
            'legend': legend, 'show_legend': bool(m.show_legend and doc.banner),
            'distribution': str(m.distribution_statement or '') if doc.banner else '',
            'image_anchors': [str(a) for a in m.image_anchors],
            'table_anchors': [str(a) for a in m.table_anchors],
            'per_row': bool(m.per_row), 'stamp': bool(m.stamp_images),
        }

    title = f'{doc.engagement_name} — {doc.title}' if doc.engagement_name else doc.title
    if doc.banner:
        title = f'{doc.banner.text} — {title}'
    eng = doc.engagement
    eng_type = getattr(getattr(eng, 'engagement_type', None), 'value', getattr(eng, 'engagement_type', None))
    cover_label = None if (m and doc.banner) else str(_t(theme, 'footer_text') or 'CONFIDENTIAL').upper()
    try:
        logo_scale = int(_t(theme, 'logo_scale') or 100)
    except (TypeError, ValueError):
        logo_scale = 100

    # Operator-authored attack-chain edges, resolved to the refs the graphs
    # use (test cases and findings by ref; vault items as vault_item-<id>).
    chain = None
    if doc.findings and gen.chain_edges:
        from utils.reports.common import _resolve_chain_edges
        vault_nodes, resolved, dupes = _resolve_chain_edges(
            gen.chain_edges, {t.id: t.ref for t in doc.testcases}, {f.id: f.ref for f in doc.findings},
            gen.chain_vault_items)
        if resolved:
            chain = {'vault_nodes': [{'id': str(v['id']), 'label': str(v.get('label') or '')}
                                     for v in sorted(vault_nodes, key=lambda v: v['id'])],
                     'edges': [{'s': e['s'], 't': e['t']} for e in resolved],
                     'dupes': sorted([list(p) for p in dupes])}

    def _flag(key: str) -> bool:
        """A theme switch that is on unless explicitly off."""
        return _t(theme, key) is not False

    blocks, anchors = block_jobs(doc, ctx, limit=getattr(gen, 'limit_items', None), prepare_only=prepare_only)

    paged = {
        'lang': 'en',
        'meta': {
            'title': title, 'author': gen.author or 'RedWire',
            'subject': f'{doc.title} for {doc.client}' if doc.client else doc.title,
            'creator': f'RedWire {VERSION}',
            'keywords': ', '.join(p for p in (doc.reference, f'Version {doc.version}' if doc.version else '') if p),
        },
        'banner': banner,
        'marking': marking,
        # Level → rank, so a block can pick its table's mark (the highest of
        # the rows it prints).
        'mark_ranks': {str(abbr): int(m._rank(abbr)) for abbr, _f, _b, _g in m.legend_entries()} if m else {},
        'blocks': blocks,
        'finding_anchors': anchors,
        # What finding and figure mentions point at (view._Xrefs): finding id
        # → its reference, evidence id → its staged image key and its label
        # where it is not printed. Ids stay in the job; the PDF gets anchors.
        'xref': {
            'findings': dict(doc.targets.findings) if doc.targets else {},
            'figures': {eid: {'key': {str(k).lower(): v for k, v in ev_keys.items()}.get(eid), 'label': label}
                        for eid, label in (doc.targets.figures.items() if doc.targets else ())},
        },
        'layout': {'number_headings': bool((doc.layout_settings or {}).get('number_headings')),
                   # A letter (settings.kind): no cover, no contents, a
                   # letterhead on the first page (view.build_view).
                   'kind': 'letter' if (doc.layout_settings or {}).get('kind') == 'letter' else 'report'},
        'limit_items': getattr(gen, 'limit_items', None),
        'theme': {
            'page_size': 'a4' if str(_t(theme, 'page_size') or '').lower() == 'a4' else 'letter',
            'show_cover': show_cover,
            'show_page_numbers': bool(_t(theme, 'show_page_numbers')),
            'x_of_y': bool(_t(theme, 'show_page_x_of_y')),
            'show_filenames': _flag('show_evidence_filenames'),
            'show_risk_overview': _flag('show_risk_overview'),
            'show_attack_graph': _flag('show_attack_graph'),
            'show_severity_bar': _flag('show_finding_severity_bar'),
            'zones': _zones(theme, doc),
            'logo_scale': max(25, min(300, logo_scale)),
        },
        'cover': {
            'title': doc.title, 'subtitle': doc.subtitle,
            'engagement': doc.engagement_name, 'client': doc.client,
            'type': str(eng_type or '').replace('_', ' ').upper(),
            'reference': doc.reference, 'version': doc.version,
            # A draft says so on the cover too (a final prints nothing).
            'status': 'Draft' if getattr(doc, 'status', 'FINAL') == 'DRAFT' else '',
            'date': utcnow().strftime('%B %d, %Y'), 'label': cover_label,
            'style': cover_style, 'background': 'cover-bg' in staged,
        },
        'tokens': tokens,
        'chain': chain,
        'default_mark': {'token': ctx['marking']['default_mark'],
                         'color': ctx['marking'].get('default_mark_color', '')},
    }
    return {
        'context': ctx, 'paged': paged, 'assets': staged, 'missing': missing,
        'markdown_images': md_map, 'markdown_image_names': md_names, 'draft': bool(gen.draft),
    }
