"""Interactive HTML report generator (single self-contained file)."""
import base64
import uuid
import io
import logging
import os
import re

from utils.reports.common import _DEFAULTS, _SEV_THEME_KEY, _resolve_chain_edges, _t
from utils.reports.content import _score_label, _title_case, build_report_document
from utils.reports.html_sanitize import sanitise_html
from utils.reports.report_signing import sha256_hex, sign_html, signing_key_id
from utils.status_roles import DEFAULT_FINDING_STATUSES, cleanup_report_group
from utils.timeutil import utcnow

logger = logging.getLogger(__name__)

_IMAGE_MIME_RE = re.compile(r'^image/(?:png|jpe?g|gif|webp|bmp)$', re.I)
_HEX_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{3,8}$')

# Evidence embedded into one HTML file, in bytes. Images past the budget are
# listed by name instead of embedded (the ZIP export has the same policy knob).
HTML_REPORT_MAX_EMBED_BYTES = int(os.getenv('HTML_REPORT_MAX_EMBED_BYTES', str(50 * 1024 * 1024)))

_SEV_KEYS = ('critical', 'high', 'medium', 'low', 'info')

# Evidence thumbnails: an image larger than this (either side, in px, or in
# bytes) also gets a small WebP copy for the gallery and finding tiles; the
# lightbox and print use the full image, embedded once.
THUMB_PX = 640
THUMB_MIN_BYTES = 120 * 1024


def _thumbnail(raw: bytes):
    """A WebP thumbnail of an image, or None when the image is already small
    or can't be read (then the full image is shown in the tile, as before)."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if max(im.size) <= THUMB_PX and len(raw) <= THUMB_MIN_BYTES:
                return None
            im.thumbnail((THUMB_PX, THUMB_PX))
            if im.mode not in ('RGB', 'RGBA'):
                im = im.convert('RGBA' if 'transparency' in im.info or im.mode in ('LA', 'PA') else 'RGB')
            out = io.BytesIO()
            im.save(out, 'WEBP', quality=78, method=4)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.warning('HTML report: no thumbnail for an evidence image (%s); the tile shows the full image', exc)
        return None
    data = out.getvalue()
    return data if len(data) < len(raw) else None


def _color(value):
    """A colour safe to put in a style attribute, or None."""
    return value if isinstance(value, str) and _HEX_COLOR_RE.match(value) else None


def _mk(mark):
    """A portion mark for the payload: token + its level colour, and the
    level itself ('lv') for the viewer's "at or below" filter."""
    out = {'mark': mark.token, 'mc': _color(mark.color) if mark.token else None}
    if mark.level:
        out['lv'] = mark.level
    return out


# ═══════════════════════════════════════════════════════════════════
# Markdown → HTML (author content)
# ═══════════════════════════════════════════════════════════════════

def _gfm_extras():
    """Strikethrough (~~x~~) and task-list items ([ ] / [x]) as the app's
    GitHub-flavoured editor renders them."""
    from markdown.extensions import Extension
    from markdown.inlinepatterns import SimpleTagInlineProcessor
    from markdown.treeprocessors import Treeprocessor

    class _Tasks(Treeprocessor):
        def run(self, root):
            for li in root.iter('li'):
                holder = li[0] if len(li) and li[0].tag == 'p' and not (li.text or '').strip() else li
                m = re.match(r'\s*\[([ xX])\]\s+', holder.text or '')
                if m:
                    box = '☑ ' if m.group(1) in 'xX' else '☐ '
                    holder.text = box + holder.text[m.end():]

    class _Ext(Extension):
        def extendMarkdown(self, md):
            md.inlinePatterns.register(SimpleTagInlineProcessor(r'()~~(.+?)~~', 'del'), 'gfm_del', 40)
            md.treeprocessors.register(_Tasks(md), 'gfm_tasks', 5)

    return _Ext()


