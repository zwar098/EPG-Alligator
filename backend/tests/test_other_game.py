"""Sources listing different games in one slot aren't merged; different spellings of one game are."""

import pytest

from app.merge.engine import MergeOptions, merge_channel
from app.sportsdata import espn, teamindex
from app.sportsdata.othergame import other_game

from .test_merge import p


@pytest.fixture(autouse=True)
def index(monkeypatch):
    """As the real ones are: the index has no colleges, and no team by its city alone."""
    colleges = [espn.Team(f"{school} {name}", location=school, short=school, nickname=school) for school, name in (
        ("Pittsburgh", "Panthers"), ("James Madison", "Dukes"), ("Miami", "Hurricanes"),
        ("North Carolina", "Tar Heels"), ("Florida State", "Seminoles"))]
    monkeypatch.setattr(espn, "teams", lambda path: colleges if path == "football/college-football" else [])
    teamindex.set_index({
        "nfl": [["Dallas Cowboys", "Cowboys"], ["Philadelphia Eagles", "Eagles"], ["Miami Dolphins", "Dolphins"],
                ["Buffalo Bills", "Bills"]],
        "mls": [["Inter Miami CF", "Miami"], ["FC Dallas", "Dallas"]],
        "nhl": [["Seattle Kraken", "Kraken"], ["Vancouver Canucks", "Canucks"], ["Toronto Maple Leafs", "Maple Leafs"],
                ["Los Angeles Kings", "Kings"]],
        "epl": [["Manchester United", "Man United"], ["Aston Villa"], ["Tottenham Hotspur", "Spurs"], ["Liverpool"]],
    })
    yield
    teamindex.set_index({})


def game(sub, title="College Football"):
    return {"title": title, "sub_title": sub}


@pytest.mark.parametrize("a, b, different", [
    (game("Wasabi Fenway Bowl: James Madison vs. Pittsburgh"), game(None, "College Football - Miami at North Carolina"), True),
    (game("Miami at North Carolina"), game("Miami at Florida State"), True),  # one team in common
    (game("Miami at North Carolina"), game("North Carolina at Miami"), False),  # the other way round
    (game("Cowboys at Eagles", "NFL Football"), game("Dallas at Philadelphia", "NFL Football"), False),
    (game("Miami at Dallas", "NFL Football"), game("Dolphins at Cowboys", "NFL Football"), False),
    (game("Dolphins at Cowboys", "NFL Football"), game("Buffalo Bills at Philadelphia Eagles", "NFL Football"), True),
    (game("Seattle Kraken at Vancouver Canucks", "NHL Hockey"),
     game(None, "NHL Hockey - Toronto Maple Leafs at Los Angeles Kings"), True),
    (game("Manchester United v Aston Villa", "Premier League"), game("Man Utd v A.Villa", "Premier League"), False),
    (game("Spurs v Liverpool", "Premier League"), game("Tottenham Hotspur v Liverpool", "Premier League"), False),
    (game("Bath v Leicester Tigers", "Rugby"), game("Munster v Leinster", "Rugby"), False),  # teams nobody knows
    (game("Miami at North Carolina"), game(None), False),  # one doesn't say
])
def test_only_certainly_different_games(a, b, different):
    assert other_game(a, b) is different and other_game(b, a) is different


BOWL = "Wasabi Fenway Bowl: James Madison vs. Pittsburgh"


def test_another_games_details_are_left_out():
    sources = [[p(1, 0, 0, 3, "College Football", sub_title=BOWL)],
               [p(2, 1, 0, 3, "College Football - Miami at North Carolina", original_air_date="2026-10-31")],
               [p(3, 2, 0, 3, "College Football", sub_title="James Madison at Pittsburgh", desc="At Fenway Park.")]]
    [m] = merge_channel(sources, MergeOptions(), other_game)
    assert m.sources == [1, 3] and m.data["desc"] == "At Fenway Park." and "original_air_date" not in m.data


def test_the_best_source_that_names_teams_decides():
    """The top source only says College Football: the next one's game, and nothing of the third's."""
    sources = [[p(1, 0, 0, 3, "College Football")],
               [p(2, 1, 0, 3, "College Football", sub_title=BOWL)],
               [p(3, 2, 0, 3, "College Football", sub_title="Miami at North Carolina", desc="In Chapel Hill.")]]
    [m] = merge_channel(sources, MergeOptions(), other_game)
    assert m.sources == [1, 2] and m.data["sub_title"] == BOWL and "desc" not in m.data


def test_a_tba_listing_still_sees_that_sources_disagree():
    sources = [[p(1, 0, 0, 3, "College Football", sub_title="Teams TBA")],
               [p(2, 1, 0, 3, "College Football", sub_title=BOWL)],
               [p(3, 2, 0, 3, "College Football", sub_title="Miami at North Carolina")]]
    [m] = merge_channel(sources, MergeOptions(), other_game)
    assert [a["source"] for a in m.data["_alts"]] == [2, 3]


def test_majority_goes_by_the_game():
    sources = [[p(1, 0, 0, 3, "College Football", sub_title=BOWL)],
               [p(2, 1, 0, 3, "College Football", sub_title="Miami at North Carolina")],
               [p(3, 2, 0, 3, "College Football", sub_title="Miami at North Carolina", desc="In Chapel Hill.")]]
    [m] = merge_channel(sources, MergeOptions(mode="majority"), other_game)
    assert m.method == "majority" and m.sources == [2, 3] and m.data["sub_title"] == "Miami at North Carolina"
