"""The table of contents: every printed heading, with page numbers."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, PDF_CLASSIC, CommonOptions

kind = 'contents'
label = 'Contents'
description = 'Table of contents with page numbers: chapter headings, and findings under them.'
needs = ()
formats = (PDF, PDF_CLASSIC, DOCX, HTML)
template = 'contents'


class Options(CommonOptions):
    depth: Literal[1, 2] = Field(2, description='How deep the contents go: chapters only, or chapters and the findings under them.')


def build(v, b):
    head = v.heading(b, listed=False)
    return {'kind': template, **head, 'depth': int((b.get('options') or {}).get('depth') or 2),
            'page_break': bool(b.get('page_break')), 'landscape': bool((b.get('options') or {}).get('landscape'))}
