"""Bundled Unicode fonts for the PDF report, and per-character fallback.

The standard PDF fonts (Helvetica, Times, Courier) only cover Latin-1, so
"Łódź" or "Київ" printed as boxes. The report now embeds TrueType fonts
from ``utils/reports/fonts``:

- Liberation Sans / Serif / Mono (SIL OFL 1.1) stand in for the theme's
  Helvetica / Times-Roman / Courier. They are metric-compatible with them,
  so layout and page breaks barely move, and they cover Latin, Greek and
  Cyrillic.
- DejaVu Sans (Bitstream Vera licence) is the fallback for symbols the
  Liberation fonts lack (✓ ✗ ☐ ☑ ⋯ ⇒ and similar).
- CJK uses ReportLab's built-in CID fonts (HeiseiKakuGo-W5, STSong-Light,
  MSung-Light, HYGothic-Medium). They are not embedded: the viewer supplies
  the glyphs, which every mainstream viewer does (Acrobat, Chrome, Firefox,
  macOS Preview). Embedding a CJK TrueType font would add 4 to 15 MB to
  the image for a rare case, and Noto CJK is CFF-based, which ReportLab
  can't embed.

``fallback_markup`` wraps runs a font lacks in ``<font name=...>`` inside
Paragraph markup; ``Paragraph`` here applies it, so every module builds
paragraphs from this module rather than from reportlab.platypus.
``draw_string`` and ``label_strings`` do the same for text drawn straight
on the canvas and for chart / graph labels.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph as _RLParagraph

FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"

SANS, SANS_B, SANS_I, SANS_BI = "RW-Sans", "RW-Sans-Bold", "RW-Sans-Italic", "RW-Sans-BoldItalic"
SERIF, SERIF_B, SERIF_I, SERIF_BI = "RW-Serif", "RW-Serif-Bold", "RW-Serif-Italic", "RW-Serif-BoldItalic"
MONO, MONO_B = "RW-Mono", "RW-Mono-Bold"
SYMBOL = "RW-Symbol"

_FILES = {
    SANS: "LiberationSans-Regular.ttf", SANS_B: "LiberationSans-Bold.ttf",
    SANS_I: "LiberationSans-Italic.ttf", SANS_BI: "LiberationSans-BoldItalic.ttf",
    SERIF: "LiberationSerif-Regular.ttf", SERIF_B: "LiberationSerif-Bold.ttf",
    SERIF_I: "LiberationSerif-Italic.ttf", SERIF_BI: "LiberationSerif-BoldItalic.ttf",
    MONO: "LiberationMono-Regular.ttf", MONO_B: "LiberationMono-Bold.ttf",
    SYMBOL: "DejaVuSans.ttf",
}

# (regular, bold, italic, bold italic) per family. Mono has no italic face
# bundled (code is never italic); it maps to the upright one.
_FAMILIES = {
    SANS: (SANS, SANS_B, SANS_I, SANS_BI),
    SERIF: (SERIF, SERIF_B, SERIF_I, SERIF_BI),
    MONO: (MONO, MONO_B, MONO, MONO_B),
    SYMBOL: (SYMBOL,) * 4,
}

# The theme stores a standard PDF font name; map each to its bundled face.
_STANDARD = {
    "Helvetica": SANS, "Helvetica-Bold": SANS_B, "Helvetica-Oblique": SANS_I, "Helvetica-BoldOblique": SANS_BI,
    "Times-Roman": SERIF, "Times-Bold": SERIF_B, "Times-Italic": SERIF_I, "Times-BoldItalic": SERIF_BI,
    "Courier": MONO, "Courier-Bold": MONO_B, "Courier-Oblique": MONO, "Courier-BoldOblique": MONO_B,
}

_FAMILY_OF = {face: fam for fam, faces in _FAMILIES.items() for face in faces}

CJK_JA, CJK_ZH_S, CJK_ZH_T, CJK_KO = "HeiseiKakuGo-W5", "STSong-Light", "MSung-Light", "HYGothic-Medium"
_CID = (CJK_JA, CJK_ZH_S, CJK_ZH_T, CJK_KO)

_lock = threading.Lock()
_registered = False
_primary_cmap: dict = {}
_symbol_cmap: dict = {}


def register_fonts() -> None:
    """Register the bundled fonts with ReportLab (once per process)."""
    global _registered, _primary_cmap, _symbol_cmap
    if _registered:
        return
    with _lock:
        if _registered:
            return
        for name, filename in _FILES.items():
            pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / filename)))
        for fam, (n, b, i, bi) in _FAMILIES.items():
            pdfmetrics.registerFontFamily(fam, normal=n, bold=b, italic=i, boldItalic=bi)
        for cid in _CID:
            pdfmetrics.registerFont(UnicodeCIDFont(cid))
            pdfmetrics.registerFontFamily(cid, normal=cid, bold=cid, italic=cid, boldItalic=cid)
        _primary_cmap = pdfmetrics.getFont(SANS).face.charToGlyph
        _symbol_cmap = pdfmetrics.getFont(SYMBOL).face.charToGlyph
        _registered = True


def pdf_font(name: str | None) -> str:
    """The bundled face for a theme / standard font name (unknown → sans)."""
    register_fonts()
    if name in _FAMILY_OF or name in _CID:
        return name
    return _STANDARD.get(name or "Helvetica", SANS)


def bold_font(name: str | None) -> str:
    """Bold face of the family a font name belongs to."""
    face = pdf_font(name)
    fam = _FAMILY_OF.get(face, SANS)
    return _FAMILIES[fam][1]


# ── Per-character fallback ─────────────────────────────────────────────

def _is_cjk(cp: int) -> bool:
    return (0x1100 <= cp <= 0x11FF or 0x2E80 <= cp <= 0x2FDF or 0x3000 <= cp <= 0x9FFF
            or 0xA960 <= cp <= 0xA97F or 0xAC00 <= cp <= 0xD7AF or 0xF900 <= cp <= 0xFAFF
            or 0xFE30 <= cp <= 0xFE4F or 0xFF00 <= cp <= 0xFFEF or 0x20000 <= cp <= 0x2FA1F)


def _cjk_font(run: str) -> str:
    """A CID font for a run of CJK text: Korean for Hangul, Japanese for kana
    or anything JIS can encode, else Simplified / Traditional Chinese."""
    if any(0xAC00 <= ord(c) <= 0xD7AF or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in run):
        return CJK_KO
    if any(0x3040 <= ord(c) <= 0x30FF for c in run):
        return CJK_JA
    for codec, font in (("shift_jis_2004", CJK_JA), ("gbk", CJK_ZH_S), ("big5hkscs", CJK_ZH_T)):
        try:
            run.encode(codec)
            return font
        except UnicodeEncodeError:
            continue
    return CJK_JA


def _char_class(ch: str):
    cp = ord(ch)
    if cp < 0x80 or ch.isspace() or cp in _primary_cmap:
        return None
    if _is_cjk(cp):
        return "cjk"
    if cp in _symbol_cmap:
        return SYMBOL
    return None


def text_runs(text: str, base: str) -> list[tuple[str, str]]:
    """Split plain text into (font, chunk) runs: ``base`` where it has the
    glyphs, the symbol or a CJK font where it doesn't."""
    register_fonts()
    if text.isascii():
        return [(base, text)] if text else []
    runs: list[list] = []
    for ch in text:
        cls = _char_class(ch)
        if runs and runs[-1][0] == cls:
            runs[-1][1].append(ch)
        else:
            runs.append([cls, [ch]])
    out = []
    for cls, chars in runs:
        chunk = "".join(chars)
        font = base if cls is None else (_cjk_font(chunk) if cls == "cjk" else cls)
        out.append((font, chunk))
    return out


