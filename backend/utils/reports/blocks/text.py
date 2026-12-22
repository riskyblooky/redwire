"""Author text (markdown): the block's own content, or a content library
item's when the block links one (``content_ref_id``; the item's current text
is printed at generation). Variables in text are resolved by the content
model's text hook (M8)."""
from __future__ import annotations

from utils.reports.blocks.base import DOCUMENT_FORMATS, CommonOptions

kind = 'text'
label = 'Text'
description = 'Markdown text: an executive summary, scope, method, a letter. Its own text or a library item.'
needs = ()
formats = DOCUMENT_FORMATS
template = 'text'


class Options(CommonOptions):
    pass


def build(v, b):
    content = b.get('content') or ''
    if not content.strip() and (b.get('options') or {}).get('hide_when_empty'):
        return None
    smark = v.marks(b.get('mark', ''), b.get('mark_color', ''))
    return v.frame(b, template, html=v.rich(content, smark, level=v.title_level(b)))
