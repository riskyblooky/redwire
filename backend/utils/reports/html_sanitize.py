"""Allowlist sanitiser for author markdown rendered into the HTML report.

The interactive report inserts pre-rendered markdown with ``innerHTML``, so
whatever survives here reaches the client's browser. Python-Markdown runs
with raw HTML off, but its output is still re-parsed and rebuilt from an
allowlist rather than pattern-matched: only known tags and attributes are
written back, attribute values are checked *after* entity decoding (so
``&#106;avascript:`` is seen as ``javascript:``), and everything is
re-escaped on the way out.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_ALLOWED_TAGS = {
    'p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'em', 'strong', 'b',
    'i', 'u', 'code', 'pre', 'blockquote', 'ul', 'ol', 'li', 'a', 'img',
    'table', 'thead', 'tbody', 'tr', 'th', 'td', 'sup', 'sub', 'div', 'span',
    'dl', 'dt', 'dd', 'abbr', 'del', 's', 'ins',
}
_VOID_TAGS = {'br', 'hr', 'img'}
# Contents dropped along with the tag (markdown never emits these with raw
# HTML off; belt and braces).
_DROP_CONTENT = {'script', 'style', 'iframe', 'object', 'embed', 'template',
                 'noscript', 'svg', 'math', 'textarea', 'title'}

# Footnote anchors only: a free-form id could clobber the report's own
# elements (#lightbox, #fsearch …) that its script looks up by id.
_ID_RE = re.compile(r'^fn(?:ref)?[:-][\w.:-]{1,64}$')
_CLASS_RE = re.compile(r'^(?:language-[\w+#.-]{1,32}|footnote(?:-ref|-backref)?|rw-xref)$')
# In-document targets of a finding / figure mention (utils/reports/xrefs.py):
# a finding's anchor in the PDF (F03, F03-2), a figure (fig-4), the
# interactive viewer's finding route (findings/F03). Only on a link carrying
# class="rw-xref", which author markdown cannot produce.
_XREF_RE = re.compile(r'^#(?:F\d{2,6}(?:-\d{1,4})?|fig-\d{1,5}|findings/F\d{2,6})$')
_ALIGN_RE = re.compile(r'^\s*text-align:\s*(?:left|right|center)\s*;?\s*$', re.I)
_DATA_IMAGE_RE = re.compile(r'^data:image/(?:png|jpe?g|gif|webp|bmp);base64,[A-Za-z0-9+/=\s]+$', re.I)
_SAFE_SCHEMES = ('http:', 'https:', 'mailto:')

EXTERNAL_IMAGE_NOTE = '[external image removed]'


def _normalise_url(value: str) -> str:
    # Browsers ignore ASCII whitespace and control characters inside the
    # scheme ("java\tscript:"), so strip them before looking at it.
    return re.sub(r'[\x00-\x20\x7f]+', '', value or '')


def _safe_href(value: str) -> str | None:
    url = _normalise_url(value)
    if url.startswith('#'):
        return url if _ID_RE.match(url[1:]) else None
    if url.lower().startswith(_SAFE_SCHEMES):
        return value.strip()
    return None


def _clean_attrs(tag: str, attrs, image_src=None) -> list[tuple[str, str]] | None:
    """Allowed attributes for ``tag``; ``None`` for an image to drop.
    ``image_src``: see ``sanitise_html``."""
    out: list[tuple[str, str]] = []
    xref = tag == 'a' and any((n or '').lower() == 'class' and v == 'rw-xref' for n, v in attrs)
    for name, value in attrs:
        name = (name or '').lower()
        value = value or ''
        if name == 'id' and tag in ('li', 'sup') and _ID_RE.match(value):
            out.append((name, value))
        elif name == 'class' and tag in ('code', 'div', 'a', 'pre') and _CLASS_RE.match(value):
            out.append((name, value))
        elif name == 'title' and tag in ('a', 'img', 'abbr'):
            out.append((name, value))
        elif name == 'alt' and tag == 'img':
            out.append((name, value))
        elif name == 'style' and tag in ('th', 'td') and _ALIGN_RE.match(value):
            out.append((name, value.strip()))
        elif name == 'start' and tag == 'ol' and value.isdigit():
            out.append((name, value))
        elif name == 'href' and tag == 'a' and xref and _XREF_RE.match(value or ''):
            out.append((name, value))
        elif name == 'href' and tag == 'a':
            href = _safe_href(value)
            if href is not None:
                out.append((name, href))
                if not href.startswith('#'):
                    out += [('target', '_blank'), ('rel', 'noopener noreferrer')]
        elif name == 'src' and tag == 'img':
            # Only images embedded at generation time. A remote source would
            # make the report contact that host when opened.
            src = value.strip()
            if _DATA_IMAGE_RE.match(src) or (image_src is not None and image_src(src)):
                out.append((name, src))
    if tag == 'img' and not any(n == 'src' for n, _ in out):
        return None
    return out


class _Sanitiser(HTMLParser):
    def __init__(self, image_src=None):
        super().__init__(convert_charrefs=True)
        self.image_src = image_src
        self.out: list[str] = []
        self.open: list[str] = []
        self.skip = 0

    def _emit_start(self, tag, attrs, self_closing):
        cleaned = _clean_attrs(tag, attrs, self.image_src)
        if cleaned is None:
            self.out.append(html.escape(EXTERNAL_IMAGE_NOTE, quote=False))
            return
        attr_text = ''.join(f' {n}="{html.escape(v, quote=True)}"' for n, v in cleaned)
        if tag in _VOID_TAGS:
            self.out.append(f'<{tag}{attr_text} />')
        else:
            self.out.append(f'<{tag}{attr_text}>')
            self.open.append(tag)

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in _ALLOWED_TAGS:
            return
        self._emit_start(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        if self.skip or tag not in _ALLOWED_TAGS:
            return
        self._emit_start(tag, attrs, True)
        if tag not in _VOID_TAGS and self.open and self.open[-1] == tag:
            self.open.pop()
            self.out.append(f'</{tag}>')

    def handle_endtag(self, tag):
        if tag in _DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in self.open:
            return
        while self.open:
            t = self.open.pop()
            self.out.append(f'</{t}>')
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    # Comments, doctypes, processing instructions: dropped.
    def handle_comment(self, data):
        pass

    def handle_decl(self, decl):
        pass

    def handle_pi(self, data):
        pass

    def unknown_decl(self, data):
        pass

    def result(self) -> str:
        self.close()
        while self.open:
            self.out.append(f'</{self.open.pop()}>')
        return ''.join(self.out)


def sanitise_html(fragment: str, image_src=None) -> str:
    """Rebuild ``fragment`` keeping only allowlisted tags, attributes and
    URL schemes. Remote images become a short text note.

    ``image_src``: an optional predicate for additional allowed ``<img src>``
    values (checked after entity decoding, on the stripped value). The paged
    PDF engine passes one that accepts ``rw-asset:<key>`` for keys in its
    job. Without it only embedded raster ``data:`` images are kept, which
    is what the interactive report relies on."""
    if not fragment:
        return ''
    p = _Sanitiser(image_src)
    p.feed(fragment)
    return p.result()