_TAG = re.compile(r"(<[^>]*>)")
_NUM_ENT = re.compile(r"&#(x[0-9a-fA-F]+|[0-9]+);")


def _decode_entity(m: re.Match) -> str:
    v = m.group(1)
    try:
        ch = chr(int(v[1:], 16) if v[0] in "xX" else int(v))
    except (ValueError, OverflowError):
        return m.group(0)
    # Characters that are markup keep their entity form.
    return m.group(0) if ch in "<>&\"'" or ord(ch) < 0x20 else ch


def _wrap_segment(seg: str) -> str:
    out = []
    for font, chunk in text_runs(seg, ""):
        out.append(chunk if not font else f'<font name="{font}">{chunk}</font>')
    return "".join(out)


def fallback_markup(text):
    """Paragraph markup with every run the body fonts can't draw wrapped in
    a ``<font>`` tag naming a font that can. Tags are left untouched."""
    if not text or not isinstance(text, str) or (text.isascii() and "&#" not in text):
        return text
    register_fonts()
    parts = _TAG.split(text)
    for i in range(0, len(parts), 2):
        seg = parts[i]
        if seg and ("&#" in seg or not seg.isascii()):
            parts[i] = _wrap_segment(_NUM_ENT.sub(_decode_entity, seg))
    return "".join(parts)


