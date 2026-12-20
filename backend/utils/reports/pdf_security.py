"""PDF password protection, shared by both PDF engines.

AES-256 (standard security handler revision 6, PDF 2.0 / ISO 32000-2),
applied to the finished file with pypdf. Cloning keeps the outline, links,
document properties and (for the paged engine's tagged PDF) the structure
tree. The owner password is random and thrown away; printing and copying
stay allowed for whoever opens the file, so a password never locks out
assistive technology. No database or rendering library: the paged engine's
render process calls it.
"""
from __future__ import annotations

import io
import secrets


def encrypt_pdf(pdf: bytes, password: str) -> bytes:
    """``pdf`` encrypted to open with ``password``."""
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    writer.encrypt(user_password=password,
                   owner_password=secrets.token_urlsafe(32),
                   algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
