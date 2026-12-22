"""PDF reports from HTML and CSS (WeasyPrint): the paged engine.

Design: ``docs/report-engine-weasyprint.md``. It replaces the ReportLab
engine (``utils/reports/pdf/``) in stages; until the switch it is chosen per
generation by administrators (``utils/reports/paged/engine.py``).

- ``job.py``       web worker: the render job (serialised context, tokens,
                   page options) and image staging
- ``assets.py``    staging (parent) and image checks (child)
- ``worker.py``    the render process: view → Jinja → WeasyPrint → PDF
- ``view.py``      the templates' view model; every decision lives here
- ``fetcher.py``   ``JobFetcher``: rw-font / rw-asset / rw-internal only
- ``style.py``     theme values → CSS, through a whitelist only
- ``watermark.py`` the draft watermark as SVG outlines
- ``templates/``   ``document.html.j2``, ``blocks/``, ``macros/``
- ``css/``         ``base.css``, ``page.css.j2``, ``marking.css``, ``blocks.css``

Nothing here is imported at package import time beyond the standard
library: the render process imports ``worker`` and must stay light.
"""
from __future__ import annotations

import logging
import os
import tempfile
from typing import Optional

logger = logging.getLogger(__name__)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


# Limits (docs/report-engine-weasyprint.md section 3.3). All optional.
RENDER_TIMEOUT_S = _env_int('PDF_RENDER_TIMEOUT_S', 300)
RENDER_MAX_RSS_MB = _env_int('PDF_RENDER_MAX_RSS_MB', 900)
RENDER_MAX_AS_MB = _env_int('PDF_RENDER_MAX_AS_MB', 1800)
RENDER_MAX_FILE_MB = 200

# Measured with realistic content (section 3.1): about 95 MB plus 1.3 MB per
# page, one finding per page averaging about 2.5 pages with its evidence.
BASE_MB = 95
MB_PER_PAGE = 1.3


def max_pages(rss_mb: Optional[int] = None) -> int:
    """About how many pages fit under the memory ceiling."""
    return max(1, int(((rss_mb or RENDER_MAX_RSS_MB) - BASE_MB) / MB_PER_PAGE))


def estimate_pages(findings: int, images: int = 0, text_sections: int = 0, tables: int = 0) -> int:
    """A rough page count before rendering: cover and contents, a page per
    text section, a summary table, and per finding its page plus about a
    third of a page per image."""
    return 2 + text_sections + tables + (1 if findings else 0) + int(findings * 1.6 + images * 0.45 + 0.5)


TOO_LARGE_ADVICE = ('To make it smaller: leave evidence images out (they can go in an appendix '
                    'report), split it by severity into two reports with the severity filter, or '
                    'generate this one with the current PDF engine.')


class PagedReportGenerator:
    """Same constructor and attributes as ``PDFReportGenerator``, so the
    route chooses between the engines in one place."""

    # Who generated the report, for the PDF's Author field.
    author: Optional[str] = None
    # A draft copy: a diagonal "DRAFT" watermark on every page.
    draft: bool = False
    # Password needed to open the file (None → not encrypted). Never stored,
    # never written to disk: it travels to the render process in the pipe.
    pdf_password: Optional[str] = None

    def __init__(self, engagement, sections, findings, testcases, cleanup_artifacts=None, theme=None,
                 storage=None, markdown_image_map: Optional[dict] = None, marking_profile=None,
                 finding_custom_fields=None, chain_edges=None, chain_vault_items=None,
                 finding_statuses=None, detection_results=None, layout_name: str = '',
                 block_inputs=None):
        from utils.reports.common import _DEFAULTS
        from utils.reports.content import build_report_document
        self.engagement = engagement
        self.theme = theme
        self.storage = storage
        self.markdown_image_map = markdown_image_map or {}
        self.finding_statuses = finding_statuses
        self.layout_name = layout_name or ''
        # Accepted for the same signature; the attack graph is M2.
        self.chain_edges = chain_edges or []
        self.chain_vault_items = chain_vault_items or {}
        self.doc = build_report_document(
            engagement, sections, findings, testcases, cleanup_artifacts,
            theme=theme, marking_profile=marking_profile,
            finding_custom_fields=finding_custom_fields,
            default_title=_DEFAULTS['cover_title'],
            finding_statuses=finding_statuses, detection_results=detection_results,
            **(block_inputs or {}))
        self.marking = self.doc.marking
        # After generate(): pages, refused URLs, dropped images, timings.
        self.result: dict = {}
        self.stats = None

    def estimated_pages(self) -> int:
        doc = self.doc
        return estimate_pages(len(doc.findings), sum(1 for f in doc.findings for e in f.evidence if e.is_image),
                              sum(1 for s in doc.sections if s.kind == 'TEXT'),
                              sum(1 for s in doc.sections if s.kind in ('TESTCASES', 'CLEANUP_ARTIFACTS')))

    def generate(self) -> bytes:
        """Render in a bounded child process. Blocking: call it from a
        worker thread. Raises ``utils.reports.isolated.RenderError``."""
        from utils.reports.isolated import Limits, Stats, run
        from utils.reports.paged.job import build_job
        from utils.reports.paged.worker import render_job
        limits = Limits(timeout_s=RENDER_TIMEOUT_S, max_as_mb=RENDER_MAX_AS_MB,
                        max_rss_mb=RENDER_MAX_RSS_MB, cpu_s=RENDER_TIMEOUT_S,
                        max_file_mb=RENDER_MAX_FILE_MB)
        stats = Stats()
        est = self.estimated_pages()
        # mkdtemp: mode 0700, removed on the way out whatever happened
        # (including the child being killed).
        with tempfile.TemporaryDirectory(prefix='rw-paged-') as workdir:
            job = build_job(self, workdir)
            try:
                result = run(render_job, (job, workdir, self.pdf_password), limits, workdir=workdir,
                             stats=stats,
                             timeout_message=f'The report took too long to build (over {RENDER_TIMEOUT_S} s, '
                                             f'about {est} pages). {TOO_LARGE_ADVICE}',
                             too_large_message=f'This report is too large to build as one PDF (about {est} '
                                               f'pages; the limit is about {max_pages()}). {TOO_LARGE_ADVICE}',
                             died_message='The report render stopped before finishing (out of memory?). '
                                          + TOO_LARGE_ADVICE)
            finally:
                self.stats = stats
            with open(os.path.join(workdir, result['file']), 'rb') as fh:
                pdf = fh.read()
        self.result = result
        logger.info('paged report: %s pages in %.1f s, peak %d MB, %d bytes, %d refused, %d images dropped',
                    result.get('pages'), stats.elapsed_s, stats.peak_rss_mb, len(pdf),
                    len(result.get('refused') or []), len(result.get('dropped') or []))
        return pdf
