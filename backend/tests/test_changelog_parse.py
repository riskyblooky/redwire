"""The in-app What's New popup and /changelog page show user-facing text only.

CHANGELOG.md keeps developer detail (endpoint paths, migration ids, column
names) in a per-release ``### Technical`` sub-section; ``_parse_changelog``
must drop that sub-section, and only that, from the body it serves.
"""

from routers import changelog


SAMPLE = """# Changelog

Intro text that belongs to no release.

## [Unreleased]

### Added
- Not released yet.

## [2.0.1] — 2026-02-02

### Added
- **Thing.** Users can do the thing.

### Technical
- Thing: `POST /things`, migration `abc123` adds `things.flag`.

### Fixed
- A fix users see.

## [2.0.0] — 2026-01-01

### Changed
- Older change.

### Technical
- Trailing technical list at the end of the file.
"""


def _parse(tmp_path, monkeypatch, text=SAMPLE):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(changelog, "CHANGELOG_PATH", path)
    return changelog._parse_changelog()


def test_technical_subsection_is_left_out(tmp_path, monkeypatch):
    entries = _parse(tmp_path, monkeypatch)
    assert [e["version"] for e in entries] == ["2.0.1", "2.0.0"]
    newer, older = entries
    assert "### Technical" not in newer["body"]
    assert "POST /things" not in newer["body"]
    assert "abc123" not in newer["body"]
    # The sections around it survive.
    assert "**Thing.** Users can do the thing." in newer["body"]
    assert "### Fixed" in newer["body"] and "A fix users see." in newer["body"]
    # A Technical list at the very end of the file is dropped too.
    assert "Trailing technical" not in older["body"]
    assert older["body"] == "### Changed\n- Older change."


def test_unreleased_and_preamble_are_not_entries(tmp_path, monkeypatch):
    entries = _parse(tmp_path, monkeypatch)
    bodies = " ".join(e["body"] for e in entries)
    assert "Not released yet" not in bodies
    assert "Intro text" not in bodies


def test_real_changelog_released_entries_have_no_technical_heading():
    for entry in changelog._parse_changelog():
        assert "### Technical" not in entry["body"], entry["version"]
