"""The diagonal "DRAFT" watermark on every page of a draft PDF report.

Drawn as vector outlines (the word in Liberation Sans Bold, the report's
bundled sans; SIL OFL 1.1), not as text: a client copying text out of a
draft, a screen reader, and the report tests' text extraction never meet a
stray "DRAFT" between the words of the page. It is painted from the page
callbacks before the page's content, light and translucent, so everything
on the page (text, tables, the classification banner) sits over it.
"""
from __future__ import annotations

import math

from reportlab.lib import colors

# The outline data is shared with the paged engine's SVG watermark.
from utils.reports.draft_outline import _CAP_HEIGHT, _OUTLINE, _UNITS_WIDE  # noqa: E402,F401


def _ops():
    toks = _OUTLINE.split()
    i = 0
    while i < len(toks):
        op = toks[i]
        n = {'M': 2, 'L': 2, 'C': 6, 'Z': 0}[op]
        yield op, [float(v) for v in toks[i + 1:i + 1 + n]]
        i += 1 + n


def draw_draft_watermark(canv, page_w: float, page_h: float, color: str = '#94A3B8',
                         alpha: float = 0.16) -> None:
    """Paint "DRAFT" corner to corner across the page."""
    angle = math.degrees(math.atan2(page_h, page_w))
    diag = math.hypot(page_w, page_h)
    scale = diag * 0.62 / _UNITS_WIDE
    canv.saveState()
    canv.translate(page_w / 2.0, page_h / 2.0)
    canv.rotate(angle)
    canv.scale(scale, scale)
    canv.translate(-_UNITS_WIDE / 2.0, -_CAP_HEIGHT / 2.0)
    canv.setFillColor(colors.HexColor(color))
    canv.setFillAlpha(alpha)
    p = canv.beginPath()
    for op, a in _ops():
        if op == 'M':
            p.moveTo(*a)
        elif op == 'L':
            p.lineTo(*a)
        elif op == 'C':
            p.curveTo(*a)
        else:
            p.close()
    # Counters (the holes in D, R, A) by the even-odd rule.
    canv.drawPath(p, fill=1, stroke=0, fillMode=0)
    canv.restoreState()
