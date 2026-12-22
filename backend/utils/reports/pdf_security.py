"""PDF password protection, shared by both PDF engines.

AES-256 (standard security handler revision 6, PDF 2.0 / ISO 32000-2),
applied to the finished file with pypdf. Cloning keeps the outline, links,
document properties and (for the paged engine's tagged PDF) the structure
tree, language and XMP metadata. The owner password is random and thrown
away.

Permissions (``PERMISSIONS``): whoever opens the file may do everything
they could with an unprotected copy. Above all a password must never lock
out assistive technology (docs/report-engine-weasyprint.md 7.5, PDF/UA-1
7.16): "extract for accessibility" (bit 10) and "copy / extract" (bit 5)
are set, as are printing and the reserved bits. Spelled out rather than
left to pypdf's default so that a change there cannot take them away
(``tests/test_paged_accessibility.py`` reads them back). No database or
rendering library: the paged engine's render process calls it.
"""
from __future__ import annotations

import io
import secrets


def permissions():
    """The /P value: every permission, including bits 5 (copy and extract
    text and graphics) and 10 (extract for accessibility)."""
    from pypdf.constants import UserAccessPermissions as U
    return U.all()


# The bits a password must never clear (ISO 32000-1 table 22).
EXTRACT_BIT = 1 << 4          # bit 5
ACCESSIBILITY_BIT = 1 << 9    # bit 10


def encrypt_pdf(pdf: bytes, password: str) -> bytes:
    """``pdf`` encrypted to open with ``password``."""
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    writer.encrypt(user_password=password,
                   owner_password=secrets.token_urlsafe(32),
                   permissions_flag=permissions(),
                   algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