def _markdown_without_raw_html(text: str, footnote_prefix: str = '') -> str:
    """Render markdown with raw HTML switched off: Python-Markdown's HTML
    block preprocessor and inline-HTML pattern are removed, so author
    content can't inject <script> / <img onerror=…> (any "<…>" is output
    as escaped text) while all markdown syntax still works. Escaping the
    source first instead (the previous approach) double-escaped code
    ("&lt;" shown literally) and turned "> quote" into "&gt; quote".
    The caller then rebuilds the output through the allowlist sanitiser.

    ``extra`` is spelled out without ``attr_list`` / ``md_in_html``:
    attr_list lets an author attach any attribute (``{: onerror=… }``) to
    the element it follows. ``footnote_prefix`` keeps footnote ids unique
    when many fields share one page."""
    import markdown as _markdown
    sep = f'-{footnote_prefix}-' if footnote_prefix else ':'
    md = _markdown.Markdown(
        extensions=['tables', 'fenced_code', 'footnotes', 'def_list', 'abbr', 'sane_lists', 'nl2br',
                    _gfm_extras()],
        extension_configs={'footnotes': {'SEPARATOR': sep}})
    md.preprocessors.deregister('html_block')
    md.inlinePatterns.deregister('html')
    return md.convert(text)


def _logo_data_uri(raw):
    """The theme logo as a data: URI of a known raster type, or None."""
    if not raw:
        return None
    try:
        data = base64.b64decode(raw.split(',', 1)[1] if ',' in raw else raw, validate=False)
    except (ValueError, TypeError):   # binascii.Error is a ValueError
        logger.warning('HTML report: theme logo is not valid base64; header uses the default')
        return None
    for magic, mime in ((b'\x89PNG', 'image/png'), (b'\xff\xd8', 'image/jpeg'),
                        (b'GIF8', 'image/gif'), (b'RIFF', 'image/webp')):
        if data.startswith(magic):
            return f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')
    return None


def _chain_in_order(edges):
    """Chain edges in causal order: an edge comes after every edge leading
    into its source (Kahn layering; stable within a layer; cycles keep their
    original order at the end)."""
    nodes = {e['s'] for e in edges} | {e['t'] for e in edges}
    indeg = {n: 0 for n in nodes}
    for e in edges:
        indeg[e['t']] += 1
    layer, frontier, seen = {}, [n for n in nodes if indeg[n] == 0], 0
    while frontier:
        nxt = []
        for n in frontier:
            layer[n] = seen
            for e in edges:
                if e['s'] == n:
                    indeg[e['t']] -= 1
                    if indeg[e['t']] == 0:
                        nxt.append(e['t'])
        frontier, seen = nxt, seen + 1
    big = seen + 1
    return sorted(edges, key=lambda e: layer.get(e['s'], big))


# ═══════════════════════════════════════════════════════════════════
# HTML Report Generator — self-contained, styled, marking-aware
# ═══════════════════════════════════════════════════════════════════

