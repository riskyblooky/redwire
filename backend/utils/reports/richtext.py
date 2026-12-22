"""Author markdown → sanitised HTML, one path for every HTML output.

The interactive HTML report (``html_report.py``), the Word converter
(``word/markdown_docx.py``, which parses this HTML into Word content) and the
paged PDF engine (``paged/``) all call into here, so a markdown feature or a
sanitiser rule changes in one place.

Two steps, always in this order:

1. ``markdown_without_raw_html``: Python-Markdown with raw HTML switched off.
2. ``html_sanitize.sanitise_html``: the result rebuilt from an allowlist.

``render`` does both, with an optional ``rewrite_images`` hook in between
(the interactive report turns ``/api/markdown-images/<id>`` into data URIs;
the paged engine into ``rw-asset:`` keys) and an optional ``image_src``
predicate for the image sources the caller has made safe.

This module imports nothing from the database or the object store: the paged
engine's render process imports it.
"""
from __future__ import annotations

import logging
import re
from typing import Callable, Optional

from utils.reports.html_sanitize import sanitise_html

logger = logging.getLogger(__name__)


def gfm_extras():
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


_LIST_ITEM = re.compile(r'^( *)([-*+]|(\d{1,9})[.)])( +)(\S.*)?$')
_FENCE = re.compile(r'^ *(```|~~~)')


def normalise_lists(text: str) -> str:
    """Lists as the app's editor and the old PDF engine read them.

    Python-Markdown nests a list only under four spaces of indentation,
    starts one only after a blank line, and has no fenced code inside a
    list item; the editor writes two or three spaces, and authors type a
    list straight under a paragraph line. Those came out as one flat
    paragraph or list. Here, outside fenced code:

    - an item indented deeper than the item above it is re-indented to four
      spaces more than that item, and lines continuing an item to that
      item's text column;
    - a blank line is put before a list that follows a paragraph line
      directly (bullets, or a numbered list starting at 1, as GitHub does);
    - a fenced block inside an item moves to the left margin (as a code
      block; a numbered list after it carries on from its number).

    Text already in Python-Markdown's form comes out unchanged."""
    if not text or not re.search(r'^ *(?:[-*+]|\d{1,9}[.)]) ', text, re.M):
        return text
    out: list[str] = []
    stack: list[tuple[int, int]] = []     # (indent as written, indent written out)
    fence = None                          # (marker, columns removed) inside a fence
    prev = 'blank'                        # blank | item | para | text
    for line in text.split('\n'):
        if fence is not None:
            marker, cut = fence
            ind = len(line) - len(line.lstrip(' '))
            line = line[min(ind, cut):]
            out.append(line)
            if line.strip().startswith(marker) and not line.strip().strip(marker[0]):
                fence = None
                out.append('')
                prev = 'blank'
            continue
        stripped = line.strip()
        if not stripped:
            out.append(line)
            prev = 'blank'
            continue
        ind = len(line) - len(line.lstrip(' '))
        m = _LIST_ITEM.match(line)
        if m and not re.fullmatch(r'([-*_])( *\1){2,} *', stripped):
            while stack and ind < stack[-1][0]:
                stack.pop()
            if prev == 'para':
                out.append('')            # else it reads as more of that paragraph
            if stack and ind > stack[-1][0]:
                new = stack[-1][1] + 4
                stack.append((ind, new))
            elif stack and ind == stack[-1][0]:
                new = stack[-1][1]
            else:
                if prev == 'text' and ind < 4 and (m.group(3) is None or m.group(3) == '1'):
                    out.append('')
                new = ind
                stack = [(ind, ind)]
            out.append(' ' * new + line[ind:])
            prev = 'item'
            continue
        owner = next((s for s in reversed(stack) if ind > s[0]), None) if stack else None
        fm = _FENCE.match(line)
        if fm:
            if owner is not None or (stack and prev != 'blank'):
                if out and out[-1].strip():
                    out.append('')
                fence = (fm.group(1), ind)
                out.append(line[ind:])
            else:
                fence = (fm.group(1), 0)
                out.append(line)
            continue
        if owner is not None:
            if prev == 'blank' or prev == 'para':
                # A paragraph inside the item: at its text column.
                line = ' ' * (owner[1] + 4) + stripped
                prev = 'para'
            else:
                prev = 'item'             # a lazy continuation line
        else:
            if ind == 0 and prev == 'blank':
                stack = []
            prev = 'text' if not stack else 'item'
        out.append(line)
    return '\n'.join(out)


def markdown_without_raw_html(text: str, footnote_prefix: str = '') -> str:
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
                    gfm_extras()],
        extension_configs={'footnotes': {'SEPARATOR': sep}})
    md.preprocessors.deregister('html_block')
    md.inlinePatterns.deregister('html')
    return md.convert(normalise_lists(text))


def render(text, footnote_prefix: str = '', *,
           rewrite_images: Optional[Callable[[str], str]] = None,
           image_src: Optional[Callable[[str], bool]] = None,
           xref: Optional[Callable[[str, str, str], str]] = None,
           log_name: str = 'report') -> str:
    """Markdown → sanitised HTML fragment ('' for empty text).

    ``rewrite_images`` gets the raw markdown HTML and returns it with the
    app's own image URLs replaced (before sanitising, so whatever it writes
    still goes through the allowlist). ``image_src`` is passed to
    ``sanitise_html``: a predicate for additional allowed ``<img src>``
    values. ``xref(kind, id, label_html)`` gives the HTML for a finding or
    figure mention (``xrefs.py``); without it a mention prints its label.
    Either way this happens before sanitising. A markdown failure falls
    back to the escaped text."""
    if not text:
        return ''
    try:
        html = markdown_without_raw_html(str(text), footnote_prefix)
    except Exception:
        logger.warning('%s: markdown render failed, using escaped text', log_name, exc_info=True)
        import html as _html
        html = '<p>' + _html.escape(str(text)).replace('\n', '<br/>') + '</p>'
    if rewrite_images is not None:
        html = rewrite_images(html)
    from utils.reports.xrefs import rewrite_html
    html = rewrite_html(html, xref)
    return sanitise_html(html, image_src=image_src)


_MD_IMAGE_SRC_RE = re.compile(r'src="([^"]+)"')


def rewrite_markdown_image_srcs(html_text: str, resolve: Callable[[str], Optional[str]]) -> str:
    """Replace each ``src="…/markdown-images/<id>…"`` with ``resolve(id)``
    (the id without any extension), or leave it when that returns None.
    Values are written back attribute-quoted and must already be safe for
    an attribute (data URIs, ``rw-asset:`` keys)."""
    def _repl(m):
        src = m.group(1)
        mm = re.search(r'/markdown-images/([^/?#"\']+)', src) or re.search(r'([0-9a-fA-F-]{16,})', src)
        if not mm:
            return m.group(0)
        new = resolve(mm.group(1).rsplit('.', 1)[0])
        return f'src="{new}"' if new else m.group(0)

    return _MD_IMAGE_SRC_RE.sub(_repl, html_text)
