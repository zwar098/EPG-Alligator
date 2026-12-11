"""CHANGELOG.md: each release's notes come from it (scripts/release_notes.py)."""

import importlib.util
from pathlib import Path

from app import config

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)


def test_this_version_is_in_the_changelog():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = release_notes.notes(text, config.APP_VERSION)
    assert notes, f"CHANGELOG.md needs a section for {config.APP_VERSION}"
    assert f"`ghcr.io/zwar098/epg-alligator:{config.APP_VERSION}`" in notes


def test_release_notes():
    text = """# Changelog

## [Unreleased]

## [1.1.0] - 2026-01-02

Something new, wrapped
over two lines.

### Added

- **A thing** that does
  something.
  - a detail
- Another.

```yaml
keep: as is
  wrapped: too
```

## [1.0.0] - 2026-01-01

First.

[1.1.0]: https://example.com/compare
"""
    got = release_notes.notes(text, "1.1.0")
    assert got.startswith("Something new, wrapped over two lines.\n\n### Added\n\n"
                          "- **A thing** that does something.\n  - a detail\n- Another.\n\n"
                          "```yaml\nkeep: as is\n  wrapped: too\n```\n")
    assert got.endswith("`ghcr.io/zwar098/epg-alligator:1.1.0`\n\n"
                        "**Every change:** https://github.com/zwar098/EPG-Alligator/compare/v1.0.0...v1.1.0\n")
    first = release_notes.notes(text, "1.0.0")
    assert first.startswith("First.\n\nImage") and "compare" not in first and "example.com" not in first
    assert release_notes.notes(text, "Unreleased") is None and release_notes.notes(text, "2.0.0") is None
