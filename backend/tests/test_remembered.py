"""What a build remembers of the titles it has read: enough for the guide's size, and no more."""

import pytest

from app.formatting import sports
from app.formatting.sports import Remembered


@pytest.fixture(autouse=True)
def clean():
    yield
    sports.make_room(0)
    sports._parsed.clear()


def test_only_the_older_half_is_forgotten():
    kept = Remembered(3)
    for n in range(1, 5):
        kept.put(n, str(n))
    assert [kept.get(n) for n in (1, 2, 3, 4)] == ["1", "2", "3", "4"]
    for n in range(10, 40):
        kept.put(n, "x")
        assert kept.get(4) == "4"  # still in use, so it stays
    assert kept.get(1) is None and len(kept) <= 6


def test_room_follows_the_guide():
    least = sports._parsed.least
    sports.make_room(10)
    assert sports._parsed.half == least
    sports.make_room(least * 3)
    assert sports._parsed.half == least * 3
    sports.make_room(10)  # most channels unselected again
    assert sports._parsed.half == least


def test_a_big_guide_is_read_once(monkeypatch):
    monkeypatch.setattr(sports._parsed, "least", 5)
    sports.make_room(40)
    read = []
    real = sports._parse_sports
    monkeypatch.setattr(sports, "_parse_sports", lambda *a: read.append(a[0]) or real(*a))
    for _ in range(4):  # a build's passes over its listings
        for n in range(40):
            assert sports.parse_sports(f"Remembered {n}", None).sport is None
    assert len(read) == 40


def test_no_league_is_remembered_too():
    assert sports._search_leagues(0, "Remembered cooking show") is None
    assert sports._leagues_found.get((0, "Remembered cooking show")) is sports._NONE_FOUND
    assert sports._search_leagues(0, "Remembered cooking show") is None


@pytest.mark.parametrize("categories, title, sport", [
    (["Sports", "Soccer"], "Tennis special", "Soccer"),  # the categories come first
    (["Sports"], "Table for two: Darts", "Darts"),
    (["Sports", "American football"], "Football", "Football"),
    (["Drama"], "The River", None),
    (None, None, None),
])
def test_the_sport_by_its_words(categories, title, sport):
    assert sports.sport_of(None, None, categories, title) == sport
