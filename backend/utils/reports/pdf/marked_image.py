"""``MarkedImage``: a ReportLab image that overprints a classification mark.

Moved out of ``utils/marking.py`` so the marking engine has no rendering
dependency; deleted with the rest of ``pdf/`` when ReportLab goes.
"""
from reportlab.lib import colors
from reportlab.platypus import Image

from utils.marking import OVERLAY_ANCHORS


class MarkedImage(Image):
    """An Image flowable that overprints a classification token at one or more
    corner/edge anchors after drawing the bitmap."""

    def __init__(self, *args, mark_text: str = "", anchors=None,
                 mark_fg: str = "#B91C1C", **kwargs):
        super().__init__(*args, **kwargs)
        self._mark_text = mark_text or ""
        self._anchors = [a for a in (anchors or []) if a in OVERLAY_ANCHORS]
        self._mark_fg = mark_fg

    def draw(self):
        Image.draw(self)
        if not self._mark_text or not self._anchors:
            return
        c = self.canv
        font, size, pad = "Helvetica-Bold", 7, 3
        w, h = self.drawWidth, self.drawHeight
        tw = c.stringWidth(self._mark_text, font, size)
        th = size
        c.saveState()
        c.setFont(font, size)
        for anchor in self._anchors:
            vert, horiz = anchor.split("_")
            if horiz == "LEFT":
                x = pad
            elif horiz == "RIGHT":
                x = w - tw - pad
            else:
                x = (w - tw) / 2.0
            y = (h - th - pad) if vert == "TOP" else pad
            # White pad box behind the text for legibility over any image.
            c.setFillColor(colors.white)
            c.rect(x - 1.5, y - 1.5, tw + 3, th + 3, fill=1, stroke=0)
            c.setFillColor(colors.HexColor(self._mark_fg))
            c.drawString(x, y, self._mark_text)
        c.restoreState()