def label_strings(x: float, y: float, text: str, font: str, size: float, **kw) -> list:
    """Left-anchored graphics String objects for a chart / graph label, one
    per font run, so a label mixing scripts draws every character."""
    from reportlab.graphics.shapes import String
    out = []
    for f, chunk in text_runs("" if text is None else str(text), pdf_font(font)):
        out.append(String(x, y, chunk, fontName=f, fontSize=size, **kw))
        x += pdfmetrics.stringWidth(chunk, f, size)
    return out


def draw_string(canv, x: float, y: float, text: str, font: str, size: float, align: str = "left") -> None:
    """canvas.drawString with per-run font fallback; align left / center / right."""
    text = "" if text is None else str(text)
    runs = text_runs(text, pdf_font(font))
    widths = [pdfmetrics.stringWidth(chunk, f, size) for f, chunk in runs]
    total = sum(widths)
    if align == "center":
        x -= total / 2.0
    elif align == "right":
        x -= total
    for (f, chunk), w in zip(runs, widths):
        canv.setFont(f, size)
        canv.drawString(x, y, chunk)
        x += w


class Paragraph(_RLParagraph):
    """reportlab Paragraph with ``fallback_markup`` applied to its text."""

    def __init__(self, text, style=None, *args, **kwargs):
        super().__init__(fallback_markup(text), style, *args, **kwargs)


# ── Measured fitting (text drawn straight on the canvas) ───────────────

ELLIPSIS = "…"


def text_width(text: str, font: str, size: float) -> float:
    """Width of ``text`` as ``draw_string`` draws it (per-run fallback fonts)."""
    return sum(pdfmetrics.stringWidth(chunk, f, size)
               for f, chunk in text_runs("" if text is None else str(text), pdf_font(font)))


def ellipsize(text: str, font: str, size: float, max_w: float) -> str:
    """``text`` cut to ``max_w`` points with a trailing ellipsis (unchanged when it fits)."""
    text = "" if text is None else " ".join(str(text).split())
    if text_width(text, font, size) <= max_w:
        return text
    lo, hi = 0, len(text)
    while lo < hi:  # longest prefix that fits with the ellipsis
        mid = (lo + hi + 1) // 2
        if text_width(text[:mid].rstrip() + ELLIPSIS, font, size) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ELLIPSIS) if lo else ""


def wrap_text(text: str, font: str, size: float, max_w: float) -> list[str]:
    """Greedy word wrap by measured width. A word wider than the line on its
    own is broken between characters."""
    lines: list[str] = []
    cur = ""
    for word in ("" if text is None else str(text)).split():
        cand = f"{cur} {word}" if cur else word
        if text_width(cand, font, size) <= max_w:
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = ""
        while text_width(word, font, size) > max_w and len(word) > 1:
            n = len(word) - 1
            while n > 1 and text_width(word[:n], font, size) > max_w:
                n -= 1
            lines.append(word[:n])
            word = word[n:]
        cur = word
    if cur:
        lines.append(cur)
    return lines


def fit_lines(text: str, font: str, sizes, max_w: float, max_lines: int) -> tuple[list[str], float]:
    """Wrap ``text`` at the largest of ``sizes`` (descending) that needs at
    most ``max_lines`` lines; at the smallest size, the last line that fits
    ends in an ellipsis. Returns (lines, size)."""
    sizes = list(sizes)
    for size in sizes:
        lines = wrap_text(text, font, size, max_w)
        if len(lines) <= max_lines:
            return lines, size
    size = sizes[-1]
    lines = wrap_text(text, font, size, max_w)
    kept = lines[:max_lines]
    kept[-1] = ellipsize(" ".join([kept[-1]] + lines[max_lines:]), font, size, max_w)
    return kept, size
