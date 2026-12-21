"""Report theme → design tokens (CSS custom properties) for the paged engine.

A theme is five choices plus optional overrides (design section 8.1):
brand colour, font pair, cover style, density, and ``advanced`` (token name
→ value). ``derive_tokens`` turns those into a flat token set with the
derived colours and contrast warnings; ``css_tokens`` is the only function
whose output may be written into a stylesheet (``--name: value;``), and it
re-validates every pair against a strict whitelist on the way out.

Nothing here is free text: every token has a value pattern (hex colour,
number with a unit from a short list and a range, a font pair, or a fixed
keyword). An override that fails its pattern is dropped and reported, never
passed through. An override that passes but fails a contrast check is kept
with a warning: a client's brand guide may insist (section 8.2).

``legacy_theme_to_v2`` is the section 8.3 mapping from today's
``report_themes`` columns, as a pure function the data migration will call.

Design: docs/report-engine-weasyprint.md sections 8.1 to 8.3.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from utils.reports import font_catalog

# ── Colour maths (WCAG 2.x) ───────────────────────────────────────────

_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", re.ASCII)

WHITE = "#ffffff"
MIN_TEXT_CONTRAST = 4.5


def normalise_hex(value: Any) -> Optional[str]:
    """``#rgb`` / ``#rrggbb`` → lowercase ``#rrggbb``; anything else → None."""
    if not isinstance(value, str) or not _HEX_RE.fullmatch(value):
        return None
    h = value[1:].lower()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = normalise_hex(hex_colour)
    if h is None:
        raise ValueError(f"not a hex colour: {hex_colour!r}")
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def relative_luminance(hex_colour: str) -> float:
    """WCAG 2.x relative luminance of an sRGB colour (0 black … 1 white)."""
    def lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(hex_colour)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two colours (1 … 21)."""
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def darken_until(hex_colour: str, against: str = WHITE, minimum: float = MIN_TEXT_CONTRAST) -> str:
    """Mix the colour toward black in 1% steps until it reaches ``minimum``
    contrast against ``against``. Unchanged when it already does."""
    r, g, b = _rgb(hex_colour)
    for step in range(0, 101):
        k = 1 - step / 100.0
        c = "#%02x%02x%02x" % (round(r * k), round(g * k), round(b * k))
        if contrast_ratio(c, against) >= minimum:
            return c
    return "#000000"


# ── Choices ───────────────────────────────────────────────────────────

NEAR_BLACK = "#16202c"           # = --rw-ink; the dark choice for --rw-on-brand

DEFAULT_BRAND = "#b3202a"

COVER_STYLES = ("dark", "light", "band", "image")
DEFAULT_COVER_STYLE = "dark"

DENSITIES = ("compact", "normal", "spacious")
DEFAULT_DENSITY = "normal"

_COVER = {
    "dark":  {"rw-cover-bg": "#141c27", "rw-cover-fg": WHITE, "rw-cover-mute": "#c9d2dc"},
    "light": {"rw-cover-bg": WHITE, "rw-cover-fg": "#16202c", "rw-cover-mute": "#5d6b7a"},
    "band":  {"rw-cover-bg": WHITE, "rw-cover-fg": "#16202c", "rw-cover-mute": "#5d6b7a"},
    # The picture sits on the dark ground; text keeps the dark-cover colours.
    "image": {"rw-cover-bg": "#141c27", "rw-cover-fg": WHITE, "rw-cover-mute": "#c9d2dc"},
}

_DENSITY = {
    "compact":  {"rw-size": "8.8pt", "rw-leading": "1.4", "rw-space": "0.85"},
    "normal":   {"rw-size": "9.6pt", "rw-leading": "1.5", "rw-space": "1"},
    "spacious": {"rw-size": "10.6pt", "rw-leading": "1.6", "rw-space": "1.15"},
}

# Fixed colours of the new look (section 8.2). Severity colours all carry
# white text at >= 4.5:1; tests/test_report_tokens.py checks every one.
FIXED_DEFAULTS = {
    "rw-ink": "#16202c",
    "rw-body": "#2c3846",
    "rw-mute": "#5d6b7a",
    "rw-rule": "#d5dbe1",
    "rw-wash": "#f4f6f8",
    "rw-critical": "#b3142a",
    "rw-high": "#c2410c",
    "rw-medium": "#a16207",
    "rw-low": "#1d5fbf",
    "rw-info": "#566472",
    # Homes for the legacy colour columns (section 8.3). The new look has no
    # filled table header, no zebra and no title bars; these exist so a
    # customised old theme keeps its customisation as an override.
    "rw-secondary": "#16202c",
    "rw-table-head-bg": "transparent",
    "rw-table-head-fg": "#16202c",
    "rw-zebra": "transparent",
    "rw-grid": "#d5dbe1",
}

SEVERITY_TOKENS = {
    "CRITICAL": "rw-critical", "HIGH": "rw-high", "MEDIUM": "rw-medium",
    "LOW": "rw-low", "INFO": "rw-info",
}


# ── The whitelist ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class TokenSpec:
    kind: str                                   # colour | length | number | font
    allow_transparent: bool = False             # colour: also the keyword 'transparent'
    units: tuple[str, ...] = ()                 # length
    lo: float = 0.0                             # length / number range (inclusive)
    hi: float = 0.0
    role: str = ""                              # font: heading | body | mono


def _colour(transparent: bool = False) -> TokenSpec:
    return TokenSpec("colour", allow_transparent=transparent)


TOKEN_SPECS: dict[str, TokenSpec] = {
    "rw-brand": _colour(),
    "rw-on-brand": _colour(),
    "rw-brand-text": _colour(),
    "rw-ink": _colour(),
    "rw-body": _colour(),
    "rw-mute": _colour(),
    "rw-rule": _colour(),
    "rw-wash": _colour(),
    "rw-cover-bg": _colour(),
    "rw-cover-fg": _colour(),
    "rw-cover-mute": _colour(),
    "rw-cover-accent": _colour(),
    "rw-critical": _colour(),
    "rw-high": _colour(),
    "rw-medium": _colour(),
    "rw-low": _colour(),
    "rw-info": _colour(),
    "rw-secondary": _colour(),
    "rw-table-head-bg": _colour(transparent=True),
    "rw-table-head-fg": _colour(),
    "rw-zebra": _colour(transparent=True),
    "rw-grid": _colour(),
    "rw-font-head": TokenSpec("font", role="heading"),
    "rw-font-body": TokenSpec("font", role="body"),
    "rw-font-mono": TokenSpec("font", role="mono"),
    # Ranges keep an override from turning into a layout bomb.
    "rw-size": TokenSpec("length", units=("pt",), lo=7.0, hi=14.0),
    "rw-leading": TokenSpec("number", lo=1.1, hi=2.2),
    "rw-space": TokenSpec("number", lo=0.5, hi=2.0),
}

_NUMBER_RE = re.compile(r"(?:\d{1,3})(?:\.\d{1,3})?", re.ASCII)
_LENGTH_RE = re.compile(r"((?:\d{1,3})(?:\.\d{1,3})?)([a-z]{1,3})", re.ASCII)


def _font_stack(pair_key: str, role: str) -> str:
    p = font_catalog.PAIRS[pair_key]
    family = {"heading": p.heading, "body": p.body, "mono": p.mono}[role]
    return font_catalog.css_stack(family)


def _all_font_stacks() -> frozenset[str]:
    return frozenset(_font_stack(k, r) for k in font_catalog.PAIRS for r in ("heading", "body", "mono"))


def _fmt_number(x: float) -> str:
    s = f"{x:.3f}".rstrip("0").rstrip(".")
    return s or "0"


def validate_override(name: str, value: Any) -> Optional[str]:
    """The CSS value for an ``advanced`` override, or None if it is refused.

    Font tokens take a font pair key (``classic`` / ``formal`` / ``modern``)
    and become that pair's stack for the token's role; numbers may be given
    as JSON numbers or strings."""
    spec = TOKEN_SPECS.get(name)
    if spec is None:
        return None
    if spec.kind == "colour":
        if spec.allow_transparent and value == "transparent":
            return "transparent"
        return normalise_hex(value)
    if spec.kind == "font":
        if isinstance(value, str) and value in font_catalog.PAIRS:
            return _font_stack(value, spec.role)
        return None
    if spec.kind == "number":
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            num = float(value)
        elif isinstance(value, str) and _NUMBER_RE.fullmatch(value):
            num = float(value)
        else:
            return None
        return _fmt_number(num) if spec.lo <= num <= spec.hi else None
    if spec.kind == "length":
        if not isinstance(value, str):
            return None
        m = _LENGTH_RE.fullmatch(value)
        if not m or m.group(2) not in spec.units:
            return None
        num = float(m.group(1))
        return f"{_fmt_number(num)}{m.group(2)}" if spec.lo <= num <= spec.hi else None
    return None


def is_safe_token(name: Any, value: Any) -> bool:
    """Final gate before a pair is written as ``--name: value;``: the name is
    in the whitelist and the value is exactly what that token's pattern
    produces (canonical form)."""
    if not isinstance(name, str) or not isinstance(value, str):
        return False
    spec = TOKEN_SPECS.get(name)
    if spec is None:
        return False
    if spec.kind == "font":
        return value in _all_font_stacks()
    return validate_override(name, value) == value


# ── Derivation ────────────────────────────────────────────────────────

@dataclass
class TokenSet:
    tokens: dict[str, str]                       # name (no leading --) → CSS value
    warnings: list[dict] = field(default_factory=list)   # contrast warnings
    rejected: list[dict] = field(default_factory=list)   # overrides dropped
    choices: dict[str, str] = field(default_factory=dict)  # resolved five choices


def _contrast_checks(t: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """(foreground token, background token-or-colour, what) pairs to check."""
    head_bg = t["rw-table-head-bg"] if t["rw-table-head-bg"] != "transparent" else WHITE
    zebra = t["rw-zebra"] if t["rw-zebra"] != "transparent" else None
    checks = [
        ("rw-ink", WHITE, "headings on the page"),
        ("rw-body", WHITE, "body text on the page"),
        ("rw-mute", WHITE, "secondary text on the page"),
        ("rw-brand-text", WHITE, "links and numbers on the page"),
        ("rw-body", t["rw-wash"], "body text on shaded boxes"),
        ("rw-on-brand", t["rw-brand"], "text on the brand colour"),
        ("rw-cover-fg", t["rw-cover-bg"], "cover title on the cover"),
        ("rw-cover-mute", t["rw-cover-bg"], "cover details on the cover"),
        ("rw-table-head-fg", head_bg, "table header text"),
    ]
    if zebra:
        checks.append(("rw-body", zebra, "body text on striped rows"))
    for sev, tok in SEVERITY_TOKENS.items():
        checks.append((WHITE, tok, f"white text on the {sev.lower()} severity colour"))
    return checks


def _resolve(t: Mapping[str, str], ref: str) -> str:
    return t.get(ref, ref)


def _choice(value: Any, allowed: tuple[str, ...], default: str) -> str:
    return value if isinstance(value, str) and value in allowed else default


def derive_tokens(theme_values: Mapping[str, Any]) -> TokenSet:
    """Tokens for a v2 theme's values.

    ``theme_values`` keys (all optional): ``brand_color``, ``font_pair``,
    ``cover_template`` (or ``cover_style``; a legacy value is remapped),
    ``density``, ``advanced`` (dict of token name → value). Unknown or invalid
    choices fall back to the default look; the result never fails."""
    v = dict(theme_values or {})
    brand_in = normalise_hex(v.get("brand_color"))
    pair = v.get("font_pair") if v.get("font_pair") in font_catalog.PAIRS else font_catalog.DEFAULT_PAIR
    cover_raw = v.get("cover_style", v.get("cover_template"))
    cover = _LEGACY_COVER.get(cover_raw, cover_raw) if isinstance(cover_raw, str) else None
    cover = _choice(cover, COVER_STYLES, DEFAULT_COVER_STYLE)
    density = _choice(v.get("density"), DENSITIES, DEFAULT_DENSITY)

    # Overrides first, so a brand override still derives its companions.
    overrides: dict[str, str] = {}
    rejected: list[dict] = []
    advanced = v.get("advanced")
    if advanced is not None and not isinstance(advanced, Mapping):
        rejected.append({"token": None, "reason": "advanced is not a mapping"})
        advanced = {}
    for raw_name, raw_value in (advanced or {}).items():
        name = raw_name[2:] if isinstance(raw_name, str) and raw_name.startswith("--") else raw_name
        if name not in TOKEN_SPECS:
            rejected.append({"token": str(raw_name)[:64], "reason": "unknown token"})
            continue
        val = validate_override(name, raw_value)
        if val is None:
            rejected.append({"token": name, "reason": "value does not match the token's pattern"})
            continue
        overrides[name] = val

    brand = overrides.get("rw-brand") or brand_in or DEFAULT_BRAND
    on_brand = WHITE if contrast_ratio(WHITE, brand) >= contrast_ratio(NEAR_BLACK, brand) else NEAR_BLACK

    tokens: dict[str, str] = {
        "rw-brand": brand,
        "rw-on-brand": on_brand,
        "rw-brand-text": darken_until(brand),
        **FIXED_DEFAULTS,
        **_COVER[cover],
        "rw-cover-accent": brand,
        "rw-font-head": _font_stack(pair, "heading"),
        "rw-font-body": _font_stack(pair, "body"),
        "rw-font-mono": _font_stack(pair, "mono"),
        **_DENSITY[density],
    }
    tokens.update(overrides)

    warnings = []
    for fg_ref, bg_ref, what in _contrast_checks(tokens):
        fg, bg = _resolve(tokens, fg_ref), _resolve(tokens, bg_ref)
        if fg == "transparent" or bg == "transparent":
            continue
        ratio = contrast_ratio(fg, bg)
        if ratio < MIN_TEXT_CONTRAST:
            warnings.append({
                "token": fg_ref if fg_ref in TOKEN_SPECS else bg_ref,
                "foreground": fg, "background": bg,
                "ratio": round(ratio, 2), "minimum": MIN_TEXT_CONTRAST,
                "message": f"Low contrast for {what}: {ratio:.1f}:1 (needs {MIN_TEXT_CONTRAST}:1).",
            })

    # Belt and braces: nothing leaves here that css_tokens would refuse.
    tokens = {k: val for k, val in tokens.items() if is_safe_token(k, val)}
    return TokenSet(tokens=tokens, warnings=warnings, rejected=rejected,
                    choices={"brand_color": brand_in or DEFAULT_BRAND, "font_pair": pair,
                             "cover_style": cover, "density": density})


# ── Legacy rows (section 8.3) ─────────────────────────────────────────

_LEGACY_COVER = {
    "minimal": "light",
    "banded": "band",
    "full_bleed_image": "image",
    "classified": "dark",
}

# Legacy colour column → token it becomes an override of.
LEGACY_COLOUR_TOKENS = {
    "secondary_color": "rw-secondary",
    "header_text_color": "rw-ink",
    "body_text_color": "rw-body",
    "table_header_bg": "rw-table-head-bg",
    "table_header_text": "rw-table-head-fg",
    "severity_critical_color": "rw-critical",
    "severity_high_color": "rw-high",
    "severity_medium_color": "rw-medium",
    "severity_low_color": "rw-low",
    "severity_info_color": "rw-info",
    "table_alt_row_bg": "rw-zebra",
    "table_grid_color": "rw-grid",
}


def _get(src: Any, key: str) -> Any:
    if isinstance(src, Mapping):
        return src.get(key)
    return getattr(src, key, None)


def _density_for_size(size: Any) -> str:
    try:
        n = int(size)
    except (TypeError, ValueError):
        return DEFAULT_DENSITY
    if n <= 9:
        return "compact"
    if n == 10:
        return "normal"
    return "spacious"


def _legacy_default_sets() -> list[dict]:
    """Every set of values a theme row got without anyone choosing them:
    the renderer's fallbacks (``common._DEFAULTS``), the seeded system
    theme (``seed_defaults._DEFAULT_REPORT_THEME``) and the create form's
    defaults (``schemas.report_theme``). A colour equal to one of these
    for its column was never customised."""
    from utils.reports.common import _DEFAULTS
    sets = [_DEFAULTS]
    from schemas.report_theme import ReportThemeCreate
    from seed_defaults import _DEFAULT_REPORT_THEME
    sets.append(_DEFAULT_REPORT_THEME)
    sets.append({k: f.default for k, f in ReportThemeCreate.model_fields.items()
                 if isinstance(f.default, str)})
    return sets


def legacy_theme_to_v2(row_or_dict: Any) -> dict:
    """Today's theme columns → the v2 choices (pure; section 8.3).

    Returns ``brand_color``, ``font_pair``, ``density``, ``cover_template``
    (new value), ``advanced`` and ``schema_version`` (2). Colour columns go
    into ``advanced`` only when they differ from every old default
    (``_legacy_default_sets``) (None counts as the default; compared
    case-insensitively after normalising); invalid stored colours are left
    behind rather than carried."""
    from utils.reports.common import _DEFAULTS

    old_defaults = _legacy_default_sets()

    def is_old_default(col: str, val: Optional[str]) -> bool:
        return any(val == normalise_hex(d.get(col)) for d in old_defaults if d.get(col))

    # A brand colour nobody chose (any old default) takes the new look's
    # brand, so "the new default for everyone" holds (user, 2026-12-19).
    primary = normalise_hex(_get(row_or_dict, "primary_color"))
    brand = primary if primary and not is_old_default("primary_color", primary) else DEFAULT_BRAND
    # A cover or font nobody chose (empty or the old default) takes the new
    # look's, like the brand colour (decisions: new look for everyone,
    # IBM Plex as the default pair).
    cover_old = _get(row_or_dict, "cover_template")
    if not cover_old or cover_old == _DEFAULTS["cover_template"]:
        cover = DEFAULT_COVER_STYLE
    else:
        cover = _LEGACY_COVER.get(cover_old, cover_old if cover_old in COVER_STYLES else DEFAULT_COVER_STYLE)
    font_old = (_get(row_or_dict, "font_family") or "").strip()
    font_pair = (font_catalog.DEFAULT_PAIR if not font_old or font_old == _DEFAULTS["font_family"]
                 else font_catalog.pair_for_legacy(font_old))

    advanced: dict[str, str] = {}
    for col, token in LEGACY_COLOUR_TOKENS.items():
        if col == "table_alt_row_bg":
            continue  # with the zebra switch below
        val = normalise_hex(_get(row_or_dict, col))
        if val is None:
            continue
        if not is_old_default(col, val):
            advanced[token] = val

    zebra_on = _get(row_or_dict, "table_zebra_enabled")
    zebra_on = _DEFAULTS["table_zebra_enabled"] if zebra_on is None else bool(zebra_on)
    if zebra_on != _DEFAULTS["table_zebra_enabled"]:
        if not zebra_on:
            # Switching stripes off is the new look's default anyway; record
            # it so the choice survives a later change of default.
            advanced["rw-zebra"] = "transparent"
    else:
        alt = normalise_hex(_get(row_or_dict, "table_alt_row_bg"))
        if alt is not None and not is_old_default("table_alt_row_bg", alt):
            advanced["rw-zebra"] = alt

    return {
        "schema_version": 2,
        "brand_color": brand,
        "font_pair": font_pair,
        "density": _density_for_size(_get(row_or_dict, "font_size_body")),
        "cover_template": cover,
        "advanced": advanced,
    }


def _is_v2(theme: Any) -> bool:
    sv = _get(theme, "schema_version")
    if sv is not None:
        try:
            return int(sv) >= 2
        except (TypeError, ValueError):
            return False
    return any(_get(theme, k) is not None for k in ("brand_color", "font_pair", "density", "advanced"))


def theme_token_set(theme: Any) -> TokenSet:
    """``derive_tokens`` for a theme row or dict of either schema; None → defaults."""
    if theme is None:
        return derive_tokens({})
    if _is_v2(theme):
        values = {k: _get(theme, k) for k in ("brand_color", "font_pair", "cover_template",
                                               "cover_style", "density", "advanced")}
    else:
        values = legacy_theme_to_v2(theme)
    return derive_tokens(values)


def css_tokens(theme: Any) -> dict[str, str]:
    """ONLY validated ``name → value`` pairs, safe to write as ``--name: value;``.

    ``theme`` is a ``ReportTheme`` row (legacy or v2), a dict of either
    schema, or None for the default look. Names carry no leading ``--``."""
    tokens = theme_token_set(theme).tokens
    return {k: v for k, v in tokens.items() if is_safe_token(k, v)}


def css_root_block(theme: Any) -> str:
    """Convenience: the ``:root{...}`` declaration block for ``css_tokens``."""
    return ":root{" + "".join(f"--{k}:{v};" for k, v in css_tokens(theme).items()) + "}"
