"""Checks on an uploaded Word template.

``check_package`` looks at the file itself, before anything parses it as a
document: a real ``.docx`` (a ZIP with a WordprocessingML main part), no
macros, and bounded — size, member count and total uncompressed size, so a
zip bomb is refused from the central directory without inflating anything
(``zipfile`` also never inflates a member past its declared size).

``validate_template`` then renders the template against the sample context
(``variables.sample_context``) in the isolated render process. A syntax
error rejects the upload; a runtime error (an unknown variable, a filter on
the wrong type) is stored as a warning and the upload is kept.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

MAX_MEMBERS = 2000
MAX_UNCOMPRESSED_BYTES = 150 * 1024 * 1024

_DOCX_MAIN = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
_MACRO_TYPES = re.compile(r'macroEnabled|vbaProject|vbaData|ms-office\.vbaProject|ms-word\.(?:keyMapCustomizations|attachedToolbars)', re.I)
_MACRO_NAMES = re.compile(r'(?:^|/)(?:vbaProject\.bin|vbaData\.xml|vbaProjectSignature\.bin|attachedToolbars\.bin)$', re.I)
# The .rels scan is linear in the part's size: it finds each TargetMode
# with bytes.find, takes the enclosing tag from the last '<' before it to
# the next '>', and resumes after that tag, so no byte is scanned twice
# (attributes are read the same way). An earlier single pattern,
# <Relationship[^>]*TargetMode="External"[^>]*>, rescanned to the end of the
# part from every "<Relationship" with no closing '>': a few hundred bytes
# of upload held a worker for seconds.
_REL_START = re.compile(rb'<Relationship\b', re.I)
# XML allows either quote around an attribute value (Word writes ", other
# tools may write ').
_REL_EXTERNAL = re.compile(rb'\bTargetMode\s*=\s*(["\'])External\1', re.I)
_ATTR = {name: re.compile(rb'\b' + name + rb'\s*=\s*(["\'])') for name in (b'Type', b'Target')}


def _external_relationships(rels: bytes):
    """The <Relationship> tags with TargetMode="External", in order."""
    low = rels.lower()
    floor, end = 0, -1
    pos = low.find(b'targetmode')
    while pos != -1:
        if end < pos:
            end = low.find(b'>', pos)
            if end == -1:
                return  # no tag closes after here
        lt = low.find(b'<', pos, end)
        if lt != -1:  # a new tag opens before this one closes
            floor = lt
            pos = low.find(b'targetmode', lt)
            continue
        start = low.rfind(b'<', floor, pos)
        if start != -1:
            tag = rels[start:end + 1]
            if _REL_START.match(tag) and _REL_EXTERNAL.search(tag):
                yield tag
        floor = end + 1
        pos = low.find(b'targetmode', floor)


def _attr(tag: bytes, name: bytes) -> Optional[bytes]:
    """The first ``name="..."`` (or ``name='...'``) value in one tag, or None."""
    m = _ATTR[name].search(tag)
    if not m:
        return None
    close = tag.find(m.group(1), m.end())
    return tag[m.end():close] if close != -1 else None


class TemplateRejected(ValueError):
    """The upload isn't an acceptable Word template; the message says why."""


@dataclass
class ValidationResult:
    ok: bool                       # renders against the sample context
    error: Optional[str] = None    # the runtime problem (stored as a warning)
    warnings: list[str] = field(default_factory=list)

    @property
    def stored_error(self) -> Optional[str]:
        """What goes in ``validation_error``: the render problem and any
        package warnings, or None when the template is clean."""
        parts = ([self.error] if self.error else []) + self.warnings
        return '\n'.join(parts)[:4000] if parts else None


