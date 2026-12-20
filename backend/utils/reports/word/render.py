"""Render a Word template (docxtpl) safely.

Two layers keep a template — or the data poured into it — from doing harm:

1. **A Jinja sandbox.** ``ReportSandbox`` is an ``ImmutableSandboxedEnvironment``
   (no ``__class__``/``__mro__`` walks, no mutating list/dict methods) with
   XML autoescaping on, as docxtpl's ``autoescape=True`` sets it up: every
   value is escaped into the document XML, so a finding title can't inject
   WordprocessingML (an external picture link, say). The only things that
   bypass escaping are the converter's own rich fields and images. On top of
   the stock sandbox: ``|safe`` is disabled, the only callables are a short
   allowlist of read-only string/dict methods, the loop helpers and the
   ``image()`` helper, ``range`` is bounded, and ``*`` / ``**`` can't build
   huge strings or numbers.
2. **A separate, bounded process.** The render runs in a child process
   (forkserver: modules are preloaded once, each render is a cheap fork) with
   a wall-clock timeout and an address-space limit, so a template that loops
   over a huge range, or formats a gigabyte string, is killed rather than
   hanging or exhausting a web worker. The child gets only plain data
   (template bytes, the plain context, fetched image bytes) and has no
   database or object-store access.
"""

from __future__ import annotations

import io
import logging
import multiprocessing
import os
import re
import threading
from typing import Any, Optional

logger = logging.getLogger(__name__)

RENDER_TIMEOUT_S = float(os.getenv('DOCX_RENDER_TIMEOUT_S', '120'))
VALIDATE_TIMEOUT_S = float(os.getenv('DOCX_VALIDATE_TIMEOUT_S', '30'))
RENDER_MAX_MEMORY_MB = int(os.getenv('DOCX_RENDER_MAX_MEMORY_MB', '1536'))
MAX_RANGE = 10_000
MAX_SEQUENCE = 1_000_000
MAX_POWER = 4096

# Read-only methods a template may call on strings and dicts.
_STR_METHODS = {'upper', 'lower', 'title', 'capitalize', 'strip', 'lstrip', 'rstrip', 'startswith',
                'endswith', 'split', 'replace', 'join', 'count', 'find', 'isdigit', 'zfill'}
_DICT_METHODS = {'items', 'keys', 'values', 'get'}


