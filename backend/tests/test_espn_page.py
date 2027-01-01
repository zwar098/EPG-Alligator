"""The ESPN page: what the last build's listings say ESPN did with them."""

import pytest

from types import SimpleNamespace

from app.api import espn as page

CH = SimpleNamespace(name="ESPN2", number="202")


def listing(data, start=1000, stop=2000):
    return page.item(SimpleNamespace(id=1, start=start, stop=stop, data=data), CH)


def test_listings_espn_had_nothing_to_do_with_are_left_out():
    assert listing({"title": "SportsCenter", "_prov": {"title": 3}}) is None


def test_a_filled_tba_game():
    x = listing({
        "title": "College Football", "sub_title": "Second Round: Northern Arizona at South Dakota",
        "_prov": {"sub_title": "espn"},
        "_espn": {"id": "401934103", "league": "football/college-football", "home": "South Dakota",
                  "away": "Northern Arizona", "start": 5000, "note": "FCS Championship - Second Round",
                  "original": {"title": "College Football", "sub_title": "Second Round: Teams TBA"}},
    })
    assert x["kind"] == "teams" and x["changed"] == ["sub_title"]
    assert x["before"]["sub_title"] == "Second Round: Teams TBA"
    assert x["game"]["league"] == "NCAA Football"
    assert x["game"]["url"] == "https://www.espn.com/college-football/game/_/gameId/401934103"


def test_an_encore_and_a_soccer_link():
    x = listing({"title": "MLS Soccer", "_prov": {"sub_title": "espn", "previously_shown": "espn"},
                 "_espn": {"id": "7", "league": "soccer/usa.1", "home": "FC Dallas", "away": "St. Louis CITY SC",
                           "encore_of": 900, "original": {"title": "MLS Soccer", "sub_title": "TBA at FC Dallas"}}})
    assert x["kind"] == "encore" and x["encore_of"] == 900
    assert x["game"]["url"] == "https://www.espn.com/soccer/match/_/gameId/7"


def test_a_replay_with_its_date():
    x = listing({"title": "NHL Hockey", "original_air_date": "2026-12-08", "previously_shown": True,
                 "_prov": {"previously_shown": "espn", "original_air_date": "espn"},
                 "_espn_replay": {"id": "9", "league": "hockey/nhl", "home": "Winnipeg Jets",
                                  "away": "Philadelphia Flyers", "start": 800}})
    assert x["kind"] == "replay" and x["original_air_date"] == "2026-12-08"
    assert x["game"]["url"] == "https://www.espn.com/nhl/game/_/gameId/9"


def test_a_game_left_alone_says_why():
    x = listing({"title": "College Basketball", "_espn_league": "ncaam",
                 "_espn_check": {"replay": "live", "tba": "unsure"}})
    assert x["kind"] == "unchanged" and x["college"] == page.league_name("basketball/mens-college-basketball")
    assert {r["code"] for r in x["reasons"]} == {"live", "unsure"}
    assert all(r["text"] != r["code"] for r in x["reasons"])


def test_a_college_game_ESPN_only_recognised():
    x = listing({"title": "College Basketball", "sub_title": "Drake at Michigan State", "_espn_league": "ncaam"})
    assert x["kind"] == "college" and x["game"] is None


def test_no_link_for_sports_without_game_pages():
    assert page.game_url("1", "racing/f1") is None
    assert page.game_url(None, "hockey/nhl") is None
    for path in ("football/ufl", "football/cfl", "hockey/pwhl"):
        assert page.game_url("1", path) is None


@pytest.mark.parametrize("path, link", [
    ("hockey/nhl", "nhl/game/_/gameId/7"), ("basketball/nbl", "nbl/game/_/gameId/7"), ("soccer/eng.1", "soccer/match/_/gameId/7"),
    ("volleyball/womens-college-volleyball", "womens-college-volleyball/game/_/gameId/7"),
    ("rugby/267979", "rugby/match/_/gameId/7/league/267979"), ("rugby-league/3", "nrl/match/_/gameId/7/league/3"),
    ("australian-football/afl", "afl/game/_/gameId/7"), ("cricket/8044", "cricket/series/8044/game/7")])
def test_links_to_game_pages(path, link):
    assert page.game_url("7", path) == f"https://www.espn.com/{link}"


def test_every_sport_looked_up_has_a_link_or_is_known_to_have_none():
    from app.sportsdata import espn
    paths = {p for targets in [*espn._BY_CODE.values(), *(t for _, t in espn._BY_TEXT)] for p, _ in targets}
    assert {p for p in paths if not page.game_url("7", p)} == page._NO_GAME_PAGES
