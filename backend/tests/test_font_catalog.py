"""The bundled font catalog (utils/reports/font_catalog.py) and the files it names."""
from __future__ import annotations

import re

import pytest

from utils.reports import font_catalog as FC


def test_every_catalogued_file_exists_and_is_a_font():
    sigs = {b"\x00\x01\x00\x00": "ttf", b"ttcf": "ttc", b"OTTO": "otf"}
    for name in FC.font_files():
        p = FC.FONT_DIR / name
        assert p.is_file(), name
        assert p.read_bytes()[:4] in sigs, name


def test_every_family_has_its_licence_file():
    for fam in FC.FAMILIES.values():
        lic = FC.FONT_DIR / fam.licence
        assert lic.is_file(), fam.licence
        if fam.licence != "LICENSE-DejaVu.txt":
            assert "SIL Open Font License" in lic.read_text(), fam.licence


def test_bundled_sizes_stay_small():
    plex = sum((FC.FONT_DIR / f.file).stat().st_size
               for n in ("RW Plex Sans", "RW Plex Mono") for f in FC.FAMILIES[n].faces)
    assert plex < 1_600_000            # section 5.3 budgeted about 1.5 MB
    cjk = (FC.FONT_DIR / "NotoSansCJK-Regular.ttc").stat().st_size
    assert cjk < 20_000_000            # decision 5: Regular only


def test_family_names_are_safe_css_identifiers_and_unique_per_face():
    for fam in FC.FAMILIES.values():
        assert re.fullmatch(r"RW [A-Za-z ]+", fam.name)
        keys = [(f.weight, f.style) for f in fam.faces]
        assert len(keys) == len(set(keys)), fam.name


def test_pairs_use_catalogued_families():
    assert set(FC.PAIRS) == {"classic", "formal", "modern"}
    assert FC.DEFAULT_PAIR == "modern"
    for p in FC.PAIRS.values():
        for fam in (p.heading, p.body, p.mono):
            assert fam in FC.FAMILIES
    assert FC.PAIRS["formal"].body == "RW Liberation Serif"
    assert FC.PAIRS["modern"].mono == "RW Plex Mono"


@pytest.mark.parametrize("legacy,pair", [("Helvetica", "classic"), ("Times-Roman", "formal"),
                                         ("Courier", "classic"), (None, "classic"), ("", "classic"),
                                         ("Arial", "classic")])
def test_legacy_font_family_mapping(legacy, pair):
    assert FC.pair_for_legacy(legacy) == pair


def test_font_path_only_answers_allowlisted_names():
    assert FC.font_path("IBMPlexSans-Regular.ttf") == FC.FONT_DIR / "IBMPlexSans-Regular.ttf"
    for bad in ("../fonts/IBMPlexSans-Regular.ttf", "/etc/passwd", "LICENSE-IBM-Plex.txt",
                "IBMPlexSans-Regular.ttf\x00", "ibmplexsans-regular.ttf", ""):
        assert FC.font_path(bad) is None


def test_font_face_css_declares_each_face_once():
    css = FC.font_face_css()
    srcs = re.findall(r"src:url\(rw-font:([^)]+)\)", css)
    assert sorted(srcs) == sorted(FC.font_files())
    assert "font-weight:600" in css and "font-style:italic" in css


def test_font_face_css_for_one_pair_adds_fallbacks_and_can_drop_cjk():
    p = FC.PAIRS["modern"]
    css = FC.font_face_css([p.heading, p.body, p.mono], cjk=False)
    assert "IBMPlexSans-SemiBold.ttf" in css and "DejaVuSans.ttf" in css
    assert "NotoSansCJK" not in css and "Liberation" not in css
    assert "NotoSansCJK-Regular.ttc" in FC.font_face_css([p.body])


def test_css_stack():
    assert FC.css_stack("RW Plex Sans") == "'RW Plex Sans', 'RW Symbol', 'RW CJK'"
    assert FC.css_stack("RW Plex Mono", cjk=False) == "'RW Plex Mono', 'RW Symbol'"
    with pytest.raises(KeyError):
        FC.css_stack("Arial")


def test_needs_cjk():
    assert FC.needs_cjk("脆弱性") and FC.needs_cjk("x", "취약점") and FC.needs_cjk("简体")
    assert not FC.needs_cjk("Łódź Київ — ✓", None, "")