class DocxRenderError(Exception):
    """A template couldn't be rendered. ``kind`` is ``syntax`` (the template
    doesn't parse), ``runtime`` (it parsed but failed on the data),
    ``timeout``, ``memory`` or ``internal``; ``message`` is for the author."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ── live objects (exist only inside the render process) ─────────────────────

class RichField:
    """A markdown field. ``{{p f.description }}`` renders it as Word content;
    ``.text``, ``.label`` and ``.key`` are the only attributes a template can
    read, and it is falsy when empty."""

    PUBLIC = frozenset({'text', 'label', 'key'})
    __slots__ = ('text', 'label', 'key', '_converter', '_xml')

    def __init__(self, key, label, text, converter):
        self.key, self.label, self.text = key, label, text
        self._converter = converter
        self._xml = None

    def __bool__(self):
        return bool(self.text and self.text.strip())

    def __html__(self):
        if not self:
            return ''
        if self._xml is None:
            self._xml = self._converter.to_xml(self.text)
        return self._xml

    def __str__(self):
        # Outside {{p }} a field prints as its plain text (escaped by the
        # caller); only __html__ emits Word XML.
        return self.text


def _materialize(value, tpl, converter, images: dict, box: tuple[int, int]):
    from docxtpl import InlineImage
    from utils.reports.word.markdown_docx import image_size
    from utils.reports.word.variables import IMAGE, RICH

    if isinstance(value, dict):
        if RICH in value:
            return RichField(value.get('key', ''), value.get('label', ''), value.get('text', ''), converter)
        if IMAGE in value:
            blob = images.get(value[IMAGE])
            sized = image_size(blob, box[0], box[1]) if blob else None
            if not sized:
                return None
            data, w, h = sized
            from docx.shared import Emu
            img = InlineImage(tpl, io.BytesIO(data), width=Emu(w), height=Emu(h))
            _IMAGE_SOURCES[id(img)] = (data, w, h)
            return img
        return {k: _materialize(v, tpl, converter, images, box) for k, v in value.items()}
    if isinstance(value, list):
        return [_materialize(v, tpl, converter, images, box) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(f'not plain template data: {type(value).__name__}')


# id(InlineImage) -> (bytes, w, h), for image(e, width). Per render process.
_IMAGE_SOURCES: dict[int, tuple[bytes, int, int]] = {}


def _make_env(tpl, box):
    from jinja2 import StrictUndefined
    from jinja2.runtime import LoopContext, Macro
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    from jinja2.utils import Namespace
    from docxtpl import InlineImage
    from docx.shared import Emu

    def bounded_range(*args):
        rng = range(*args)
        if len(rng) > MAX_RANGE:
            raise OverflowError(f'range() is limited to {MAX_RANGE} items in a report template')
        return rng

    def image(evidence, width=None):
        """Evidence image at ``width`` inches (bounded to the page)."""
        img = evidence.get('image') if isinstance(evidence, dict) else evidence
        if not isinstance(img, InlineImage):
            return None
        data, w, h = _IMAGE_SOURCES.get(id(img), (None, 0, 0))
        if data is None or width is None:
            return img
        try:
            want = int(float(width) * 914400)
        except (TypeError, ValueError):
            return img
        want = max(914400 // 4, min(want, box[0]))
        ratio = want / w
        if h * ratio > box[1]:
            ratio = box[1] / h
        return InlineImage(tpl, io.BytesIO(data), width=Emu(int(w * ratio)), height=Emu(int(h * ratio)))

    class ReportSandbox(ImmutableSandboxedEnvironment):
        intercepted_binops = frozenset({'*', '**'})

        def call_binop(self, context, operator, left, right):
            if operator == '**':
                if isinstance(right, (int, float)) and abs(right) > MAX_POWER:
                    raise OverflowError('exponent too large in a report template')
                return left ** right
            if operator == '*':
                for seq, n in ((left, right), (right, left)):
                    if isinstance(seq, (str, list, tuple)) and isinstance(n, int) \
                            and len(seq) * max(n, 0) > MAX_SEQUENCE:
                        raise OverflowError('repetition too large in a report template')
                return left * right
            return super().call_binop(context, operator, left, right)

        def is_safe_attribute(self, obj, attr, value):
            if isinstance(obj, RichField):
                return attr in RichField.PUBLIC
            if isinstance(obj, InlineImage):
                return False
            return super().is_safe_attribute(obj, attr, value)

        def is_safe_callable(self, obj):
            if obj is image or obj is bounded_range or obj is Namespace:
                return True
            if isinstance(obj, (Macro, LoopContext)):
                return True  # template macros, caller(), recursive loop()
            owner = getattr(obj, '__self__', None)
            name = getattr(obj, '__name__', '')
            if isinstance(owner, str):
                return name in _STR_METHODS
            if isinstance(owner, dict):
                return name in _DICT_METHODS
            if isinstance(owner, LoopContext):
                return name in ('cycle', 'changed')
            return False

    env = ReportSandbox(autoescape=True, undefined=StrictUndefined)
    env.globals.clear()
    env.globals.update({'range': bounded_range, 'namespace': Namespace, 'image': image})
    env.filters['safe'] = lambda value: value  # stays escaped
    return env


def _check_output(docx_bytes: bytes) -> list[str]:
    """Structural problems Word would refuse the file for: a rich field
    printed inside a sentence, or a plain value / image given a paragraph of
    its own with ``{{p }}``."""
    import zipfile
    from lxml import etree
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        root = etree.fromstring(z.read('word/document.xml'))
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    bad = (root.xpath('//w:r//w:p | //w:t/*', namespaces=ns)
           or root.xpath('//w:p//w:p[not(ancestor::w:txbxContent)]', namespaces=ns)
           or root.xpath('//w:body/w:r | //w:body/w:t | //w:tc/w:r | //w:tc/w:t', namespaces=ns)
           or root.xpath('//w:body/text()[normalize-space()] | //w:tc/text()[normalize-space()]', namespaces=ns))
    if bad:
        return ['A value was placed the wrong way: rich fields go on a paragraph of their own as '
                '{{p field }}; plain values and images go inside a sentence as {{ value }}.']
    return []


def _set_update_fields(tpl) -> None:
    """Ask Word to refresh fields (table of contents, page refs) on open."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    settings = tpl.docx.settings.element
    for old in settings.findall(qn('w:updateFields')):
        settings.remove(old)
    el = OxmlElement('w:updateFields')
    el.set(qn('w:val'), 'true')
    settings.append(el)


def _jinja_message(exc) -> str:
    from jinja2 import TemplateSyntaxError
    from jinja2.sandbox import SecurityError
    msg = str(getattr(exc, 'message', None) or exc) or exc.__class__.__name__
    if isinstance(exc, SecurityError):
        msg = f'Not allowed in a report template: {msg}'
    near = getattr(exc, 'docx_context', None)
    if near:
        try:
            snippet = ' '.join(s.strip() for s in near if s.strip())
        except TypeError:
            snippet = ''
        snippet = re.sub(r'\s+', ' ', snippet)[:200]
        if snippet:
            msg += f' (near: "{snippet}")'
    if isinstance(exc, TemplateSyntaxError):
        msg = f'Template syntax error: {msg}'
    return msg[:1000]


_DRAFT_RED = 'C00000'


