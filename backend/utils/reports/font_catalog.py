"""The fonts bundled in ``utils/reports/fonts/`` and the theme font pairs.

Plain data, no rendering library: the paged engine's ``@font-face`` writer,
its URL fetcher's ``rw-font:`` allowlist, the theme token writer
(``tokens.py``) and the tests all read from here, so a family exists in one
place. The ReportLab engine keeps its own table in ``pdf/fonts.py``.

Every family name is ours (``RW ...``), so a stylesheet can never pick up a
system font by accident: fontconfig only ever sees names we registered.

Design: docs/report-engine-weasyprint.md section 5.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

FONT_DIR = Path(__file__).resolve().parent / "fonts"


@dataclass(frozen=True)
class Face:
    file: str
    weight: int = 400
    style: str = "normal"          # normal | italic


@dataclass(frozen=True)
class Family:
    name: str                      # CSS family name; letters and spaces only
    faces: tuple[Face, ...]
    licence: str                   # licence file in FONT_DIR
    source: str


_PLEX = "LICENSE-IBM-Plex.txt"
_LIB = "LICENSE-Liberation.txt"

FAMILIES: dict[str, Family] = {f.name: f for f in (
    # IBM Plex: the weights the target sample uses (400, 500, 600, 700) and
    # an upright-weight italic. No bold italic: WeasyPrint synthesises it.
    Family("RW Plex Sans", (
        Face("IBMPlexSans-Regular.ttf", 400),
        Face("IBMPlexSans-Italic.ttf", 400, "italic"),
        Face("IBMPlexSans-Medium.ttf", 500),
        Face("IBMPlexSans-SemiBold.ttf", 600),
        Face("IBMPlexSans-Bold.ttf", 700),
    ), _PLEX, "IBM Plex Sans 1.3.6"),
    Family("RW Plex Mono", (
        Face("IBMPlexMono-Regular.ttf", 400),
        Face("IBMPlexMono-Bold.ttf", 700),
    ), _PLEX, "IBM Plex Mono 2.5.0"),
    Family("RW Liberation Sans", (
        Face("LiberationSans-Regular.ttf", 400),
        Face("LiberationSans-Italic.ttf", 400, "italic"),
        Face("LiberationSans-Bold.ttf", 700),
        Face("LiberationSans-BoldItalic.ttf", 700, "italic"),
    ), _LIB, "Liberation 2.1.5"),
    Family("RW Liberation Serif", (
        Face("LiberationSerif-Regular.ttf", 400),
        Face("LiberationSerif-Italic.ttf", 400, "italic"),
        Face("LiberationSerif-Bold.ttf", 700),
        Face("LiberationSerif-BoldItalic.ttf", 700, "italic"),
    ), _LIB, "Liberation 2.1.5"),
    Family("RW Liberation Mono", (
        Face("LiberationMono-Regular.ttf", 400),
        Face("LiberationMono-Bold.ttf", 700),
    ), _LIB, "Liberation 2.1.5"),
    # Fallbacks, appended to every stack: symbols the text faces lack, then
    # CJK. The .ttc loads through @font-face (verified with WeasyPrint 70.0);
    # face 0 of the collection is used, so Han characters take Japanese
    # shapes. Regular only: bold CJK prints at regular weight (decision 5).
    Family("RW Symbol", (Face("DejaVuSans.ttf", 400),),
           "LICENSE-DejaVu.txt", "DejaVu Sans"),
    Family("RW CJK", (Face("NotoSansCJK-Regular.ttc", 400),),
           "LICENSE-Noto-CJK.txt", "Noto Sans CJK 2.004"),
)}

FALLBACK_FAMILIES = ("RW Symbol", "RW CJK")
CJK_FAMILY = "RW CJK"


@dataclass(frozen=True)
class FontPair:
    key: str
    label: str
    heading: str
    body: str
    mono: str


PAIRS: dict[str, FontPair] = {p.key: p for p in (
    FontPair("classic", "Classic", "RW Liberation Sans", "RW Liberation Sans", "RW Liberation Mono"),
    FontPair("formal", "Formal", "RW Liberation Sans", "RW Liberation Serif", "RW Liberation Mono"),
    FontPair("modern", "Modern", "RW Plex Sans", "RW Plex Sans", "RW Plex Mono"),
)}
DEFAULT_PAIR = "modern"

# Today's theme column stores a ReportLab standard font name (schemas
# ReportFont). Section 5.3: Helvetica and Courier read as Classic (Courier
# was never a sensible body font), Times-Roman as Formal.
LEGACY_FONT_FAMILY = {
    "Helvetica": "classic",
    "Times-Roman": "formal",
    "Courier": "classic",
}


def pair_for_legacy(font_family: Optional[str]) -> str:
    """The pair a legacy ``font_family`` value maps to (unknown → classic)."""
    return LEGACY_FONT_FAMILY.get((font_family or "").strip(), "classic")


def font_pair(key: Optional[str]) -> FontPair:
    """A pair by key; anything unknown is the default pair."""
    return PAIRS.get(key or "", PAIRS[DEFAULT_PAIR])


def font_files() -> frozenset[str]:
    """Every bundled file name a family uses: the ``rw-font:`` allowlist."""
    return frozenset(face.file for fam in FAMILIES.values() for face in fam.faces)


def font_path(file: str) -> Optional[Path]:
    """Absolute path for an allowlisted file name; None for anything else.

    The name is looked up in the set, never joined from input."""
    if file not in font_files():
        return None
    return FONT_DIR / file


def css_stack(family: str, *, cjk: bool = True) -> str:
    """A quoted CSS font-family list: the family, then the fallbacks."""
    if family not in FAMILIES:
        raise KeyError(family)
    names = [family] + [f for f in FALLBACK_FAMILIES if cjk or f != CJK_FAMILY]
    return ", ".join(f"'{n}'" for n in names)


def font_face_css(families: Optional[Iterable[str]] = None, *, cjk: bool = True,
                  scheme: str = "rw-font:") -> str:
    """``@font-face`` rules for the given families (default: all) plus the
    fallbacks. ``cjk=False`` leaves the CJK face out: WeasyPrint loads every
    declared face up front (measured: +15 MB and +0.07 s per render for the
    19 MB collection), so the engine declares it only when ``needs_cjk``."""
    wanted = list(FAMILIES) if families is None else list(dict.fromkeys(families))
    for fb in FALLBACK_FAMILIES:
        if fb not in wanted:
            wanted.append(fb)
    rules = []
    for name in wanted:
        if name == CJK_FAMILY and not cjk:
            continue
        fam = FAMILIES[name]
        for face in fam.faces:
            rules.append(
                f"@font-face{{font-family:'{fam.name}';font-weight:{face.weight};"
                f"font-style:{face.style};src:url({scheme}{face.file})}}")
    return "\n".join(rules)


# Same ranges as pdf/fonts._is_cjk: Hangul Jamo, CJK radicals to CJK
# Unified Ideographs (incl. kana and CJK punctuation), Hangul syllables,
# compatibility forms, half/full-width forms, and the supplementary planes.
_CJK_RE = re.compile(
    "[ᄀ-ᇿ⺀-⿟　-鿿ꥠ-꥿가-힯"
    "豈-﫿︰-﹏＀-￯\U00020000-\U0002FA1F]")


def needs_cjk(*texts: Optional[str]) -> bool:
    """True when any text holds a character only the CJK face covers."""
    return any(t and _CJK_RE.search(t) for t in texts)
