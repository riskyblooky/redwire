"""Burn portion marks into evidence bitmaps (decision 8 of the engine design).

When a marking profile sets ``stamp_images``, the paged engine draws the mark
over the picture as text (as ReportLab's ``MarkedImage`` does today) and
also burns it into the bitmap here, so an image pulled out of the PDF still
carries its mark.

Anchor semantics follow ``utils/marking.py::MarkedImage`` and its callers:
the six corner/edge anchors (``TOP_LEFT`` … ``BOTTOM_RIGHT``) are drawn;
``CAPTION`` is not an image position; a mark whose anchors give no image
position at all is stamped ``TOP_LEFT`` (an image must carry its mark).
Each label sits on a white pad, inset from the edge, in Liberation Sans
Bold, sized in proportion to the image width (today: 7 pt on a ~468 pt
wide figure, so about 1.5% of the width) and shrunk to fit a long label.
A label that cannot fit even at the smallest size gets a white margin added
around the picture rather than being cut: a partial mark is worse than none.

Pure function, no I/O beyond the bundled font. Runs in the render child, so
failures raise ``StampError`` (a plain exception) for the caller to turn
into a caption-only entry.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Mapping, Optional

from PIL import Image, ImageDraw, ImageFont, ImageOps

from utils.reports.font_catalog import FONT_DIR
from utils.reports.tokens import normalise_hex

OVERLAY_ANCHORS = ("TOP_LEFT", "TOP_CENTER", "TOP_RIGHT",
                   "BOTTOM_LEFT", "BOTTOM_CENTER", "BOTTOM_RIGHT")
FALLBACK_ANCHOR = "TOP_LEFT"

MAX_PIXELS = 40_000_000          # design section 4.2
DEFAULT_FG = "#b91c1c"           # MarkedImage's default mark colour
FONT_FILE = FONT_DIR / "LiberationSans-Bold.ttf"

WIDTH_RATIO = 0.015              # label size per pixel of image width
MIN_SIZE = 8                     # px; smaller is not legible once printed
MAX_SIZE = 96                    # px

_FORMATS_KEPT = {"PNG": "PNG", "JPEG": "JPEG", "WEBP": "WEBP"}   # others → PNG


class StampError(ValueError):
    """The image cannot be stamped (unreadable, unsupported or too large)."""


def stamp_anchors(anchors) -> list[str]:
    """The image anchors to stamp for a profile's ``image_mark_anchors``:
    overlay anchors in profile order, without duplicates; ``TOP_LEFT`` when
    there are none (a caption-only profile)."""
    out = []
    for a in anchors or []:
        if a in OVERLAY_ANCHORS and a not in out:
            out.append(a)
    return out or [FALLBACK_ANCHOR]


def marks_for(mark: str, anchors) -> dict[str, str]:
    """``{anchor: mark}`` for one mark at a profile's anchors; {} for no mark."""
    if not mark:
        return {}
    return {a: mark for a in stamp_anchors(anchors)}


@dataclass(frozen=True)
class Placement:
    anchor: str
    text: str
    size: int                    # font size, px
    box: tuple[int, int, int, int]   # white pad (x0, y0, x1, y1), inclusive-exclusive
    origin: tuple[int, int]      # text origin for ImageDraw.text (top-left of ink box)


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_FILE), size)


def _measure(text: str, size: int) -> tuple[int, int, int, int]:
    """(width, height, x offset, y offset) of the ink box at ``size``."""
    x0, y0, x1, y1 = _font(size).getbbox(text)
    return x1 - x0, y1 - y0, x0, y0


def _normalise_marks(marks_by_anchor: Optional[Mapping[str, str]]) -> dict[str, str]:
    marks: dict[str, str] = {}
    fallback = None
    for anchor, text in (marks_by_anchor or {}).items():
        text = "" if text is None else str(text).replace("\n", " ").replace("\r", " ").strip()
        if not text:
            continue
        if anchor in OVERLAY_ANCHORS:
            marks[anchor] = text
        elif fallback is None:
            fallback = text          # CAPTION or unknown: only says "this image is marked"
    if not marks and fallback:
        marks[FALLBACK_ANCHOR] = fallback
    return marks


