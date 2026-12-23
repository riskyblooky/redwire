"""The paged engine's render process.

``render_job`` is what ``utils/reports/isolated.run`` calls in the child,
after it has cleared the environment and applied the limits. It sees only
the job (plain data), the job's private directory and, when one was set, the
PDF password (passed in the pipe message, never written to a file, never
logged). In order:

1. check the staged images (Pillow, pixel cap, format by content);
2. build the view model (``view.py``: marks, numbering, markdown → HTML);
3. Jinja templates → one HTML string (autoescape, StrictUndefined);
4. WeasyPrint lays it out, with ``JobFetcher`` as its only way to load
   anything and ``rw-none:/`` as the base URL, and writes a tagged PDF
   (``PDF_VARIANT``);
5. optionally encrypt (AES-256, pypdf: ``utils/reports/pdf_security.py``);
6. write the PDF to the job directory and report back a small dict.

This module imports no database, object-store or rendering code at import
time (the fork server preloads it); WeasyPrint is imported per render.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / 'templates'
CSS_DIR = HERE / 'css'
OUTPUT_NAME = 'report.pdf'
# Page height left for the cover inside the margins (26 + 24 mm), per size.
_COVER_HEIGHT_MM = {'letter': 228, 'a4': 246}


def _env():
    import jinja2
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES)),
        autoescape=True, undefined=jinja2.StrictUndefined,
        trim_blocks=False, lstrip_blocks=False)


def stylesheet(view: dict) -> str:
    """Our CSS: the fixed files plus page.css.j2 rendered from whitelisted
    choices (never a theme string)."""
    theme = view['theme']
    size = theme['page_size'] if theme['page_size'] in _COVER_HEIGHT_MM else 'letter'
    page = {
        'size': size, 'draft': bool(view['draft']),
        'footer_right': bool(view['zones']['fr']),
        'x_of_y': bool(theme['show_page_numbers'] and theme['x_of_y']),
        'numbers': bool(theme['show_page_numbers']),
        'cover_height_mm': _COVER_HEIGHT_MM[size],
        'logo_height_mm': round(25.4 * int(theme['logo_scale']) / 100),
        'header_logo': bool(view.get('header_logo')),
        # A letter's first page carries the letterhead, not the running head.
        'letter': bool(view.get('letter')),
        # In the 26 mm top margin, under the banner: 7 mm at 100 %.
        'header_logo_mm': round(min(10.0, max(4.0, 7.0 * int(theme['logo_scale']) / 100)), 1),
    }
    parts = [(CSS_DIR / 'base.css').read_text(encoding='utf-8'),
             _render_css_template(page),
             (CSS_DIR / 'marking.css').read_text(encoding='utf-8'),
             (CSS_DIR / 'blocks.css').read_text(encoding='utf-8'),
             (CSS_DIR / 'content.css').read_text(encoding='utf-8')]
    return '\n'.join(parts)


def _render_css_template(page: dict) -> str:
    import jinja2
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(CSS_DIR)), autoescape=False,
                             undefined=jinja2.StrictUndefined)
    return env.get_template('page.css.j2').render(page=page)


def image_tools(assets: dict, workdir: Optional[str]):
    """``(probe, burn)`` for the view (``view._Figures``): an asset's pixel
    size, and a copy of an asset with marks burned into the bitmap
    (``stamp.py``), added to ``assets`` under a new key. ``burn`` is None
    without a directory to write to."""
    from PIL import Image
    sizes: dict = {}

    def probe(key):
        if key not in sizes:
            try:
                with Image.open(assets[key]) as im:
                    sizes[key] = im.size
            except (OSError, KeyError, ValueError, Image.DecompressionBombError):
                # Assets passed check_images already; a size we can't read
                # only means corner classes instead of computed positions.
                sizes[key] = None
        return sizes[key]

    if not workdir:
        return probe, None
    count = [0]

    def burn(key, marks_by_anchor, color):
        from utils.reports.stamp import StampError, stamp_image
        try:
            with open(assets[key], 'rb') as fh:
                data = stamp_image(fh.read(), marks_by_anchor, color=color)
        except (StampError, OSError, KeyError) as exc:
            logger.warning('paged report: could not stamp image %s: %s', key, exc)
            return None
        fmt = {b'\x89PNG': '.png', b'\xff\xd8\xff': '.jpg', b'RIFF': '.webp'}
        ext = next((e for magic, e in fmt.items() if data.startswith(magic)), '.png')
        count[0] += 1
        new = f'{key}-s{count[0]}'
        path = os.path.join(workdir, new + ext)
        with open(path, 'wb') as fh:
            fh.write(data)
        assets[new] = path
        return new

    return probe, burn


def build_html(job: dict, assets: dict, dropped: Optional[dict] = None,
               workdir: Optional[str] = None) -> tuple[str, dict]:
    """(HTML string, view model) for a job whose images are checked.
    Stamped copies of images are written to ``workdir`` and added to
    ``assets``."""
    from markupsafe import Markup
    from utils.reports.paged.view import build_view
    probe, burn = image_tools(assets, workdir)
    view = build_view(job, assets, dropped, probe=probe, burn=burn)
    env = _env()
    html = env.get_template('document.html.j2').render(v=view, css=Markup(stylesheet(view)))
    html = view['fill_xrefs'](html)
    return html, view


# Tagged PDF (docs/report-engine-weasyprint.md 7.5): WeasyPrint's PDF/UA-1
# variant writes the structure tree, the document language and title, the
# XMP metadata and the PDF/UA identification. The product calls the result a
# "tagged PDF": every release's golden fixtures pass veraPDF's PDF/UA-1
# rules in CI (job pdf-ua), and the PDF/UA claim waits for a manual check
# (backend/help/admin.md, "Accessible PDF reports").
PDF_VARIANT = 'pdf/ua-1'


class RenderLog(logging.Handler):
    """What WeasyPrint reported during one render that makes the file less
    accessible: characters no bundled font has (drawn as a box, missing from
    the text layer) and images with no text alternative. Collected in the
    render process and returned in the result, so a test (and the log) sees
    them whatever the logging set-up of the parent."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.missing_glyphs: set = set()
        self.images_without_alt: list = []

    def emit(self, record: logging.LogRecord) -> None:
        msg = str(record.msg)
        try:
            if msg.startswith('.notdef glyph rendered') and len(record.args or ()) >= 2:
                self.missing_glyphs.add(f'U+{int(record.args[1]):04X}')
            elif 'has no required alt description' in msg:
                self.images_without_alt.append(str((record.args or ('?',))[0])[:80])
        except (TypeError, ValueError):
            pass

    def __enter__(self):
        logging.getLogger('weasyprint').addHandler(self)
        return self

    def __exit__(self, *exc):
        logging.getLogger('weasyprint').removeHandler(self)


