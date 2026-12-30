"""Skipping searches that can't match must never change an answer."""

import re

import pytest

from app.formatting import sports
from app.formatting.needles import Finder, needles
from app.formatting.notetext import RENAMES, Sponsors


@pytest.mark.parametrize("pattern, words", [
    (r"\bPremier League\b", ("premier league",)),
    (r"\bMLS\b|Major League Soccer", ("major league soccer", "mls")),
    (r"(?<!Women's )\bFA Cup\b(?! Classics)", ("fa cup",)),  # what may not be there isn't needed
    (r"(?:Sky Bet )?Championship", ("championship",)),  # nor what may be left out
    (r"World (?:Series|Cup) \d+", ("world ",)),
    (r"Copa América", ("copa am",)),
    (r"\d+/\d+", None),
    (r"NBA|\d+", None),  # one way to match needs no word
    (r"^(?!.*golf).*x", None),
])
def test_the_words_a_pattern_needs(pattern, words):
    assert needles(re.compile(pattern, re.I)) == words


def test_leagues_are_found_as_by_searching_them_all():
    texts = [name for _, name, _ in sports.LEAGUES]
    texts += [w for _, _, words in sports._LEAGUE_FINDER._entries for w in words or ()]
    texts += ["The River", "Copa América: Peru v Chile", "PREMİER LEAGUE", "Major League Baseball", "Ski World Cup | Alpine Skiing"]
    texts = [t for x in texts for t in (x, x.upper(), f"Live: {x} Soccer", f"{x} | Arsenal v Chelsea", f"College {x}", f"x{x}x")]
    for text in texts:
        assert sports._LEAGUE_FINDER.first(text) is next((e for e in sports._LEAGUE_RES if e[2].search(text)), None), text


def test_most_leagues_have_words_to_go_by():
    # If Python's own pattern reader changes, everything still works, only slower: this says so.
    without = [e for e in sports._LEAGUE_FINDER._entries if e[2] is None]
    assert len(without) < 25


def test_first_match_wins():
    entries = [re.compile(p, re.I) for p in (r"FA Cup\b", r"\d", r"Cup")]
    find = Finder(entries)
    assert find.first("The FA Cup 2") is entries[0]
    assert find.first("Cup 2") is entries[1]
    assert find.first("CUP") is entries[2] and find.first("Cap") is None


def test_every_sponsored_name_is_still_replaced():
    sponsors = Sponsors()
    for sponsored, plain in RENAMES:
        assert sponsored.lower() not in (sponsors.text(f"Live: {sponsored.upper()}, day 2") or "").lower()
        assert plain in sponsors.text(f"Live: {sponsored}, day 2")
    assert Sponsors([]).text("Carabao Cup") == "Carabao Cup"