def check_package(data: bytes, filename: Optional[str], max_bytes: int) -> list[str]:
    """Raise TemplateRejected unless ``data`` is an acceptable .docx.
    Returns package-level warnings (external references). Blocking (it
    reads the package): call from a worker thread."""
    name = (filename or '').strip().lower()
    if name.endswith(('.docm', '.dotm')):
        raise TemplateRejected('Macro-enabled documents (.docm / .dotm) are not accepted. Save the template as a .docx.')
    if not name.endswith('.docx'):
        raise TemplateRejected('Upload a Word document with the .docx extension.')
    if len(data) > max_bytes:
        raise TemplateRejected(f'The template is larger than the {max_bytes // (1024 * 1024)} MB limit.')
    if not data.startswith(b'PK\x03\x04'):
        raise TemplateRejected('This is not a .docx file (it is not a ZIP package).')
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, ValueError, OSError):
        raise TemplateRejected('This is not a .docx file (the ZIP package is damaged).')
    if len(infos) > MAX_MEMBERS:
        raise TemplateRejected(f'The package has more than {MAX_MEMBERS} parts.')
    if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED_BYTES:
        raise TemplateRejected('The package expands to more than '
                               f'{MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB; it is not accepted.')
    names = {i.filename for i in infos}
    for i in infos:
        if i.flag_bits & 0x1:
            raise TemplateRejected('Encrypted (password-protected) documents are not accepted.')
        if i.filename.startswith('/') or '..' in i.filename.split('/'):
            raise TemplateRejected('The package contains an invalid part name.')
        if _MACRO_NAMES.search(i.filename):
            raise TemplateRejected('The document contains macros (a VBA project). Remove them and save as a .docx.')
    if '[Content_Types].xml' not in names or 'word/document.xml' not in names:
        raise TemplateRejected('This is not a Word document (no WordprocessingML main part).')
    try:
        types = zf.read('[Content_Types].xml')
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        raise TemplateRejected('The package could not be read.')
    if _MACRO_TYPES.search(types.decode('utf-8', 'replace')):
        raise TemplateRejected('The document is macro-enabled. Save it as a plain .docx (Word Document).')
    if _DOCX_MAIN.encode() not in types:
        raise TemplateRejected('The main part is not a Word document (a template .dotx or another '
                               'format?). Save it as a .docx (Word Document).')

    # External references: Word may try to reach them when the generated
    # report is opened (an attachedTemplate on a share, a linked picture).
    # Hyperlinks are fine. Not fatal: most come from the author's own machine.
    warnings = []
    seen = set()
    for n in names:
        if not n.endswith('.rels'):
            continue
        try:
            rels = zf.read(n)
        except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
            continue
        for tag in _external_relationships(rels):
            t = _attr(tag, b'Type')
            kind = t.decode('utf-8', 'replace').rsplit('/', 1)[-1] if t else 'unknown'
            if kind == 'hyperlink':
                continue
            target = _attr(tag, b'Target')
            tgt = target.decode('utf-8', 'replace')[:120] if target is not None else ''
            key = (kind, tgt)
            if key not in seen:
                seen.add(key)
                warnings.append(f'External reference ({kind}): {tgt}. Word may try to reach it when the '
                                'report is opened; remove it from the template if that is not intended.')
    return warnings[:10]


# A marking field in the text of a part, once its XML tags are stripped
# (Word splits a {{ ... }} across runs): marking.banner, f.mark, s.mark_level...
_MARKING_FIELD = re.compile(rb'\bmarking\.|\.mark(?:_level)?\b')
_TAG = re.compile(rb'<[^<>]*>')  # stops at the next '<': linear
_TEXT_PARTS = re.compile(r'^word/(?:document|header\d*|footer\d*)\.xml$')


def _has_marking_fields(zf: zipfile.ZipFile, names) -> bool:
    for n in names:
        if not _TEXT_PARTS.match(n):
            continue
        try:
            text = _TAG.sub(b'', zf.read(n))
        except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
            continue
        if _MARKING_FIELD.search(text):
            return True
    return False


def template_has_marking_fields(data: bytes) -> bool:
    """Whether a .docx template prints any marking field (the built-in
    starter when ``data`` is empty). Blocking: call from a worker thread."""
    if not data:
        from utils.reports.word.generator import starter_template_bytes
        data = starter_template_bytes()
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        return _has_marking_fields(zf, zf.namelist())
    except (zipfile.BadZipFile, ValueError, OSError):
        return True  # not ours to judge here; the render reports it


_BODY_FIELD = re.compile(rb'\.body\b')


def template_prints_block_bodies(data: bytes) -> bool:
    """Whether a .docx template prints the layout's other blocks (a
    ``sections[].body`` field, as the starter does: key facts, detection
    results, document control ...). The built-in starter when ``data`` is
    empty. Blocking: call from a worker thread."""
    if not data:
        from utils.reports.word.generator import starter_template_bytes
        data = starter_template_bytes()
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        for n in zf.namelist():
            if n == 'word/document.xml' and _BODY_FIELD.search(_TAG.sub(b'', zf.read(n))):
                return True
        return False
    except (zipfile.BadZipFile, ValueError, OSError, KeyError, RuntimeError):
        return True  # not ours to judge here; the render reports it


def sample_images() -> dict:
    """The images the sample context refers to: one small PNG."""
    from PIL import Image
    from utils.reports.word.variables import SAMPLE_IMAGE_KEY
    buf = io.BytesIO()
    Image.new('RGB', (480, 270), (203, 213, 225)).save(buf, 'PNG')
    return {SAMPLE_IMAGE_KEY: buf.getvalue()}


def validate_template(data: bytes) -> ValidationResult:
    """Render ``data`` against the sample context. Raises TemplateRejected on
    a syntax error; returns the runtime problem otherwise (None when clean).
    Blocking: call from a worker thread."""
    from utils.reports.word.render import VALIDATE_TIMEOUT_S, DocxRenderError, render_isolated
    from utils.reports.word.variables import sample_context
    try:
        render_isolated(data, sample_context(), sample_images(), timeout=VALIDATE_TIMEOUT_S)
    except DocxRenderError as exc:
        # A template that can't parse, or that hangs or balloons on the small
        # sample, can never produce a report: refuse it. Anything else is a
        # warning the author can fix later.
        if exc.kind in ('syntax', 'timeout', 'memory'):
            raise TemplateRejected(exc.message)
        return ValidationResult(ok=False, error=exc.message)
    return ValidationResult(ok=True)
