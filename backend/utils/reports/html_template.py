"""The interactive HTML report's viewer, assembled from its sources.

``report_templates/interactive/`` holds the viewer as ordinary files —
``report.html`` (markup with placeholders), ``report.css``, ``report.js``,
the woff2 fonts and the logo — so a change to it is a readable diff. This
module inlines them into one self-contained page (fonts and logo as data:
URIs); the generator then injects the report payload and computes the CSP
hash over the final script.
"""
from __future__ import annotations

import base64
import functools
import os

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            'report_templates', 'interactive')

# (family, weight or weight range, file). One file may serve a weight range.
FONT_FACES = (
    ('Archivo', '700 800', 'archivo-700-800.woff2'),
    ('IBM Plex Mono', '400', 'ibm-plex-mono-400.woff2'),
    ('IBM Plex Mono', '500', 'ibm-plex-mono-500.woff2'),
    ('IBM Plex Sans', '400 700', 'ibm-plex-sans-400-700.woff2'),
)


def _read(name: str, binary: bool = False):
    path = os.path.join(TEMPLATE_DIR, name)
    with open(path, 'rb' if binary else 'r', **({} if binary else {'encoding': 'utf-8'})) as fh:
        return fh.read()


def _b64(name: str) -> str:
    return base64.b64encode(_read(name, binary=True)).decode('ascii')


@functools.lru_cache(maxsize=1)
def assembled_template() -> str:
    """The viewer page with everything inlined; ``/*__REPORT_DATA__*/`` marks
    where the generator puts the payload."""
    faces = '\n'.join(
        f"@font-face{{font-family:'{fam}';font-style:normal;font-weight:{w};font-display:swap;"
        f"src:url(data:font/woff2;base64,{_b64('fonts/' + fn)}) format('woff2')}}"
        for fam, w, fn in FONT_FACES)
    page = _read('report.html')
    for marker, value in (('__LOGO_DATA_URI__', 'data:image/png;base64,' + _b64('logo.png')),
                          ('__FONT_FACES__', '\n' + faces + '\n'),
                          ('__REPORT_CSS__', _read('report.css')),
                          ('__REPORT_JS__', _read('report.js'))):
        assert page.count(marker) == 1, marker
        page = page.replace(marker, value)
    return page
