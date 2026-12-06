#!/usr/bin/env python3
"""Check a RedWire HTML report.

    python3 verify_html_report.py Report_Acme.html
    python3 verify_html_report.py Report_Acme.html --key <base64 public key or PEM file>
    python3 verify_html_report.py Report_Acme.html --sha256 <hash you were given>

Checks, in order:
  * the file's SHA-256 (against --sha256 when given; RedWire records it in the
    engagement's activity log for every generated report);
  * the embedded manifest's payload hash — the report data is intact
    (detects damage or a partial edit, not a deliberate forgery);
  * the Ed25519 signature over the whole file, with --key — the only check
    that proves the file came from the RedWire instance holding that key.
    Get the key from GET /api/reports/signing-key on that instance.

Needs Python 3.8+; the signature check also needs `pip install cryptography`.
Standalone on purpose: a report's recipient doesn't have RedWire's code.
Exit status 0 when every check that ran passed, 1 otherwise.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import sys

SIG_LEN = 88
SIG_META_RE = re.compile(
    r'<meta name="redwire-signature" content="ed25519 ([0-9a-f]{16}) ([A-Za-z0-9+/=]{%d})">' % SIG_LEN)
PAYLOAD_RE = re.compile(r'window\.__REPORT__ = (.*?);\nwindow\.__MANIFEST__ = (.*?);\n', re.S)


def load_key(arg):
    if os.path.exists(arg):
        from cryptography.hazmat.primitives import serialization
        with open(arg, 'rb') as fh:
            pem = fh.read()
        key = serialization.load_pem_public_key(pem)
        return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    raw = base64.b64decode(arg.strip(), validate=True)
    if len(raw) != 32:
        raise SystemExit('--key: expected a 32-byte Ed25519 public key (base64) or a PEM file')
    return raw


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('file')
    ap.add_argument('--key', help='signing public key: base64 (as GET /api/reports/signing-key returns) or a PEM file')
    ap.add_argument('--sha256', help='the file hash you were given out of band')
    a = ap.parse_args()

    data = open(a.file, 'rb').read()
    text = data.decode('utf-8')
    ok = True

    file_hash = hashlib.sha256(data).hexdigest()
    print(f'file SHA-256   {file_hash}')
    if a.sha256:
        same = a.sha256.strip().lower() == file_hash
        ok &= same
        print(f'  {"OK" if same else "FAIL"}: {"matches" if same else "does not match"} the hash given')

    m = PAYLOAD_RE.search(text)
    if not m:
        print('manifest       FAIL: no RedWire report data found (not a RedWire HTML report, or one from before 2.2)')
        return 1
    manifest = json.loads(m.group(2))
    print(f'report id      {manifest.get("report_id")}')
    print(f'generated      {manifest.get("generated_at")} by {manifest.get("generator")}')
    print(f'engagement     {manifest.get("engagement")} ({manifest.get("client")})')
    payload_hash = hashlib.sha256(m.group(1).encode('utf-8')).hexdigest()
    same = payload_hash == manifest.get('payload_sha256')
    ok &= same
    print(f'content        {"OK: report data matches its manifest" if same else "FAIL: report data does not match its manifest"}')

    found = SIG_META_RE.findall(text)
    kid = manifest.get('signing_key_id')
    if not found:
        print('signature      none (the generating instance has no REPORT_SIGNING_KEY)')
        if a.key:
            ok = False
            print('  FAIL: --key given but the file is not signed')
    elif not a.key:
        print(f'signature      present, key {found[0][0]} — pass --key to check it')
    else:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        pub = load_key(a.key)
        want = hashlib.sha256(pub).hexdigest()[:16]
        if len(found) != 1:
            ok = False
            print('signature      FAIL: more than one signature in the file')
        elif found[0][0] != want or (kid and kid != want):
            ok = False
            print(f'signature      FAIL: signed with key {found[0][0]}, not the key given ({want})')
        else:
            sig = found[0][1]
            unsigned = SIG_META_RE.sub(lambda mm: mm.group(0).replace(mm.group(2), '0' * SIG_LEN), text, count=1)
            try:
                Ed25519PublicKey.from_public_bytes(pub).verify(base64.b64decode(sig), unsigned.encode('utf-8'))
                print(f'signature      OK: the whole file is as signed by key {want}')
            except InvalidSignature:
                ok = False
                print('signature      FAIL: the file was changed after it was signed')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
