"""The paged engine's only door to anything outside the document.

WeasyPrint asks one object, the URL fetcher, for every external resource:
images, stylesheets, fonts, SVG contents, attachments. Its default fetcher
opens ``file://`` and HTTP URLs, so it is replaced by ``JobFetcher``, which
answers exactly three schemes, each from a table fixed before rendering:

=====================  ===================================================
``rw-font:<file>``     a bundled font (``font_catalog.font_path``: the name
                       is looked up in a set, never joined into a path)
``rw-asset:<key>``     a file the parent staged for this job (``ev-3``,
                       ``md-1``, ``logo``); an unknown key is refused
``rw-internal:<name>`` generated in process (the draft watermark)
=====================  ===================================================

Everything else (http, https, file, ftp, data, a relative URL resolved
against the ``rw-none:/`` base) is refused, logged with the URL shortened,
and counted; WeasyPrint drops that one resource and carries on. The parent
class is built with ``allowed_protocols=()`` so it can fetch nothing even if
it were reached.
"""
from __future__ import annotations

import logging
import os
from typing import Callable, Mapping, Optional

from weasyprint.urls import URLFetcher, URLFetcherResponse

logger = logging.getLogger(__name__)

BASE_URL = 'rw-none:/'

_FONT_TYPES = {'.ttf': 'font/ttf', '.otf': 'font/otf', '.ttc': 'font/collection'}
IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
               '.gif': 'image/gif', '.webp': 'image/webp'}


class JobFetcher(URLFetcher):
    """Answers only what the job declared. No network, no file system
    beyond the job's own files and the bundled fonts."""

    def __init__(self, assets: Optional[Mapping[str, str]] = None,
                 internal: Optional[Mapping[str, Callable[[], tuple[bytes, str]]]] = None):
        super().__init__(allowed_protocols=())     # the base class is never reached
        # key → absolute path of a staged, checked file
        self.assets = dict(assets or {})
        # name → () -> (bytes, content type)
        self.internal = dict(internal or {})
        self.refused: list[str] = []

    def fetch(self, url, headers=None):
        from utils.reports.font_catalog import font_path
        if url.startswith('rw-font:'):
            path = font_path(url[len('rw-font:'):])
            if path is not None and path.is_file():
                return URLFetcherResponse(url, path.read_bytes(), {
                    'Content-Type': _FONT_TYPES.get(path.suffix.lower(), 'application/octet-stream')})
        elif url.startswith('rw-asset:'):
            path = self.assets.get(url[len('rw-asset:'):])
            if path:
                ext = os.path.splitext(path)[1].lower()
                if ext in IMAGE_TYPES:
                    with open(path, 'rb') as fh:
                        return URLFetcherResponse(url, fh.read(), {'Content-Type': IMAGE_TYPES[ext]})
        elif url.startswith('rw-internal:'):
            make = self.internal.get(url[len('rw-internal:'):])
            if make is not None:
                body, ctype = make()
                return URLFetcherResponse(url, body, {'Content-Type': ctype})
        self.refused.append(url[:80])
        logger.warning('paged report: refused to fetch %r', url[:80])
        raise ValueError('resource refused by the report fetcher')
