"""The Rules page's league names, added leagues and team names, in the guide's text and lookups."""

import datetime

import pytest

from app.formatting import lists, sports
from app.formatting.formats import normalize_formats
from app.formatting.sports import parse_sports
from app.pipeline import make_formatter
from app.settings_store import DEFAULTS
from app.sportsdata import espn, teamindex

T0 = 1_798_400_000  # December 27, 2026


@pytest.fixture(autouse=True)
def clean():
    yield
    sports.set_added_leagues(())
    espn.set_own_names({})
    teamindex.set_index({})


def titles(d: dict, **values) -> tuple[str, str, dict]:
    """(title, {league_name}, the variables) of a game titled with {league_title} and its note."""
    fmts = normalize_formats(None)
    games = next(t for t in fmts["types"] if t["id"] == "sports")
    games["templates"]["title"] = "{league_title}[ - {event_note}]"
    f = make_formatter({**DEFAULTS, "sport_naming": "league", **values}, fmts)
    d = {"categories": ["Sports", "Sports event"], **d}
    return f.format(d, T0, T0 + 7200)["title"], f.variables(d, games, T0, T0 + 7200)


EPL = {"title": "Premier League", "sub_title": "Arsenal v Chelsea", "categories": ["Sports", "Soccer"]}


def test_a_leagues_name_is_used_as_typed():
    assert titles(EPL)[0] == "English Premier League Football"
    for left in ("English Premier League", "english premier league football", "English Premier League Soccer"):
        for naming in ("viewer", "league"):
            title, v = titles(EPL, league_names=f"{left} = Premier League", sport_naming=naming)
            assert (title, v["league_name"], v["league"]) == ("Premier League", "Premier League", "epl")
            assert v["_read"]["name"] == "English Premier League" and v["_read"]["own"]
    assert not titles(EPL, league_names="NFL = Pro Football")[1]["_read"]["own"]


def row(league: str, name: str = "", sport: bool = True) -> list[dict]:
    return [{"league": league, "name": name, "sport": sport}]


@pytest.mark.parametrize("d, rows, name, title", [
    (EPL, row("English Premier League", "EPL"), "EPL", "EPL Football"),
    (EPL, row("English Premier League", "EPL", False), "EPL", "EPL"),
    (EPL, row("English Premier League", "", False), "English Premier League", "English Premier League"),
    (EPL, row("English Premier League", "EPL Football"), "EPL Football", "EPL Football"),
    (EPL, row("NFL", "", False), "English Premier League", "English Premier League Football"),
    # None is ever added to these, whatever the row says.
    ({"title": "College Football", "sub_title": "Texas at Georgia"}, row("College Football", "CFB"), "CFB", "CFB"),
    ({"title": "College Football", "sub_title": "Texas at Georgia"}, row("College Football", "", False),
     "NCAA Football", "College Football"),
    ({"title": "2026 FIFA World Cup", "sub_title": "Mexico v South Korea"}, row("FIFA World Cup", "World Cup"),
     "World Cup", "2026 World Cup"),
    ({"title": "2026 FIFA World Cup", "sub_title": "Mexico v South Korea"}, row("FIFA World Cup", "", False),
     "FIFA World Cup", "2026 FIFA World Cup"),
])
def test_your_name_and_the_sport_are_separate(d, rows, name, title):
    got, v = titles(d, league_names=rows)
    assert (v["league_name"], got) == (name, title)


def test_the_page_shows_what_a_row_does():
    rows = [*row("English Premier League", "EPL"), *row("nba", "", False), *row("FIFA World Cup", "World Cup"),
            *row("ATP Tour"), *row("NFL Europe", "", False), *row("Super League", "SL"), *row("")]
    got = lists.league_shows(rows, "league", "Super League = Super League Rugby")
    year = datetime.date.today().year
    assert [(x["known"], x["name"], x["title"], x["sport"]) for x in got] == [
        (True, "EPL", "EPL Football", "Football"), (True, "NBA", "NBA", "Basketball"),
        (True, "World Cup", f"{year} World Cup", None), (True, "ATP Tour", "ATP Tennis", "Tennis"),
        (False, None, None, None), (True, "SL", "SL", None), (False, None, None, None)]
    for _, name, _ in sports.LEAGUES:  # every league the Rules page lists can be a row
        assert lists.league_shows(row(name), "league")[0]["known"], name


