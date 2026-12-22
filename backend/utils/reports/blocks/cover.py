"""The cover page, in the theme's cover style. It prints when the layout has
this block and the theme's ``show_cover_page`` is on (9.1's overlap rule)."""
from __future__ import annotations

from utils.reports.blocks.base import DOCX, HTML, MARKDOWN, PDF, PDF_CLASSIC, CommonOptions

kind = 'cover'
label = 'Cover'
description = "The title page, in the theme's cover style: title, client, reference, version, date and marking."
needs = ()
formats = (PDF, PDF_CLASSIC, DOCX, HTML, MARKDOWN)
template = 'cover'


class Options(CommonOptions):
    pass


def build(v, b):
    if not v.theme.get('show_cover'):
        return None
    return {'kind': template, 'id': b['id']}
