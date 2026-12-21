"""Theme → design tokens for the paged PDF engine (utils/reports/tokens.py).

Covers the WCAG contrast maths, the defaults of the new look, the derived
colours, the strict whitelist that guards the only path from a theme to CSS,
and the section 8.3 mapping from today's theme rows.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from utils.reports import tokens as T


# ── Contrast maths ────────────────────────────────────────────────────

def test_relative_luminance_extremes_and_known_values():
    assert T.relative_luminance("#000000") == 0.0
    assert T.relative_luminance("#ffffff") == pytest.approx(1.0)
    # sRGB mid grey #777 → 0.1845 (published WCAG examples)
    assert T.relative_luminance("#777777") == pytest.approx(0.1845, abs=1e-4)
    assert T.relative_luminance("#fff") == T.relative_luminance("#FFFFFF")


def test_contrast_ratio_reference_points():
    assert T.contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert T.contrast_ratio("#ffffff", "#ffffff") == pytest.approx(1.0)
    assert T.contrast_ratio("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)  # the classic "just fails"
    assert T.contrast_ratio("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)  # the classic "just passes"
    assert T.contrast_ratio("#123456", "#abcdef") == T.contrast_ratio("#abcdef", "#123456")


def test_design_numbers_for_severity_colours():
    """Section 8.2: the new colours pass with white text; two old ones fail."""
    new = {"#b3142a": 6.9, "#c2410c": 5.2, "#a16207": 4.9, "#1d5fbf": 6.1, "#566472": 6.1}
    for colour, expected in new.items():
        assert round(T.contrast_ratio("#ffffff", colour), 1) == expected
    assert round(T.contrast_ratio("#ffffff", "#EA580C"), 1) == 3.6
    assert round(T.contrast_ratio("#ffffff", "#D97706"), 1) == 3.2


def test_darken_until_reaches_the_minimum_and_keeps_passing_colours():
    assert T.darken_until("#b3202a") == "#b3202a"            # already 6.6:1
    for c in ("#facc15", "#22c55e", "#dc2626", "#ffffff", "#7dd3fc"):
        out = T.darken_until(c)
        assert T.contrast_ratio(out, "#ffffff") >= 4.5
        # Darkened, not hue-shifted: every channel scales by the same factor.
        r, g, b = T._rgb(c)
        r2, g2, b2 = T._rgb(out)
        assert r2 <= r and g2 <= g and b2 <= b


# ── Defaults ──────────────────────────────────────────────────────────

def test_default_tokens_are_the_new_look_and_raise_no_warning():
    ts = T.derive_tokens({})
    t = ts.tokens
    assert t["rw-brand"] == "#b3202a" and t["rw-on-brand"] == "#ffffff" and t["rw-brand-text"] == "#b3202a"
    assert (t["rw-ink"], t["rw-body"], t["rw-mute"]) == ("#16202c", "#2c3846", "#5d6b7a")
    assert (t["rw-rule"], t["rw-wash"]) == ("#d5dbe1", "#f4f6f8")
    assert (t["rw-cover-bg"], t["rw-cover-fg"], t["rw-cover-mute"]) == ("#141c27", "#ffffff", "#c9d2dc")
    assert [t[T.SEVERITY_TOKENS[s]] for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")] == [
        "#b3142a", "#c2410c", "#a16207", "#1d5fbf", "#566472"]
    assert (t["rw-size"], t["rw-leading"], t["rw-space"]) == ("9.6pt", "1.5", "1")
    assert t["rw-font-body"].startswith("'RW Plex Sans'") and t["rw-font-mono"].startswith("'RW Plex Mono'")
    assert ts.warnings == [] and ts.rejected == []
    assert set(t) == set(T.TOKEN_SPECS)


@pytest.mark.parametrize("cover", T.COVER_STYLES)
@pytest.mark.parametrize("density", T.DENSITIES)
@pytest.mark.parametrize("pair", ["classic", "formal", "modern"])
def test_every_default_combination_passes_contrast_and_the_whitelist(cover, density, pair):
    ts = T.derive_tokens({"font_pair": pair, "cover_template": cover, "density": density})
    assert ts.warnings == []
    assert all(T.is_safe_token(k, v) for k, v in ts.tokens.items())


def test_mute_and_text_defaults_pass_on_white():
    t = T.derive_tokens({}).tokens
    for name in ("rw-ink", "rw-body", "rw-mute", "rw-brand-text"):
        assert T.contrast_ratio(t[name], "#ffffff") >= 4.5, name
    assert round(T.contrast_ratio(t["rw-mute"], "#ffffff"), 1) == 5.5


# ── Derived colours ───────────────────────────────────────────────────

def test_on_brand_picks_the_higher_contrast_text():
    assert T.derive_tokens({"brand_color": "#facc15"}).tokens["rw-on-brand"] == T.NEAR_BLACK
    assert T.derive_tokens({"brand_color": "#1e3a8a"}).tokens["rw-on-brand"] == "#ffffff"


def test_brand_text_is_darkened_to_4_5_on_white():
    t = T.derive_tokens({"brand_color": "#facc15"}).tokens
    assert t["rw-brand"] == "#facc15"
    assert T.contrast_ratio(t["rw-brand-text"], "#ffffff") >= 4.5
    assert t["rw-brand-text"] != t["rw-brand"]


def test_mid_tone_brand_warns_but_is_kept():
    ts = T.derive_tokens({"brand_color": "#808080"})   # ~3.9 with white, ~4.4 with ink
    assert ts.tokens["rw-brand"] == "#808080"
    assert any(w["token"] == "rw-on-brand" for w in ts.warnings)


def test_invalid_choices_fall_back_to_the_default_look():
    ts = T.derive_tokens({"brand_color": "red", "font_pair": "comic", "cover_template": "x",
                          "density": "tiny"})
    assert ts.tokens == T.derive_tokens({}).tokens


def test_legacy_cover_values_are_understood_by_derive():
    assert T.derive_tokens({"cover_template": "minimal"}).choices["cover_style"] == "light"
    assert T.derive_tokens({"cover_template": "classified"}).choices["cover_style"] == "dark"


# ── Overrides and the whitelist ───────────────────────────────────────

def test_valid_overrides_apply_and_low_contrast_ones_warn_not_block():
    ts = T.derive_tokens({"advanced": {
        "rw-high": "#EA580C",               # today's orange, 3.6:1 → warn
        "--rw-ink": "#000",                 # leading -- accepted, short hex normalised
        "rw-leading": 1.6, "rw-space": "1.2", "rw-size": "10pt",
        "rw-font-mono": "classic",
        "rw-zebra": "transparent",
    }})
    t = ts.tokens
    assert t["rw-high"] == "#ea580c" and t["rw-ink"] == "#000000"
    assert (t["rw-leading"], t["rw-space"], t["rw-size"]) == ("1.6", "1.2", "10pt")
    assert t["rw-font-mono"].startswith("'RW Liberation Mono'")
    assert [w["token"] for w in ts.warnings] == ["rw-high"]
    assert ts.warnings[0]["ratio"] == pytest.approx(3.56, abs=0.01)
    assert ts.rejected == []


def test_brand_override_rederives_its_companions():
    t = T.derive_tokens({"brand_color": "#1e3a8a", "advanced": {"rw-brand": "#facc15"}}).tokens
    assert t["rw-brand"] == "#facc15" and t["rw-on-brand"] == T.NEAR_BLACK
    assert T.contrast_ratio(t["rw-brand-text"], "#ffffff") >= 4.5


INJECTIONS = [
    "red; } @import url(x)",
    "#fff; } body { display:none",
    "#ffffff;}",
    "expression(alert(1))",
    "var(--x)",
    "var(--rw-brand)",
    "url(rw-asset:logo)",
    "#fff\n",
    "\n#fff",
    "#fff\r\n}",
    " #fff",
    "#ff\\66 ",              # CSS escape
    "\\23 fff",              # escaped '#'
    "#ｆｆｆ",                 # full-width letters
    "#٠٠٠",                  # Arabic-Indic digits
    "#fff/**/",
    "#fffffff",
    "rgb(0,0,0)",
    "transparent",           # not allowed on plain colour tokens
    "inherit",
    "",
    None,
    123,
    ["#fff"],
    {"a": 1},
]


@pytest.mark.parametrize("value", INJECTIONS)
def test_injection_attempts_in_colour_values_are_refused(value):
    assert T.validate_override("rw-brand", value) is None
    ts = T.derive_tokens({"advanced": {"rw-ink": value}})
    assert ts.tokens["rw-ink"] == "#16202c"
    assert ts.rejected and ts.rejected[0]["token"] == "rw-ink"


@pytest.mark.parametrize("name,value", [
    ("rw-size", "9pt; } * { color: red"),
    ("rw-size", "9.6pt\n"),
    ("rw-size", "9.6PT"),
    ("rw-size", "9.6px"),        # unit not on the list
    ("rw-size", "calc(9pt*99)"),
    ("rw-size", "9999pt"),       # out of range
    ("rw-size", "1e3pt"),
    ("rw-size", 9.6),            # a length needs its unit
    ("rw-leading", "1.5;"),
    ("rw-leading", "var(--x)"),
    ("rw-leading", 99),
    ("rw-leading", True),
    ("rw-leading", float("nan")),
    ("rw-leading", float("inf")),
    ("rw-space", "-1"),
    ("rw-space", "１"),          # full-width digit
    ("rw-font-body", "'RW Plex Sans'"),
    ("rw-font-body", "Comic Sans MS"),
    ("rw-font-body", "modern; } @import url(x)"),
    ("rw-font-body", "url(rw-font:DejaVuSans.ttf)"),
    ("rw-zebra", "transparent;"),
    ("rw-table-head-bg", "TRANSPARENT"),
])
def test_injection_and_out_of_range_values_for_other_kinds_are_refused(name, value):
    assert T.validate_override(name, value) is None
    ts = T.derive_tokens({"advanced": {name: value}})
    assert ts.tokens[name] == T.derive_tokens({}).tokens[name]


@pytest.mark.parametrize("name", [
    "rw-unknown", "color", "--x", "rw-brand;}", "rw-brand\n", "background", "rw-brand ", 7, None, "",
    "--rw-brand:red;--rw-ink",
])
def test_unknown_names_are_dropped(name):
    ts = T.derive_tokens({"advanced": {name: "#123456"}})
    assert ts.tokens == T.derive_tokens({}).tokens
    assert len(ts.rejected) == 1 and ts.rejected[0]["reason"] == "unknown token"


def test_advanced_that_is_not_a_mapping_is_ignored():
    ts = T.derive_tokens({"advanced": "rw-brand: red"})
    assert ts.tokens == T.derive_tokens({}).tokens and ts.rejected


def test_is_safe_token_requires_canonical_values():
    assert T.is_safe_token("rw-brand", "#b3202a")
    assert not T.is_safe_token("rw-brand", "#B3202A")     # canonical is lowercase
    assert not T.is_safe_token("rw-brand", "#fff")         # canonical is six digits
    assert not T.is_safe_token("rw-size", "09.60pt")
    assert not T.is_safe_token("rw-font-body", "'RW Plex Sans'")
    assert not T.is_safe_token("rw-nope", "#ffffff")
    assert not T.is_safe_token(None, "#ffffff")


# ── css_tokens ────────────────────────────────────────────────────────

def _assert_css_safe(out: dict):
    import re
    assert set(out) <= set(T.TOKEN_SPECS)
    for k, v in out.items():
        assert re.fullmatch(r"rw-[a-z-]+", k)
        assert not any(ch in v for ch in ";{}\\\n\r<>\"()"), (k, v)
        assert "url" not in v.lower() and "var" not in v.lower()


def test_css_tokens_for_none_dict_and_rows():
    assert T.css_tokens(None) == T.derive_tokens({}).tokens
    hostile = {"schema_version": 2, "brand_color": "#123456; } x {",
               "advanced": {"rw-ink": "red; } @import url(x)", "rw-evil": "#fff", "rw-low": "#0000ff"}}
    out = T.css_tokens(hostile)
    _assert_css_safe(out)
    assert out["rw-brand"] == "#b3202a" and out["rw-low"] == "#0000ff" and "rw-evil" not in out
    row = SimpleNamespace(primary_color="#0A7A3B", font_family="Times-Roman", font_size_body=11,
                          cover_template="minimal")
    out = T.css_tokens(row)
    _assert_css_safe(out)
    assert out["rw-brand"] == "#0a7a3b" and out["rw-cover-bg"] == "#ffffff"
    # An old default brand (create form's indigo) is not a choice: new look.
    assert T.css_tokens(SimpleNamespace(primary_color="#4F46E5"))["rw-brand"] == "#b3202a"
    assert out["rw-font-body"].startswith("'RW Liberation Serif'") and out["rw-size"] == "10.6pt"


def test_css_root_block_is_one_declaration_per_token():
    block = T.css_root_block(None)
    assert block.startswith(":root{") and block.endswith("}")
    assert block.count(";") == len(T.TOKEN_SPECS)
    assert "--rw-critical:#b3142a;" in block


def test_css_tokens_is_deterministic():
    row = {"primary_color": "#0EA5E9", "severity_high_color": "#ff0000"}
    assert T.css_tokens(row) == T.css_tokens(dict(row))
    assert list(T.css_tokens(row)) == list(T.css_tokens(row))


# ── Legacy rows (section 8.3) ─────────────────────────────────────────

def _old_default_row(**over):
    from utils.reports.common import _DEFAULTS
    keys = ("primary_color", "secondary_color", "header_text_color", "body_text_color",
            "table_header_bg", "table_header_text", "font_family", "font_size_body",
            "severity_critical_color", "severity_high_color", "severity_medium_color",
            "severity_low_color", "severity_info_color", "table_zebra_enabled",
            "table_alt_row_bg", "table_grid_color", "cover_template")
    row = {k: _DEFAULTS[k] for k in keys}
    row.update(over)
    return row


def test_a_copy_of_the_old_default_carries_no_overrides():
    v2 = T.legacy_theme_to_v2(_old_default_row())
    # Untouched → the new look throughout: brand, Plex (modern), dark cover.
    assert v2 == {"schema_version": 2, "brand_color": "#b3202a", "font_pair": "modern",
                  "density": "normal", "cover_template": "dark", "advanced": {}}
    # The same as an object, and with upper/lower-case variations.
    assert T.legacy_theme_to_v2(SimpleNamespace(**_old_default_row())) == v2
    assert T.legacy_theme_to_v2(_old_default_row(secondary_color="#1e293b"))["advanced"] == {}


def test_nulls_count_as_the_old_default():
    v2 = T.legacy_theme_to_v2(SimpleNamespace(primary_color="#DC2626"))
    assert v2["advanced"] == {} and v2["density"] == "normal" and v2["cover_template"] == "dark"
    assert v2["font_pair"] == "modern"


def test_only_columns_that_differ_become_overrides():
    v2 = T.legacy_theme_to_v2(_old_default_row(
        header_text_color="#000000", severity_high_color="#FF8800", table_grid_color="#CBD5E1",
        table_header_bg="#4F46E5", body_text_color="#334155"))
    # #4F46E5 is the create form's default table header: not a customisation.
    assert v2["advanced"] == {"rw-ink": "#000000", "rw-high": "#ff8800"}


def test_every_legacy_colour_column_has_a_home():
    over = {c: "#010203" for c in T.LEGACY_COLOUR_TOKENS}
    v2 = T.legacy_theme_to_v2(_old_default_row(**over))
    assert set(v2["advanced"]) == set(T.LEGACY_COLOUR_TOKENS.values())
    assert all(T.is_safe_token(k, v) for k, v in v2["advanced"].items())


def test_zebra_rules():
    assert T.legacy_theme_to_v2(_old_default_row(table_zebra_enabled=False))["advanced"] == {"rw-zebra": "transparent"}
    assert T.legacy_theme_to_v2(_old_default_row(table_alt_row_bg="#EEEEEE"))["advanced"] == {"rw-zebra": "#eeeeee"}
    # Stripes off wins over a custom stripe colour.
    assert T.legacy_theme_to_v2(_old_default_row(table_zebra_enabled=False, table_alt_row_bg="#EEEEEE"))[
        "advanced"] == {"rw-zebra": "transparent"}


def test_invalid_stored_colours_are_left_behind():
    v2 = T.legacy_theme_to_v2(_old_default_row(primary_color="javascript:", header_text_color="#12345",
                                               severity_low_color="#11223344"))
    assert v2["brand_color"] == T.DEFAULT_BRAND and v2["advanced"] == {}


# Helvetica (the old default) and no font are untouched → the new default pair.
@pytest.mark.parametrize("family,pair", [("Helvetica", "modern"), ("Times-Roman", "formal"),
                                         ("Courier", "classic"), (None, "modern"), ("Wingdings", "classic")])
def test_font_family_maps_to_a_pair(family, pair):
    assert T.legacy_theme_to_v2({"font_family": family})["font_pair"] == pair


@pytest.mark.parametrize("size,density", [(7, "compact"), (8, "compact"), (9, "compact"), (10, "normal"),
                                          (11, "spacious"), (14, "spacious"), (None, "normal"), ("x", "normal")])
def test_font_size_maps_to_density(size, density):
    assert T.legacy_theme_to_v2({"font_size_body": size})["density"] == density


# "banded" (the old default) and no cover are untouched → the new default cover.
@pytest.mark.parametrize("old,new", [("minimal", "light"), ("banded", "dark"), ("full_bleed_image", "image"),
                                     ("classified", "dark"), (None, "dark"), ("bogus", "dark"), ("light", "light")])
def test_cover_template_mapping(old, new):
    assert T.legacy_theme_to_v2({"cover_template": old})["cover_template"] == new


def test_legacy_output_feeds_derive_cleanly():
    v2 = T.legacy_theme_to_v2(_old_default_row(severity_medium_color="#D97706", severity_high_color="#c2410c"))
    ts = T.derive_tokens(v2)
    assert ts.rejected == []
    assert ts.tokens["rw-high"] == "#c2410c" and ts.tokens["rw-medium"] == "#a16207"


def test_v2_detection():
    assert T._is_v2({"schema_version": 2}) and T._is_v2({"brand_color": "#000000"})
    assert not T._is_v2({"schema_version": 1, "brand_color": "#000000"})
    assert not T._is_v2(SimpleNamespace(primary_color="#000000"))


def test_legacy_defaults_from_every_source_are_not_customisations():
    """Seeded system theme and create-form defaults count as untouched, so
    those themes get the new look (decision: new theme default for everyone)."""
    from schemas.report_theme import ReportThemeCreate
    from seed_defaults import _DEFAULT_REPORT_THEME
    from utils.reports.tokens import DEFAULT_BRAND, legacy_theme_to_v2

    form = {k: f.default for k, f in ReportThemeCreate.model_fields.items() if isinstance(f.default, str)}
    for row in (form, dict(_DEFAULT_REPORT_THEME)):
        v2 = legacy_theme_to_v2(row)
        assert v2["brand_color"] == DEFAULT_BRAND
        assert not any(k in v2["advanced"] for k in ("rw-secondary", "rw-table-head-bg", "rw-table-head-fg", "rw-grid"))

    custom = legacy_theme_to_v2({**form, "primary_color": "#0A7A3B", "table_header_bg": "#123456"})
    assert custom["brand_color"].lower() == "#0a7a3b"
    assert custom["advanced"]["rw-table-head-bg"].lower() == "#123456"
