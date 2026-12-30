"""The plain words a pattern can't match without, to skip searching a text that has none of them.

Looking for a hundred leagues in every title takes a hundred searches, and nearly all of them find
nothing. "premier league" in the title is a far quicker question than the pattern's, so it's asked
first. The words are read from the pattern itself, so there's no second list to keep up; a pattern
that needs no particular word is always searched."""

from __future__ import annotations

import re

_SHORTEST = 2  # letters; one is in nearly every title


def needles(pattern: re.Pattern) -> tuple[str, ...] | None:
    """Lower-case words, at least one of which is in every ASCII text the pattern matches; None when
    there's no such set."""
    try:
        from re import _parser  # not public: without it every pattern is searched, as before

        found = _needed(_parser.parse(pattern.pattern, pattern.flags))
    except Exception:  # noqa: BLE001
        return None
    return tuple(sorted(found)) if found else None


def _needed(items) -> set[str] | None:
    """The best set for things that must all match in turn: the one whose shortest word is longest."""
    sets, run = [], ""
    for op, value in [*items, (None, None)]:
        name = str(op)
        if name == "LITERAL" and value < 128:
            run += chr(value).lower()
            continue
        if len(run) >= _SHORTEST:
            sets.append({run})
        run = ""
        inner = None
        if name == "BRANCH":
            each = [_needed(branch) for branch in value[1]]
            inner = set().union(*each) if all(each) else None
        elif name == "SUBPATTERN":
            inner = _needed(value[-1])
        elif name in ("MAX_REPEAT", "MIN_REPEAT") and value[0] >= 1:
            inner = _needed(value[2])
        if inner:
            sets.append(inner)
    return max(sets, key=lambda s: min(map(len, s)), default=None)


class Finder:
    """The first of some patterns to match a text, in their order."""

    def __init__(self, entries, pattern=lambda entry: entry):
        self._entries = [(entry, pattern(entry), needles(pattern(entry))) for entry in entries]

    def first(self, text: str):
        """The first entry whose pattern matches, or None."""
        if not text.isascii():  # letters such as "ı" match "i" in a pattern, but aren't it
            return next((entry for entry, rx, _ in self._entries if rx.search(text)), None)
        low = text.lower()
        for entry, rx, words in self._entries:
            if words is None:
                if rx.search(text):
                    return entry
                continue
            for word in words:
                if word in low:
                    if rx.search(text):
                        return entry
                    break
        return None