class HTMLReportGenerator:
    """Produces a single self-contained, interactive HTML document (inline
    CSS and script, images as data: URIs). Content follows the report layout
    (only the sections it lists, in its order, under its titles), colours and
    logo follow the theme, and the marking profile drives the banner, portion
    marks and legend."""

    def __init__(self, engagement, sections, findings, testcases,
                 cleanup_artifacts=None, theme=None, storage=None,
                 markdown_image_map=None, marking_profile=None,
                 finding_custom_fields=None, chain_edges=None,
                 chain_vault_items=None, finding_statuses=None, detection_results=None,
                 layout_name=None):
        self.engagement = engagement
        self.theme = theme
        self.layout_name = layout_name
        self.marking_profile = marking_profile
        self.storage = storage
        self.finding_statuses = finding_statuses or DEFAULT_FINDING_STATUSES
        self.doc = build_report_document(
            engagement, sections, findings, testcases, cleanup_artifacts,
            theme=theme, marking_profile=marking_profile,
            finding_custom_fields=finding_custom_fields,
            default_title=_DEFAULTS['cover_title'],
            finding_statuses=finding_statuses, detection_results=detection_results)
        # Operator-authored attack-chain edges (ChainLink) + touched vault
        # items. Empty → payload's `chain` is [] and the interactive graph
        # renders exactly as before.
        self.chain_edges = chain_edges or []
        self.chain_vault_items = chain_vault_items or {}
        self.markdown_image_map = markdown_image_map or {}
        self.marking = self.doc.marking
        self._uri_cache = {}
        self._embedded = 0
        self._md_seq = 0
        # Set by generate(): the file's SHA-256 and its embedded manifest.
        self.file_sha256 = None
        self.manifest = None

    # A draft copy: the viewer shows a draft banner (and a print watermark).
    draft = False

    def _theme_set(self, key):
        """A theme value the theme itself sets (not the PDF default)."""
        return getattr(self.theme, key, None) if self.theme is not None else None

    # ── images ────────────────────────────────────────────────────
    def _data_uri(self, storage_key, content_type=None, thumb=False):
        """The image as a data: URI (cached per key, within the embed budget).
        With ``thumb``, also makes its thumbnail; see ``_thumb_uri``."""
        if not self.storage or not storage_key:
            return None
        cache = self.__dict__.setdefault('_uri_cache', {})
        if storage_key in cache:
            return cache[storage_key]
        try:
            buf = io.BytesIO()
            self.storage.s3.download_fileobj(self.storage.bucket_name, storage_key, buf)
            raw = buf.getvalue()
            used = self.__dict__.get('_embedded', 0)
            if used + len(raw) > HTML_REPORT_MAX_EMBED_BYTES:
                logger.warning('HTML: %r not embedded, over the %d-byte budget',
                             storage_key, HTML_REPORT_MAX_EMBED_BYTES)
                cache[storage_key] = None
                return None
            self._embedded = used + len(raw)
            self.__dict__.setdefault('_digests', {})[storage_key] = (sha256_hex(raw), len(raw))
            b64 = base64.b64encode(raw).decode('ascii')
            # The URI is placed in a src attribute by the template; a stored
            # mime is not trusted to be a bare image type.
            mime = content_type if _IMAGE_MIME_RE.match(content_type or '') else 'image/png'
            uri = f'data:{mime};base64,{b64}'
            if thumb:
                small = _thumbnail(raw)
                if small and self._embedded + len(small) <= HTML_REPORT_MAX_EMBED_BYTES:
                    self._embedded += len(small)
                    self.__dict__.setdefault('_thumbs', {})[storage_key] = (
                        'data:image/webp;base64,' + base64.b64encode(small).decode('ascii'))
        except Exception as exc:
            logger.warning(f'HTML: could not embed image {storage_key!r}: {exc}')
            uri = None
        cache[storage_key] = uri
        return uri

    def _rewrite_inline_images(self, html_text):
        """Replace /markdown-images/<id> srcs with embedded data URIs."""
        if not self.markdown_image_map:
            return html_text

        def _repl(m):
            src = m.group(1)
            mm = re.search(r'/markdown-images/([^/?#"\']+)', src) or re.search(r'([0-9a-fA-F-]{16,})', src)
            if not mm:
                return m.group(0)
            image_id = mm.group(1).rsplit('.', 1)[0]
            info = self.markdown_image_map.get(image_id)
            if not info:
                return m.group(0)
            uri = self._data_uri(info.get('storage_key'), info.get('content_type'))
            return f'src="{uri}"' if uri else m.group(0)

        return re.sub(r'src="([^"]+)"', _repl, html_text)

    def _md(self, text):
        if not text:
            return ''
        self._md_seq = getattr(self, '_md_seq', 0) + 1
        try:
            html = _markdown_without_raw_html(str(text), str(self._md_seq))
        except Exception:
            logger.warning("HTML report: markdown render failed, using escaped text", exc_info=True)
            import html as _html
            html = '<p>' + _html.escape(str(text)).replace('\n', '<br/>') + '</p>'
        # Embed our own markdown images first, then rebuild from the
        # allowlist: unsafe link schemes lose their href, and any image still
        # pointing off-file (a remote host) is replaced by a text note.
        return sanitise_html(self._rewrite_inline_images(html))

    # ── interactive report: build data + inject into the app template ──
    def _build_report_data(self):
        doc = self.doc
        eng = self.engagement
        kinds = [s.kind for s in doc.sections]
        # The layout decides what the client receives: a kind the layout
        # doesn't list contributes nothing — not even to counts or charts.
        f_items = doc.findings if 'FINDINGS' in kinds else []
        t_items = doc.testcases if 'TESTCASES' in kinds else []
        c_items = doc.cleanup if 'CLEANUP_ARTIFACTS' in kinds else []
        show_files = _t(self.theme, 'show_evidence_filenames') is not False

        findings = []
        for f in f_items:
            ev = []
            for e in f.evidence:
                # 'cap' is raw text: the template escapes it (escaping here as
                # well showed "&amp;" in captions).
                item = {'cap': e.description or e.filename, **_mk(e.mark)}
                if show_files and e.filename and e.description:
                    item['fn'] = e.filename
                uri = self._data_uri(e.storage_key, e.mime, thumb=True) if e.is_image else None
                digest = self.__dict__.get('_digests', {}).get(e.storage_key) if uri else None
                if uri:
                    ev.append({**item, 'img': uri, 'sha': digest[0], 'sz': digest[1]})
                    th = self.__dict__.get('_thumbs', {}).get(e.storage_key)
                    if th:
                        ev[-1]['th'] = th
                else:
                    # Non-image evidence (or an image that couldn't be read
                    # or is over the size budget) is listed by name.
                    ev.append({**item, 'file': e.filename, 'mime': e.mime,
                               'sz': getattr(e.src, 'file_size', None)})
            src, si = f.src, f.score
            findings.append({
                'id': f.ref, 'uid': str(getattr(src, 'id', '') or ''),
                'sev': f.severity.lower(), 'status': f.status_group,
                # What the client reads (content.FindingItem.status_label):
                # "Open" while the team still works on it, never "Draft".
                'slabel': f.status_label,
                # 'cvss' stays numeric for sorting (nominal for categorical
                # models); 'num' says whether it is a real score to display.
                'cvss': (round(float(src.cvss_score), 1) if src.cvss_score is not None else 0),
                'num': si['numeric'], 'model': si['label'], 'outcome': si['outcome'] or '',
                'vec': src.cvss_vector or '—',
                'cat': f.category,
                **_mk(f.mark), 'title': f.title,
                'assets': [a.name for a in f.assets],
                'desc': self._md(src.description), 'impact': self._md(src.impact),
                'steps': self._md(src.steps_to_reproduce), 'tech': self._md(src.technical_details),
                'remed': self._md(src.mitigations),
                'refs_html': self._md(src.references) if src.references else '',
                'custom': [[label, value] for label, value in f.custom_fields],
                'ev': ev,
            })

        testcases = []
        for t in t_items:
            src = t.src
            testcases.append({
                'id': t.ref, 'num': t.number, 'label': t.title, 'status': t.status_label,
                'st': t.status, 'ex': bool(getattr(src, 'is_executed', None)),
                'cat': _title_case(t.category) if t.category else '', 'assets': t.assets,
                **_mk(t.mark), 'parent': t.parent_ref,
                'finds': [x.ref for x in t.findings if x.ref] if f_items else [],
                'desc': self._md(src.description), 'steps': self._md(src.steps),
                'expected': self._md(src.expected_result), 'actual': self._md(src.actual_result),
                'notes': self._md(src.notes),
            })
            if doc.shows_detection:
                testcases[-1].update(detect=t.detection, dout=t.detection_outcome)

        asset_map = {}
        for f in f_items:
            for a in f.assets:
                d = asset_map.setdefault(a.name, {'n': a.name, 'type': a.asset_type, 'sevs': {}})
                sev = f.severity.lower()
                d['sevs'][sev] = d['sevs'].get(sev, 0) + 1
        assets = list(asset_map.values())

        cleanup = []
        for ca in c_items:
            src = ca.src
            cleanup.append({
                't': ca.title, 'type': ca.artifact_type, 'sys': ca.location,
                'status': ca.status, 'group': cleanup_report_group(src.status), **_mk(ca.mark),
                'findings': list(ca.finding_refs) if f_items else [], 'assets': list(ca.assets),
                'note': self._md(getattr(src, 'description', None)),
                'notes': self._md(getattr(src, 'cleanup_notes', None)),
            })

        # Overview figures. The rating is the highest severity in the report;
        # a score is shown only for numeric models ("CVSS 3.1 up to 9.8"), as
        # in the PDF — a categorical model's cvss_score is a sort key.
        numeric = [f for f in f_items if f.score['score'] is not None]
        ts = doc.testcase_summary
        risk = {
            'rating': f_items[0].severity if f_items else None,
            'score': round(max(f.score['score'] for f in numeric), 1) if numeric else None,
            'model': _score_label([f.src for f in numeric]) if numeric else None,
            'n': len(f_items),
        }
        tc_stats = {'total': len(t_items), 'executed': ts['executed'], 'passed': ts['passed'],
                    'failed': ts['failed'], 'detected': ts['detected'], 'partial': ts['partial'],
                    'missed': ts['missed'], 'detection': doc.shows_detection} if t_items else None

        # Marking: banner colours, legend, and marks for page headings and
        # aggregates (the highest portion they summarise, as in the PDF tables).
        marking = {}
        if doc.banner:
            m = doc.marking
            marking = {
                'banner': doc.banner.text, 'bg': _color(doc.banner.bg), 'fg': _color(doc.banner.fg),
                'dist': (m.distribution_statement or '') if m else '',
                'legend': ([[full or abbr, _color(bg), _color(fg)] for abbr, full, bg, fg in m.legend_entries()]
                           if m and m.show_legend else []),
                'heading': _mk(doc.structural_mark),
                'agg': _mk(doc.table_mark([f.mark for f in f_items]) if f_items else doc.default_mark),
                # The ladder, lowest first: [abbr, banner text, rank, bg, fg]. The
                # viewer's "at or below" filter recomputes the banner from it,
                # never lower than the engagement default ('floor').
                'levels': (sorted([[abbr, full or abbr, m._rank(abbr), _color(bg), _color(fg)]
                                   for abbr, full, bg, fg in m.legend_entries()], key=lambda x: x[2])
                           if m else []),
                'floor': doc.default_mark.level or doc.banner.level,
            }

        # Layout → table of contents. One executive-summary TEXT section (its
        # title says "summary") is shown on the overview; every other TEXT
        # section is its own page, in layout order.
        toc, pages, summary = [], [], None
        seen = set()
        for s in doc.sections:
            if s.kind == 'TEXT':
                if not (s.content or '').strip():
                    continue
                entry = {'title': s.title or 'Section', **_mk(s.heading_mark), 'html': self._md(s.content)}
                if summary is None and 'summary' in (s.title or '').lower():
                    summary = entry
                    continue
                pages.append(entry)
                toc.append({'view': f'page-{len(pages) - 1}', 'title': entry['title']})
            elif s.kind in ('FINDINGS', 'TESTCASES', 'CLEANUP_ARTIFACTS') and s.kind not in seen:
                seen.add(s.kind)
                view = {'FINDINGS': 'findings', 'TESTCASES': 'testcases', 'CLEANUP_ARTIFACTS': 'cleanup'}[s.kind]
                toc.append({'view': view, 'title': s.title or '', **_mk(s.heading_mark)})

        window = ''
        sd, ed = getattr(eng, 'start_date', None), getattr(eng, 'end_date', None)
        if sd and ed:
            window = f'{sd.strftime("%b %d").replace(" 0", " ")} – {ed.strftime("%b %d, %Y").replace(" 0", " ")}'
        # The report's own reference / version, else the theme's (deprecated).
        ref, ver = doc.reference, doc.version
        ref_full = (f'{ref} · {ver}' if ref and ver else (ref or ver))
        team = len(getattr(eng, 'assigned_users', None) or [])
        eng_type = _title_case(getattr(eng, 'engagement_type', None)) or (eng.name or 'Engagement')
        generated = doc.generated_on.strftime('%B %d, %Y').replace(' 0', ' ')

        fields = [['Client', eng.client_name or '—', None], ['Engagement', eng_type, None]]
        if window:
            fields.append(['Window', window, None])
        if ref_full:
            fields.append(['Report ref', ref_full, None])
        fields.append(['Date', generated, None])
        if team:
            fields.append(['Team', f'{team} operator{"s" if team != 1 else ""}', None])
        if marking.get('banner'):
            fields.append(['Classification', marking['banner'], marking.get('bg')])
        if f_items:
            fields.append(['Findings', str(len(f_items)), None])
            models = sorted({f.score['label'] for f in f_items})
            fields.append(['Scoring', ' · '.join(models), None])

        from version import VERSION
        meta = {
            'title': doc.title, 'subtitle': self._theme_set('cover_subtitle') or '',
            'client': eng.client_name or eng.name, 'engagement': eng_type,
            'ref': ref_full, 'date': generated, 'fields': fields, 'version': VERSION,
            'footer': self._theme_set('footer_text') or '',
        }
        if self.draft:
            meta['draft'] = True

        theme = {
            'brand': _color(self._theme_set('primary_color')),
            'sev': {k: c for k in _SEV_KEYS
                    if (c := _color(self._theme_set(_SEV_THEME_KEY[k.upper()])))},
            'logo': _logo_data_uri(self._theme_set('logo_base64')),
            'graph': _t(self.theme, 'show_attack_graph') is not False,
            'overview': _t(self.theme, 'show_risk_overview') is not False,
            'sevbar': _t(self.theme, 'show_finding_severity_bar') is not False,
        }
        # Table header colours, when the theme sets them (else the viewer's own).
        th_bg, th_fg = _color(self._theme_set('table_header_bg')), _color(self._theme_set('table_header_text'))
        if th_bg and th_fg:
            theme['th'] = {'bg': th_bg, 'fg': th_fg}

        # Attack-chain overlay: resolve operator-authored ChainLink edges into
        # the interactive graph's display-id space (F##/T#; vault item → 'vault_item-<id>'),
        # restricted to what the layout includes, in causal order.
        fid = {f.id: f.ref for f in f_items}
        tid = {t.id: t.ref for t in t_items}
        cv_nodes, c_edges, _dupes = _resolve_chain_edges(
            self.chain_edges, tid, fid, self.chain_vault_items) if f_items else ([], [], None)
        chain = _chain_in_order([{'s': e['s'], 't': e['t'], 'note': e.get('note') or ''} for e in c_edges])

        data = {'meta': meta, 'risk': risk, 'tcStats': tc_stats, 'marking': marking, 'theme': theme,
                'toc': toc, 'pages': pages, 'summary': summary,
                'findings': findings, 'testcases': testcases, 'assets': assets,
                'cleanup': cleanup, 'chain': chain}
        if cv_nodes:
            data['chainVault'] = [
                {'id': v['id'], 'label': v['label'], 'itype': v['itype']} for v in cv_nodes
            ]
        return data

    def _manifest(self, data, payload_json, viewer):
        """What the file says about itself: build facts, the SHA-256 of the
        payload (the viewer re-checks it), and each evidence file's digest."""
        from version import VERSION
        evidence = []
        for f in data['findings']:
            for e in f['ev']:
                evidence.append({'finding': f['id'], 'name': e.get('fn') or e.get('file') or e.get('cap'),
                                 'embedded': bool(e.get('img')), 'bytes': e.get('sz'), 'sha256': e.get('sha')})
        eng = self.engagement
        return {
            'format': 'redwire-html-report/1',
            'report_id': str(uuid.uuid4()),
            'generated_at': utcnow().replace(microsecond=0).isoformat() + 'Z',
            'generator': f'RedWire {VERSION}',
            'engagement': getattr(eng, 'name', None) or '',
            'client': getattr(eng, 'client_name', None) or '',
            'layout': self.layout_name or '',
            'theme': getattr(self.theme, 'name', None) or '',
            'marking_profile': getattr(self.marking_profile, 'name', None) or '',
            'counts': {'findings': len(data['findings']), 'testcases': len(data['testcases']),
                       'cleanup': len(data['cleanup']), 'evidence': len(evidence)},
            'payload_sha256': sha256_hex(payload_json.encode('utf-8')),
            'viewer_sha256': sha256_hex(viewer.encode('utf-8')),
            'signing_key_id': signing_key_id(),
            'evidence': evidence,
        }

    def generate(self) -> str:
        """Portable, offline, interactive HTML report — a self-contained app whose
        data is injected as ``window.__REPORT__`` (markdown pre-rendered, images
        embedded as data URIs), described by ``window.__MANIFEST__``, and
        signed when a signing key is configured."""
        import json as _json
        data = self._build_report_data()
        from utils.reports.html_template import assembled_template
        tmpl = assembled_template()

        # Every "<" is written as \u003c (the same string to JSON and JS), so
        # no field can end the <script> element ("</script") or put the HTML
        # parser into its double-escaped state ("<!--" then "<script"), where
        # the real closing tag no longer ends the element.
        def _js(obj):
            return _json.dumps(obj, ensure_ascii=False).replace('<', '\\u003c')

        payload_json = _js(data)
        self.manifest = self._manifest(data, payload_json, tmpl)
        # The viewer hashes the exact text between these two markers.
        payload = f'window.__REPORT__ = {payload_json};\nwindow.__MANIFEST__ = {_js(self.manifest)};'
        document = _with_csp(tmpl.replace('/*__REPORT_DATA__*/', payload, 1))
        document, _kid = sign_html(document, '<meta charset="utf-8">')
        self.file_sha256 = sha256_hex(document.encode('utf-8'))
        return document


def _with_csp(document: str) -> str:
    """Pin the report's one script by hash in a CSP <meta>. The browser then
    runs nothing else — no inline handlers, no ``javascript:`` URLs — and
    loads nothing from the network: images and fonts are data: URIs only.
    Holds in the client's copy and in the in-app preview alike."""
    import hashlib as _hashlib
    start = document.index('<script>') + len('<script>')
    end = document.index('</script>', start)
    digest = base64.b64encode(_hashlib.sha256(document[start:end].encode('utf-8')).digest()).decode('ascii')
    policy = ("default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; "
              f"script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'")
    meta = f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
    head = '<meta charset="utf-8">'
    i = document.find(head)
    if 0 <= i < 400:
        i += len(head)
        return document[:i] + '\n' + meta + document[i:]
    return meta + '\n' + document