def _draft_paragraph(add_paragraph, text: str, size_pt: float):
    """A centred, bold, red paragraph element (``w:p``) reading ``text``."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor
    para = add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(size_pt)
    run.font.color.rgb = RGBColor.from_string(_DRAFT_RED)
    return para._p


def _add_draft_banner(document) -> None:
    """Mark a draft copy, whatever the template: a banner at the top of the
    body and "DRAFT" at the top of every page header the sections reference
    (a section without its own header shows the previous one's).

    Headers are reached through the document part's relationships: docxtpl
    swaps each rendered header in as a new part, and python-docx's section
    objects can still hold the template's original one."""
    from copy import deepcopy
    from docx.oxml.ns import qn
    body = document.element.body
    p = _draft_paragraph(document.add_paragraph,
                         'DRAFT \u2014 not the issued version of this report', 12)
    body.remove(p)
    body.insert(0, p)
    small = _draft_paragraph(document.add_paragraph, 'DRAFT', 9)
    body.remove(small)
    rels = document.part.rels
    done = set()
    for sect in body.iter(qn('w:sectPr')):
        for ref in sect.findall(qn('w:headerReference')):
            rid = ref.get(qn('r:id'))
            if rid in done or rid not in rels:
                continue
            done.add(rid)
            rels[rid].target_part._element.insert(0, deepcopy(small))


def render_docx(template_bytes: bytes, context: dict, images: dict, draft: bool = False) -> bytes:
    """Render in *this* process (the child calls it). Raises DocxRenderError.
    ``draft`` adds a draft banner to the rendered document."""
    from docxtpl import DocxTemplate
    from jinja2 import TemplateError, TemplateSyntaxError
    from utils.reports.word.markdown_docx import MarkdownConverter, page_box

    try:
        tpl = DocxTemplate(io.BytesIO(template_bytes))
        tpl.init_docx()
        box = page_box(tpl.docx)
        box = (box[0], int(box[1] * 0.75))
    except Exception as exc:
        raise DocxRenderError('syntax', f'Not a readable Word document: {exc.__class__.__name__}')
    converter = MarkdownConverter(tpl, images, box[0], box[1])
    live = _materialize(context, tpl, converter, images, box)
    env = _make_env(tpl, box)
    try:
        tpl.render(live, jinja_env=env, autoescape=True)
    except TemplateSyntaxError as exc:
        raise DocxRenderError('syntax', _jinja_message(exc))
    except (TemplateError, OverflowError, TypeError, ValueError, KeyError, AttributeError,
            ZeroDivisionError, IndexError, RecursionError) as exc:
        raise DocxRenderError('runtime', _jinja_message(exc))
    except MemoryError:
        raise DocxRenderError('memory', 'The template used too much memory while rendering.')
    _set_update_fields(tpl)
    if draft:
        _add_draft_banner(tpl.docx)
    out = io.BytesIO()
    tpl.save(out)
    data = out.getvalue()
    problems = _check_output(data)
    if problems:
        raise DocxRenderError('runtime', problems[0])
    return data


# ── the isolated process ─────────────────────────────────────────────────────

def _child(conn, template_bytes, context, images, mem_mb, draft=False):
    try:
        try:
            import resource
            limit = mem_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except (ImportError, ValueError, OSError):
            pass
        try:
            conn.send(('ok', render_docx(template_bytes, context, images, draft=draft)))
        except DocxRenderError as exc:
            conn.send(('error', exc.kind, exc.message))
        except MemoryError:
            conn.send(('error', 'memory', 'The template used too much memory while rendering.'))
        except Exception as exc:  # anything else is a bug, not the author's
            conn.send(('error', 'internal', f'{exc.__class__.__name__}: {str(exc)[:300]}'))
    finally:
        conn.close()


_ctx_lock = threading.Lock()
_mp_ctx = None


def _context():
    global _mp_ctx
    with _ctx_lock:
        if _mp_ctx is None:
            method = 'forkserver' if 'forkserver' in multiprocessing.get_all_start_methods() else 'spawn'
            ctx = multiprocessing.get_context(method)
            if method == 'forkserver':
                ctx.set_forkserver_preload(['utils.reports.word.render', 'docxtpl', 'docx',
                                            'utils.reports.word.markdown_docx',
                                            'utils.reports.html_report'])
            _mp_ctx = ctx
        return _mp_ctx


def render_isolated(template_bytes: bytes, context: dict, images: Optional[dict] = None,
                    timeout: Optional[float] = None, draft: bool = False) -> bytes:
    """Render in a child process with a timeout and memory cap. Blocking:
    call it from a worker thread. Raises DocxRenderError."""
    ctx = _context()
    recv, send = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(send, template_bytes, context, images or {},
                                            RENDER_MAX_MEMORY_MB, draft), daemon=True)
    proc.start()
    send.close()
    limit = RENDER_TIMEOUT_S if timeout is None else timeout
    try:
        if not recv.poll(limit):
            raise DocxRenderError('timeout', f'The template took longer than {int(limit)} s to render '
                                  '(a loop over a very large range?).')
        try:
            result: Any = recv.recv()
        except EOFError:
            raise DocxRenderError('memory', 'The render process stopped (out of memory?) before '
                                  'finishing the document.')
    finally:
        recv.close()
        proc.join(2)
        if proc.is_alive():
            proc.kill()
            proc.join(2)
    if result[0] == 'ok':
        return result[1]
    _, kind, message = result
    if kind == 'internal':
        logger.error('Word report render failed: %s', message)
        raise DocxRenderError('internal', 'The Word report could not be built; the server log has the details.')
    raise DocxRenderError(kind, message)