def plan_stamps(width: int, height: int, marks_by_anchor: Optional[Mapping[str, str]]
                ) -> tuple[tuple[int, int], tuple[int, int], list[Placement]]:
    """Where each label goes. Returns ``(canvas size, image offset on the
    canvas, placements)``; the canvas equals the image unless a label could
    not fit, in which case white margin is added. Pure geometry, no pixels."""
    marks = _normalise_marks(marks_by_anchor)
    if not marks:
        return (width, height), (0, 0), []

    base = max(MIN_SIZE, min(MAX_SIZE, round(width * WIDTH_RATIO)))

    def fits(size: int, w: int, h: int) -> bool:
        pad, inset = max(1, round(size * 0.25)), max(1, round(size * 0.4))
        rows = {a.split("_")[0] for a in marks}
        row_h = 0
        for text in marks.values():
            tw, th, _, _ = _measure(text, size)
            if tw + 2 * pad + 2 * inset > w:
                return False
            row_h = max(row_h, th + 2 * pad + inset)
        return row_h * len(rows) + inset <= h

    size = base
    while size > MIN_SIZE and not fits(size, width, height):
        size -= 1
    pad, inset = max(1, round(size * 0.25)), max(1, round(size * 0.4))
    canvas_w, canvas_h, off = width, height, (0, 0)
    if not fits(size, width, height):
        # Too small for its labels even at MIN_SIZE: put the labels in white
        # bands above / below the picture instead of over it.
        band = max(_measure(t, size)[1] for t in marks.values()) + 2 * pad + 2 * inset
        need_w = max(_measure(t, size)[0] for t in marks.values()) + 2 * pad + 2 * inset
        top = any(a.startswith("TOP") for a in marks)
        bottom = any(a.startswith("BOTTOM") for a in marks)
        canvas_w = max(width, need_w)
        canvas_h = height + band * top + band * bottom
        off = ((canvas_w - width) // 2, band if top else 0)
    placements = []
    for anchor in OVERLAY_ANCHORS:                  # fixed order: deterministic output
        if anchor not in marks:
            continue
        text = marks[anchor]
        tw, th, ox, oy = _measure(text, size)
        vert, horiz = anchor.split("_")
        bw, bh = tw + 2 * pad, th + 2 * pad
        if horiz == "LEFT":
            bx = inset
        elif horiz == "RIGHT":
            bx = canvas_w - inset - bw
        else:
            bx = (canvas_w - bw) // 2
        by = inset if vert == "TOP" else canvas_h - inset - bh
        placements.append(Placement(anchor, text, size, (bx, by, bx + bw, by + bh),
                                    (bx + pad - ox, by + pad - oy)))
    return (canvas_w, canvas_h), off, placements


def stamp_image(data: bytes, marks_by_anchor: Optional[Mapping[str, str]], *,
                color: Optional[str] = None, max_pixels: int = MAX_PIXELS) -> bytes:
    """``data`` with each mark burned in at its anchor.

    ``marks_by_anchor`` maps an anchor to the mark text (``marks_for`` builds
    it from a mark and the profile's anchors). ``color`` is the mark's colour
    (hex; else MarkedImage's red). PNG stays PNG, JPEG stays JPEG (quality
    90), WebP stays WebP; GIF and BMP become PNG (first frame). EXIF
    rotation is applied so the mark lands on the corner the reader sees.
    No marks → the input is returned unchanged. Raises ``StampError``."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise StampError("no image data")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            w, h = probe.size
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise StampError("unreadable image") from exc
    if fmt not in ("PNG", "JPEG", "WEBP", "GIF", "BMP"):
        raise StampError(f"unsupported image format {fmt!r}")
    if w <= 0 or h <= 0 or w * h > max_pixels:
        raise StampError(f"image of {w}x{h} pixels is over the {max_pixels // 1_000_000} MP cap")
    if not _normalise_marks(marks_by_anchor):
        return bytes(data)

    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            icc = im.info.get("icc_profile")
            im = ImageOps.exif_transpose(im)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise StampError("unreadable image") from exc

    out_fmt = _FORMATS_KEPT.get(fmt, "PNG")
    has_alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    mode = "RGBA" if (has_alpha and out_fmt != "JPEG") else "RGB"
    im = im.convert(mode)

    (cw, ch), (ox, oy), placements = plan_stamps(im.width, im.height, marks_by_anchor)
    if (cw, ch) != im.size:
        canvas = Image.new(mode, (cw, ch), (255, 255, 255, 255) if mode == "RGBA" else (255, 255, 255))
        canvas.paste(im, (ox, oy))
        im = canvas

    fg = normalise_hex(color) or DEFAULT_FG
    draw = ImageDraw.Draw(im)
    for p in placements:
        draw.rectangle((p.box[0], p.box[1], p.box[2] - 1, p.box[3] - 1), fill="#ffffff")
        draw.text(p.origin, p.text, font=_font(p.size), fill=fg)

    buf = io.BytesIO()
    kw = {"icc_profile": icc} if icc else {}
    if out_fmt == "JPEG":
        im.save(buf, "JPEG", quality=90, **kw)
    elif out_fmt == "WEBP":
        im.save(buf, "WEBP", quality=90, **kw)
    else:
        im.save(buf, "PNG", **kw)
    return buf.getvalue()
