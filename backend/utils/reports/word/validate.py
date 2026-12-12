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
_EXTERNAL_REL = re.compile(rb'<Relationship\b[^>]*\bTargetMode="External"[^>]*>', re.I)
_REL_TYPE = re.compile(rb'\bType="([^"]+)"')
_REL_TARGET = re.compile(rb'\bTarget="([^"]*)"')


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
    Returns package-level warnings (external references)."""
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
        for m in _EXTERNAL_REL.finditer(rels):
            tag = m.group(0)
            t = _REL_TYPE.search(tag)
            kind = t.group(1).decode('utf-8', 'replace').rsplit('/', 1)[-1] if t else 'unknown'
            if kind == 'hyperlink':
                continue
            target = _REL_TARGET.search(tag)
            tgt = target.group(1).decode('utf-8', 'replace')[:120] if target else ''
            key = (kind, tgt)
            if key not in seen:
                seen.add(key)
                warnings.append(f'External reference ({kind}): {tgt}. Word may try to reach it when the '
                                'report is opened; remove it from the template if that is not intended.')
    return warnings[:10]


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
