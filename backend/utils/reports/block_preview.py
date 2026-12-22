"""Block preview: one block of a layout, rendered with the engagement's real
data through the paged engine, returned as page images
(``POST /reports/preview-block``; docs/report-engine-weasyprint.md 9.6).

The route builds a ``PagedReportGenerator`` exactly as a generation does
(``routers/reports.py::_do_generate_report`` with ``preview_sections``), with
the layout reduced to the one block; this module renders it in the same
bounded child process as the theme preview and rasterises the first pages to
PNG with pypdfium2. Only images leave the child. Long blocks are cut short:
``PREVIEW_LIMIT_ITEMS`` detail entries (findings, test cases, cleanup
artifacts) per block and ``PREVIEW_MAX_PAGES`` pages.
"""
from __future__ import annotations

import os
import tempfile
import time

from utils.reports.theme_preview import PREVIEW_MAX_AS_MB, PREVIEW_MAX_RSS_MB, PREVIEW_TIMEOUT_S

PREVIEW_LIMIT_ITEMS = 3
PREVIEW_MAX_PAGES = 4
PREVIEW_DPI = 110         # sharp at the expanded view's half-screen width


def render_block_preview(gen, *, dpi: int = PREVIEW_DPI, max_pages: int = PREVIEW_MAX_PAGES) -> dict:
    """Blocking (call from a worker thread). ``gen``: a PagedReportGenerator
    whose layout is the block. Returns ``{'pages': [{number, width, height,
    png (bytes)}], 'page_count', 'render_ms'}``; raises
    ``utils.reports.isolated.RenderError``."""
    from utils.reports.isolated import Limits, Stats, run
    from utils.reports.paged.job import build_job
    from utils.reports.theme_preview import render_preview_job

    started = time.monotonic()
    gen.limit_items = PREVIEW_LIMIT_ITEMS
    limits = Limits(timeout_s=PREVIEW_TIMEOUT_S, max_as_mb=PREVIEW_MAX_AS_MB, max_rss_mb=PREVIEW_MAX_RSS_MB,
                    cpu_s=PREVIEW_TIMEOUT_S, max_file_mb=50)
    with tempfile.TemporaryDirectory(prefix='rw-block-preview-') as workdir:
        job = build_job(gen, workdir)
        out = run(render_preview_job, (job, workdir, int(dpi), int(max_pages), 'png'), limits, workdir=workdir,
                  stats=Stats(), timeout_message='The preview took too long to build.',
                  died_message='The preview render stopped before finishing.',
                  too_large_message='The preview used too much memory.')
        pages = []
        for i, p in enumerate(out['pages']):
            name = p['file']
            if name != f'page-{i + 1}.png':          # only names we wrote
                continue
            with open(os.path.join(workdir, name), 'rb') as fh:
                pages.append({'number': i + 1, 'width': int(p['width']), 'height': int(p['height']),
                              'png': fh.read()})
    return {'pages': pages, 'page_count': int(out.get('page_count') or len(pages)),
            'render_ms': int((time.monotonic() - started) * 1000)}