def test_the_variables_old_name_still_works():
    fmts = normalize_formats({"types": [{"id": "sports", "templates": {"title": "{league_sport||title}[ - {event_note}]"}}]})
    assert next(t for t in fmts["types"] if t["id"] == "sports")["templates"]["title"] == "{league_title||title}[ - {event_note}]"


def test_college_goes_by_what_the_guide_says():
    d = {"title": "College Football", "sub_title": "Texas at Georgia"}
    title, v = titles(d, league_names="College Football = CFB")
    assert title == "CFB" and v["league"] == "ncaaf" and v["_read"]["name"] == "College Football"
    assert titles(d, league_names="NCAA Football = CFB")[0] == "CFB"


def test_a_tournament_keeps_its_year():
    d = {"title": "2026 FIFA World Cup", "sub_title": "Group A: Mexico v South Korea"}
    assert titles(d)[0] == "2026 FIFA World Cup - Group A"
    assert titles(d, league_names="FIFA World Cup = World Cup")[0] == "2026 World Cup - Group A"
    assert titles(d, league_names="2026 FIFA World Cup = The Mundial")[0] == "The Mundial - Group A"
    q = {"title": "2026 FIFA World Cup Qualifying", "sub_title": "Jamaica v Honduras"}
    assert titles(q, league_names="FIFA World Cup = World Cup")[0] == "2026 World Cup Qualifying"


def test_united_cup_and_world_juniors_are_known():
    united = {"title": "Live Tennis: United Cup 2027", "sub_title": "Group D: France v Great Britain",
              "categories": ["Sports", "Sports event", "Tennis"]}
    title, v = titles(united)
    assert title == "2027 United Cup - Group D" and v["sport"] == "Tennis"
    assert titles({**united, "sub_title": "France v Great Britain"})[0] == "2027 United Cup"
    juniors = {"title": "2027 IIHF World Junior Championship", "sub_title": "Latvia U20 vs. Czechia U20",
               "categories": ["Sports", "Sports event", "Hockey"]}
    title, v = titles(juniors)
    assert title == juniors["title"] and v["sport"] == "Hockey" and v["home_team"] == "Latvia U20" and v["league"] == "iihf" and v["sport"] == "Hockey"
    assert parse_sports("Sheffield United Cup Classics", None, ["Soccer"]).league_name is None


def test_an_added_league():
    d = {"title": "Betfred Super League", "sub_title": "Grand Final: Warrington Wolves v Wakefield Trinity"}
    assert titles(d)[1]["league_name"] is None
    own = "Super League = Super League Rugby, Betfred Super League"
    title, v = titles(d, added_leagues=own)
    assert title == "Super League - Grand Final" and v["league"] == "" and v["_read"]["how"] == "added"
    assert titles(d, added_leagues=own, league_names="Super League = Rugby League")[0] == "Rugby League - Grand Final"
    # Whole words only, and a league the app knows keeps its games.
    assert titles({**d, "title": "Betfred Super Leagues"}, added_leagues=own)[1]["league_name"] is None
    assert titles(EPL, added_leagues="My League = Premier League")[1]["league"] == "epl"
    assert titles(d)[1]["league_name"] is None  # taken off the list again
    assert lists.added_leagues("X = a, , bb\nY =\nZ = c") == (("X", ("bb",)),)


def test_a_team_name_matches_at_espn_too():
    dundee = espn.Team("Dundee", "Dundee", "Dundee", "", "DUN")
    teamindex.set_index({"spfl": [["Dundee"], ["Celtic"]], "epl": [["Tottenham Hotspur", "Spurs"]],
                         "nba": [["San Antonio Spurs", "Spurs"]]})
    before = dundee.score("The Dark Blues")
    make_formatter({**DEFAULTS, "own_team_names": "The Dark Blues = Dundee\nSpurs = San Antonio Spurs"})
    assert before < 100 and dundee.score("The Dark Blues") == 100
    assert teamindex.leagues_for("The Dark Blues") == {"spfl"}
    assert teamindex.full_name_in("Spurs", "epl") == "Tottenham Hotspur"  # a built-in short name still works
    version = teamindex.version()
    make_formatter({**DEFAULTS, "own_team_names": "Spurs = San Antonio Spurs\nThe Dark Blues = Dundee"})
    assert teamindex.version() == version  # nothing changed: nothing worked out again
    make_formatter(DEFAULTS)
    assert dundee.score("The Dark Blues") == before and not teamindex.leagues_for("The Dark Blues")
