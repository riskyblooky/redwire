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
   anything and ``rw-none:/`` as the base URL;
5. optionally encrypt (AES-256, pypdf, as the ReportLab engine does);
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
    }
    parts = [(CSS_DIR / 'base.css').read_text(encoding='utf-8'),
             _render_css_template(page),
             (CSS_DIR / 'marking.css').read_text(encoding='utf-8'),
             (CSS_DIR / 'blocks.css').read_text(encoding='utf-8')]
    return '\n'.join(parts)


def _render_css_template(page: dict) -> str:
    import jinja2
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(CSS_DIR)), autoescape=False,
                             undefined=jinja2.StrictUndefined)
    return env.get_template('page.css.j2').render(page=page)


def build_html(job: dict, assets: dict, dropped: Optional[dict] = None) -> tuple[str, dict]:
    """(HTML string, view model) for a job whose images are checked."""
    from markupsafe import Markup
    from utils.reports.paged.view import build_view
    view = build_view(job, assets, dropped)
    env = _env()
    html = env.get_template('document.html.j2').render(v=view, css=Markup(stylesheet(view)))
    return html, view


def write_pdf(html: str, assets: dict, *, page_size: str = 'letter', tags: bool = True):
    """Lay out ``html`` with the locked-down fetcher. Returns
    ``(pdf bytes, page count, refused URLs)``."""
    from weasyprint import HTML
    from weasyprint.text.fonts import FontConfiguration
    from utils.reports.paged.fetcher import BASE_URL, JobFetcher
    from utils.reports.paged.watermark import draft_svg

    fetcher = JobFetcher(assets, internal={
        'draft.svg': lambda: (draft_svg(page_size), 'image/svg+xml'),
        'draft-cover.svg': lambda: (draft_svg(page_size, color='#FFFFFF', alpha=0.08), 'image/svg+xml'),
    })
    font_config = FontConfiguration()
    document = HTML(string=html, base_url=BASE_URL, url_fetcher=fetcher).render(
        font_config=font_config, pdf_tags=tags)
    pages = len(document.pages)
    pdf = document.write_pdf(pdf_tags=tags)
    return pdf, pages, list(fetcher.refused)


def render_job(job: dict, workdir: str, password: Optional[str] = None) -> dict:
    """The child's entry point. Writes ``report.pdf`` into ``workdir``."""
    from utils.reports.paged.assets import check_images
    started = time.monotonic()
    checked, dropped = check_images(job.get('assets') or {}, workdir)
    for key, why in dropped.items():
        logger.warning('paged report: image %s left out: %s', key, why)
    html, view = build_html(job, checked, dropped)
    pdf, pages, refused = write_pdf(html, checked, page_size=view['theme']['page_size'])
    if password:
        from utils.reports.pdf_security import encrypt_pdf
        pdf = encrypt_pdf(pdf, password)
    out = os.path.join(workdir, OUTPUT_NAME)
    with open(out, 'wb') as fh:
        fh.write(pdf)
    return {'file': OUTPUT_NAME, 'pages': pages, 'bytes': len(pdf), 'html_bytes': len(html),
            'refused': refused[:50], 'dropped': sorted(dropped)[:50],
            'render_s': round(time.monotonic() - started, 2)}
