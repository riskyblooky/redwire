"""The draft watermark as an SVG page background.

"DRAFT" is drawn from the glyph outlines the ReportLab engine uses
(``utils/reports/draft_outline.py``), not as text: copying text out of a
draft, a screen reader and the tests' text extraction never meet a stray
word. The SVG's view box is the page in points and the page background is
stretched to it, so the word sits corner to corner, as in the old engine.
It is served to WeasyPrint as ``rw-internal:draft.svg`` by the job fetcher.
"""
from __future__ import annotations

import math

from utils.reports.draft_outline import _CAP_HEIGHT, _UNITS_WIDE, svg_path_data

# Page sizes in points.
PAGE_PT = {'letter': (612.0, 792.0), 'a4': (595.28, 841.89)}


def draft_svg(page_size: str = 'letter', color: str = '#94A3B8', alpha: float = 0.16) -> bytes:
    w, h = PAGE_PT.get(page_size, PAGE_PT['letter'])
    angle = math.degrees(math.atan2(h, w))
    scale = math.hypot(w, h) * 0.62 / _UNITS_WIDE
    # Font units are y-up; SVG is y-down, hence the rotation sign and the
    # flipped y scale. Counters (the holes in D, R, A) by the even-odd rule.
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.2f} {h:.2f}" '
        f'width="{w:.2f}" height="{h:.2f}" preserveAspectRatio="none">'
        f'<path fill="{color}" fill-opacity="{alpha}" fill-rule="evenodd" '
        f'transform="translate({w / 2:.2f} {h / 2:.2f}) rotate({-angle:.3f}) scale({scale:.6f} {-scale:.6f}) '
        f'translate({-_UNITS_WIDE / 2:.1f} {-_CAP_HEIGHT / 2:.1f})" d="{svg_path_data()}"/></svg>'
    ).encode('ascii')