def write_pdf(html: str, assets: dict, *, page_size: str = 'letter', tags: bool = True,
              log: Optional[RenderLog] = None):
    """Lay out ``html`` with the locked-down fetcher, tagged (``PDF_VARIANT``)
    unless ``tags`` is false. Returns ``(pdf bytes, page count, refused
    URLs)``. ``log``: collects missing glyphs and images without alt text."""
    from weasyprint import HTML
    from weasyprint.text.fonts import FontConfiguration
    from utils.reports.paged.fetcher import BASE_URL, JobFetcher
    from utils.reports.paged.watermark import draft_svg

    fetcher = JobFetcher(assets, internal={
        'draft.svg': lambda: (draft_svg(page_size), 'image/svg+xml'),
        'draft-cover.svg': lambda: (draft_svg(page_size, color='#FFFFFF', alpha=0.08), 'image/svg+xml'),
    })
    font_config = FontConfiguration()
    options = {'pdf_variant': PDF_VARIANT} if tags else {}
    with (log if log is not None else RenderLog()):
        document = HTML(string=html, base_url=BASE_URL, url_fetcher=fetcher).render(
            font_config=font_config, pdf_tags=tags, **options)
        pages = len(document.pages)
        pdf = document.write_pdf(pdf_tags=tags, **options)
    return pdf, pages, list(fetcher.refused)


def render_job(job: dict, workdir: str, password: Optional[str] = None) -> dict:
    """The child's entry point. Writes ``report.pdf`` into ``workdir``."""
    from utils.reports.paged.assets import check_images
    started = time.monotonic()
    checked, dropped = check_images(job.get('assets') or {}, workdir)
    for key, why in dropped.items():
        logger.warning('paged report: image %s left out: %s', key, why)
    html, view = build_html(job, checked, dropped, workdir)
    log = RenderLog()
    pdf, pages, refused = write_pdf(html, checked, page_size=view['theme']['page_size'],
                                    tags=bool(job.get('tags', True)), log=log)
    if log.missing_glyphs:
        # Printed as boxes and missing from the text layer (and fails PDF/UA
        # rule 7.21.8): a font that covers the text should ship (section 5).
        logger.warning('paged report: no bundled font has %s', ', '.join(sorted(log.missing_glyphs)[:20]))
    if password:
        from utils.reports.pdf_security import encrypt_pdf
        pdf = encrypt_pdf(pdf, password)
    out = os.path.join(workdir, OUTPUT_NAME)
    with open(out, 'wb') as fh:
        fh.write(pdf)
    return {'file': OUTPUT_NAME, 'pages': pages, 'bytes': len(pdf), 'html_bytes': len(html),
            'refused': refused[:50], 'dropped': sorted(dropped)[:50], 'notes': list(view.get('notes') or [])[:10],
            'figures': view['figures'], 'stamped': view['stamped'],
            'missing_glyphs': sorted(log.missing_glyphs)[:50],
            'images_without_alt': log.images_without_alt[:50],
            'render_s': round(time.monotonic() - started, 2)}
