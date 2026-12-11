"""Integrity and provenance for generated reports.

Three levels, cheapest first (docs/html-report-review.md § 4.10):

1. **Recorded hash.** The SHA-256 of every generated file goes in the
   ``generated_report`` activity-log entry (and the ``X-Report-SHA256``
   response header), so a recipient can be told the hash out of band.
2. **Self-described content** (HTML). The file embeds a manifest with the
   SHA-256 of its data payload; the viewer recomputes it and says whether the
   content matches. That catches damage and partial edits, not a forger.
3. **Signature** (HTML, when ``REPORT_SIGNING_KEY`` is set). An Ed25519
   signature over the whole file, carried in a ``<meta name="redwire-signature">``
   whose signature field is zero-filled while signing — so it covers every
   byte except itself. Only this level proves origin; check it with
   ``scripts/verify_html_report.py`` and the key from
   ``GET /reports/signing-key``.

``REPORT_SIGNING_KEY`` is the base64 of a 32-byte Ed25519 private seed:

    python3 -c "import os,base64; print(base64.b64encode(os.urandom(32)).decode())"

Treat it like ``VAULT_ENCRYPTION_KEY``: a leaked key lets anyone sign reports
as you; a lost one only means new reports are signed with a new key id.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import logging
import os
import re
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

SIG_LEN = 88                     # base64 of a 64-byte Ed25519 signature
SIG_PLACEHOLDER = '0' * SIG_LEN
SIG_META_RE = re.compile(
    r'<meta name="redwire-signature" content="ed25519 ([0-9a-f]{16}) ([A-Za-z0-9+/=]{%d})">' % SIG_LEN)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@functools.lru_cache(maxsize=1)
def _signing_key():
    """The configured Ed25519 key, or None. A malformed key is an operator
    error: logged loudly, and reports go out unsigned (their About panel says
    so) rather than failing generation."""
    raw = (os.environ.get('REPORT_SIGNING_KEY') or '').strip()
    if not raw:
        return None
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        seed = base64.b64decode(raw, validate=True)
        if len(seed) != 32:
            raise ValueError(f'expected 32 bytes, got {len(seed)}')
        return Ed25519PrivateKey.from_private_bytes(seed)
    except (ValueError, TypeError):
        logger.error('REPORT_SIGNING_KEY is not the base64 of a 32-byte Ed25519 seed; '
                   'HTML reports are generated unsigned', exc_info=True)
        return None


def _public_raw(key) -> bytes:
    from cryptography.hazmat.primitives import serialization
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id_for(public_raw: bytes) -> str:
    return sha256_hex(public_raw)[:16]


def signing_key_id() -> Optional[str]:
    key = _signing_key()
    return key_id_for(_public_raw(key)) if key else None


def public_key_info() -> Optional[dict]:
    key = _signing_key()
    if not key:
        return None
    from cryptography.hazmat.primitives import serialization
    raw = _public_raw(key)
    pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                        serialization.PublicFormat.SubjectPublicKeyInfo).decode('ascii')
    return {'algorithm': 'Ed25519', 'key_id': key_id_for(raw),
            'public_key': base64.b64encode(raw).decode('ascii'), 'public_key_pem': pem}


def sign_html(document: str, anchor: str) -> Tuple[str, Optional[str]]:
    """Insert the signature meta after ``anchor`` and sign the file.
    Returns (document, key_id); unchanged and None without a key."""
    key = _signing_key()
    if not key:
        return document, None
    kid = key_id_for(_public_raw(key))
    i = document.index(anchor) + len(anchor)
    slot = f'<meta name="redwire-signature" content="ed25519 {kid} {SIG_PLACEHOLDER}">'
    unsigned = document[:i] + '\n' + slot + document[i:]
    sig = base64.b64encode(key.sign(unsigned.encode('utf-8'))).decode('ascii')
    assert len(sig) == SIG_LEN
    return unsigned.replace(slot, slot.replace(SIG_PLACEHOLDER, sig), 1), kid


def verify_html(data: bytes, public_raw: bytes) -> Tuple[bool, str]:
    """Check an HTML report's embedded signature against a public key.
    Returns (ok, reason)."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    text = data.decode('utf-8')
    found = SIG_META_RE.findall(text)
    if not found:
        return False, 'the file carries no signature'
    if len(found) > 1:
        return False, 'the file carries more than one signature'
    kid, sig = found[0]
    if kid != key_id_for(public_raw):
        return False, f'signed with key {kid}, not the key given ({key_id_for(public_raw)})'
    unsigned = SIG_META_RE.sub(lambda m: m.group(0).replace(m.group(2), SIG_PLACEHOLDER), text, count=1)
    try:
        Ed25519PublicKey.from_public_bytes(public_raw).verify(base64.b64decode(sig), unsigned.encode('utf-8'))
    except InvalidSignature:
        return False, 'the signature does not match the file: it was changed after signing'
    return True, f'signed by key {kid}'
