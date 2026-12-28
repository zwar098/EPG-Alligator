"""International football tournaments: their name and year in {league_title}, their qualifiers,
and their art (the tournament's league, else flags)."""

import time

import pytest

from app.formatting.sports import parse_sports
from app.sportsdata import thumbs


def sport(title, sub_title=None, categories=("Sports", "Soccer")):
    return parse_sports(title, sub_title, list(categories))


@pytest.mark.parametrize("title, sub_title, league, league_title", [
    ("2026 CONCACAF W Championship", "Final: Jamaica vs. Canada", "concacaf.womens.championship", "2026 CONCACAF W Championship"),
    ("CONCACAF W Championship 2026", "Jamaica vs. Canada", "concacaf.womens.championship", "2026 CONCACAF W Championship"),
    ("FIFA U-17 World Cup Qatar 2025", "Spain vs. Brazil", "fifa.world.u17", "2025 FIFA U-17 World Cup"),
    ("2026 FIFA World Cup", "Group A: Mexico vs. South Africa", "worldcup", "2026 FIFA World Cup"),
    ("Euro 2024", "Spain vs. England", "uefa.euro", "UEFA Euro 2024"),  # UEFA puts the year after
    ("UEFA Women's Euro", "England vs. Spain", "uefa.weuro", "UEFA Women's Euro"),  # no year given, none said
    ("2025 FIFA Club World Cup", "Final: Chelsea vs. PSG", "fifa.cwc", "2025 FIFA Club World Cup"),
    ("Copa America 2024", "Argentina vs. Colombia", "conmebol.america", "2024 Copa América"),
    ("AFCON 2025", "Nigeria vs. Egypt", "caf.nations", "2025 Africa Cup of Nations"),
    ("CONCACAF Gold Cup", "Mexico vs. Canada", "concacaf.gold", "CONCACAF Gold Cup"),
    ("SheBelieves Cup", "USA vs. Japan", "fifa.shebelieves", "SheBelieves Cup"),
])
def test_a_tournament_is_named_with_its_year(title, sub_title, league, league_title):
    info = sport(title, sub_title)
    assert (info.league, info.league_title_name("league"), info.league_title_name("viewer")) == (league, league_title, league_title)
    assert info.sport == "Soccer"


@pytest.mark.parametrize("title, sub_title, league, league_name, league_title", [
    ("2026 FIFA World Cup Qualifying", "Mexico vs. Panama", "country", "FIFA World Cup Qualifying", "2026 FIFA World Cup Qualifying"),
    ("CONCACAF World Cup Qualifier", "Mexico vs. Panama", "fifa.worldq.concacaf", "FIFA World Cup Qualifying", "FIFA World Cup Qualifying"),
    ("UEFA Euro 2028 Qualifying", "England vs. Wales", "uefa.euroq", "UEFA Euro Qualifying", "UEFA Euro 2028 Qualifying"),
])
def test_qualifiers(title, sub_title, league, league_name, league_title):
    info = sport(title, sub_title)
    assert (info.league, info.league_name, info.league_title) == (league, league_name, league_title)


def test_not_tournaments():
    # Leagues proper keep the sport; friendlies say what they are.
    assert sport("UEFA Champions League", "Arsenal vs. Chelsea").league_title_name("league") == "UEFA Champions League Football"
    f = sport("Women's International Soccer Friendlies", "France vs. Morocco")
    assert (f.league, f.league_title, f.home_team) == ("country", "Women's International Friendly", "France")
    # Names other sports share.
    assert sport("Cheltenham Gold Cup", None, ["Sports", "Horse Racing"]).league is None
    assert sport("Volleyball Nations League", "USA vs. Brazil", ["Sports", "Volleyball"]).league_title != "UEFA Nations League"
    for title, name in (("IBU World Cup Biathlon", "IBU Biathlon World Cup"), ("Live: IBU World Cup Biathlon", "IBU Biathlon World Cup"),
                        ("FIS Alpine Ski World Cup", "FIS Alpine Ski World Cup")):
        info = sport(title, "Hochfilzen: Women's Pursuit", ["Sports", "Skiing"])
        assert (info.league_name, info.league_title) == (name, None), title


def test_a_tournament_without_art_gets_flags():
    info = sport("2026 Arnold Clark Cup", "England vs. Germany")
    assert (info.league, info.league_title, info.away_team, info.home_team) == ("country", "2026 Arnold Clark Cup", "Germany", "England")


def test_national_teams_the_tournament_lacks_get_flags():
    now = time.time()
    thumbs.set_answers({"concacaf.womens.championship|Jamaica": ["ok", now], "concacaf.womens.championship|Canada": ["ok", now]})
    assert thumbs.art_path("concacaf.womens.championship", "Jamaica", "Canada") == "concacaf.womens.championship/Jamaica/Canada"
    thumbs.set_answers({"fifa.worldq.concacaf|Jamaica": ["ok", now], "fifa.worldq.concacaf|Canada": ["missing", now],
                        "country|Jamaica": ["ok", now], "country|Canada": ["ok", now]})
    assert thumbs.art_path("fifa.worldq.concacaf", "Jamaica", "Canada") == "country/Jamaica/Canada"
    assert "country|Canada" in thumbs.wanted("fifa.worldq.concacaf", "Jamaica", "Canada")
    thumbs.set_answers({})
