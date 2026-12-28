"""Telling the league from the team names, and "Home/Away" matchups, with teams as ESPN lists them."""

import json

import pytest

from app import config
from app.formatting.sports import parse_sports
from app.sportsdata import espn, teamindex
from app.sportsdata.espn import Team


def pro(display, nickname):
    return Team(display=display, location=display.removesuffix(" " + nickname), short=nickname, nickname=nickname)


def club(display, short=None):
    return Team(display=display, location=display, short=short or display, nickname=display)


TEAMS = {
    "nfl": [pro("New York Giants", "Giants"), pro("Arizona Cardinals", "Cardinals"), pro("Kansas City Chiefs", "Chiefs"),
            pro("New York Jets", "Jets"), pro("Chicago Bears", "Bears"), pro("Detroit Lions", "Lions"),
            pro("Washington Commanders", "Commanders")],
    "cfl": [pro("BC Lions", "Lions"), pro("Montreal Alouettes", "Alouettes"), pro("Edmonton Elks", "Elks")],
    "mlb": [pro("San Francisco Giants", "Giants"), pro("St. Louis Cardinals", "Cardinals"), pro("Los Angeles Angels", "Angels"),
            pro("New York Yankees", "Yankees"), pro("Arizona Diamondbacks", "Diamondbacks"), pro("Texas Rangers", "Rangers"),
            pro("Houston Astros", "Astros")],
    "nhl": [pro("Boston Bruins", "Bruins"), pro("Florida Panthers", "Panthers"), pro("San Jose Sharks", "Sharks"),
            pro("Winnipeg Jets", "Jets"), pro("Los Angeles Kings", "Kings"), pro("New York Rangers", "Rangers")],
    "nba": [pro("Toronto Raptors", "Raptors"), pro("San Antonio Spurs", "Spurs"), pro("Chicago Bulls", "Bulls"),
            pro("Sacramento Kings", "Kings"), pro("Indiana Pacers", "Pacers"), pro("Washington Wizards", "Wizards")],
    "epl": [club("Chelsea"), club("Manchester United", "Man United"), club("Tottenham Hotspur", "Tottenham"),
            club("Newcastle United", "Newcastle"), club("Leicester City", "Leicester"), club("Arsenal")],
    "championship": [club("Derby County", "Derby"), club("Charlton Athletic", "Charlton"), club("West Ham United", "West Ham"),
                     club("Sheffield United", "Sheffield Utd"), club("Preston North End", "Preston")],
    "league-one": [club("Bolton Wanderers", "Bolton"), club("Peterborough United", "Peterborough")],
    "spfl": [club("Rangers"), club("Celtic")],
    "laliga": [club("Real Madrid")],
    "bundesliga": [club("Bayern Munich")],
    "aus.1": [club("Sydney FC", "Sydney"), club("Melbourne Victory", "Melb Victory")],
    "mls": [club("Atlanta United FC", "Atlanta")],
}


NOT_SOCCER = {"nfl", "cfl", "mlb", "nhl", "nba"}


def index_of(teams):
    return {code: [teamindex.team_names(t, code not in NOT_SOCCER) for t in ts] for code, ts in teams.items()}


@pytest.fixture
def index():
    teamindex.set_index(index_of(TEAMS))
    yield
    teamindex.set_index({})


def parsed(title, sub=None, cats=("Sports",)):
    i = parse_sports(title, sub, list(cats))
    return i.league, i.away_team, i.home_team


def test_league_from_full_names(index):
    assert parsed("Boston Bruins vs. Florida Panthers - Boston Bruins at Florida Panthers", None, ("Sports", "Hockey")) == (
        "nhl", "Boston Bruins", "Florida Panthers")
    assert parsed("All-Time Games", "2001 World Series, Game 7: New York Yankees at Arizona Diamondbacks", ("Baseball",)) == (
        "mlb", "New York Yankees", "Arizona Diamondbacks")
    assert parsed("Grey Cup Revisited - 2026: Montreal Alouettes vs. Edmonton Elks", None, ("Sports", "Football")) == (
        "cfl", "Edmonton Elks", "Montreal Alouettes")
    assert parsed("Sydney FC v Melbourne Victory", None, ("Sports", "Football"))[0] == "aus.1"
    assert parse_sports("Sydney FC v Melbourne Victory", None, ["Sports"]).league_name == "A-League"
    assert parsed("Atlanta United vs. Atlanta", None, ("Soccer",))[0] == "mls"  # "FC" dropped, short name


def test_nicknames_count_when_only_one_league_has_both(index):
    assert parsed("Giants at Angels")[0] == "mlb"  # Giants are NFL and MLB; Angels only MLB
    assert parsed("TSN Raptors in 30 - Raptors vs. Spurs")[0] == "nba"  # Spurs: San Antonio or Tottenham
    assert parsed("Panthers at Rangers")[0] == "nhl"
    assert parsed("Lions at Bears")[0] == "nfl"  # BC Lions are CFL, but the Bears aren't
    assert parsed("Rangers v Celtic", None, ("Football",))[0] == "spfl"
    assert parsed("Rangers vs. Astros", None, ("Baseball",))[0] == "mlb"


def test_ambiguous_pairs_need_the_category(index):
    assert parsed("Giants vs. Cardinals")[0] is None  # NFL and MLB both have the pair
    assert parsed("Giants vs. Cardinals", None, ("Sports", "Baseball"))[0] == "mlb"
    assert parsed("Giants vs. Cardinals", None, ("Sports", "American Football"))[0] == "nfl"
    assert parsed("Kings vs. Bulls")[0] == "nba"
    assert parsed("Kings vs. Jets")[0] == "nhl"


def test_other_sports_and_shows_are_not_claimed(index):
    assert parsed("Super Rugby", "Bulls v Kings", ("Sports", "Rugby union"))[0] is None
    assert parsed("Sharks v Chiefs", None, ("Rugby",))[0] is None
    assert parsed("West Side Story", "Jets vs. Sharks", ("Movie", "Musical"))[0] is None
    assert parsed("Jets vs. Sharks", None, ())[0] is None  # no categories: can't tell it's sport
    assert parsed("Real Madrid vs. Bayern Munich")[0] is None  # a European night: no one league has both
    assert parsed("Washington at Indiana", None, ("Basketball",))[0] is None  # cities alone: maybe college


def test_the_listings_own_league_wins(index):
    assert parsed("Premier League", "Arsenal v Chelsea") == ("epl", "Chelsea", "Arsenal")
    assert parsed("NFL Football", "Giants at Cardinals")[0] == "nfl"


def test_slash_matchups_need_known_teams(index):
    assert parsed("PL Greatest: Chelsea/Man Utd 1999") == ("epl", "Man Utd", "Chelsea")
    assert parsed("PL Greatest: Newc/Leics '97") == ("epl", "Leics", "Newc")
    assert parsed("PL Greatest Games:Man Utd/Derby'97") == ("epl", "Derby", "Man Utd")
    assert parsed("PL Greatest Games:Charlton/Man U '01") == ("epl", "Man U", "Charlton")
    assert parsed("Chelsea/Arsenal", None, ("Football",)) == ("epl", "Arsenal", "Chelsea")
    assert parsed("UEFA Champions League", "Bodø/Glimt") == ("uefa", None, None)
    assert parsed("EFL 15/16 Season Review") == ("", None, None)
    assert parsed("PL Greatest: Wimbledon/Oldham 1993")[1:] == (None, None)  # teams ESPN doesn't list now


def test_no_index_no_guesses():
    teamindex.set_index({})
    assert parsed("Boston Bruins at Florida Panthers") == (None, "Boston Bruins", "Florida Panthers")
    assert parsed("PL Greatest: Chelsea/Man Utd 1999") == ("epl", None, None)


def test_refresh_keeps_a_league_espn_doesnt_answer_for(monkeypatch):
    config.ensure_dirs()
    path = config.DATA_DIR / "team_index.json"
    path.write_text(json.dumps({"format": teamindex.FORMAT, "updated": 0, "leagues": {"nhl": [["Boston Bruins", "Bruins"]]}}),
                    encoding="utf-8")
    monkeypatch.setattr(teamindex, "_index", None)
    lists = {"basketball/nba": [pro("Chicago Bulls", "Bulls")]}
    monkeypatch.setattr(espn, "teams", lambda p: lists.get(p))
    assert teamindex.refresh()
    assert teamindex.leagues_for("Bruins") == {"nhl"} and teamindex.leagues_for("Chicago Bulls") == {"nba"}
    assert not teamindex.refresh()  # fresh for a week
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["leagues"]["nhl"] == [["Boston Bruins", "Bruins"]] and saved["updated"] > 0
    teamindex.set_index({})


def test_without_a_sports_category_teams_must_be_named_in_full(index):
    assert parsed("Boston Bruins vs. Florida Panthers - Boston Bruins at Florida Panthers", None, ())[0] == "nhl"
    assert parsed("All-Time Games", "1998: New York Yankees at Arizona Diamondbacks", ("Series",))[0] == "mlb"
    assert parsed("Sydney FC v Melbourne Victory", None, ())[0] == "aus.1"
    assert parsed("All-Time Games", "2002 World Series, Game 7: Giants at Angels", ("Series",))[0] is None
    assert parsed("TSN Raptors in 30 - Raptors vs. Spurs", None, ())[0] is None
    assert parsed("Boston Bruins vs. Florida Panthers", None, ("Movie",))[0] is None


def test_games_without_a_sports_category_get_the_sports_format(index):
    from app.formatting.formats import Formatter, normalize_formats

    f = Formatter(normalize_formats(None), "UTC", "http://thumbs:3000")
    bruins = {"title": "Boston Bruins vs. Florida Panthers - Boston Bruins at Florida Panthers"}
    assert f.classify(bruins)["id"] == "sports"
    assert f.format(bruins, 0, 7200)["icon"].startswith("http://thumbs:3000/nhl/Boston%20Bruins/Florida%20Panthers/")
    assert f.classify({"title": "All-Time Games", "sub_title": "1998: New York Yankees at Arizona Diamondbacks",
                       "categories": ["Series"]})["id"] == "sports_classics"
    assert f.classify({"title": "PL: Spurs v Arsenal Hlts"})["id"] == "sports_shows"
    assert f.classify({"title": "West Side Story", "sub_title": "Jets vs. Sharks", "categories": ["Movie"]})["id"] == "movie"
    assert f.classify({"title": "Godzilla vs. Kong", "categories": ["Movie"]})["id"] == "movie"
    assert f.classify({"title": "Celebrity Family Feud", "sub_title": "American Idol Men vs. American Idol Women",
                       "categories": ["Series"]})["id"] == "series"


def test_an_old_format_file_is_used_but_rebuilt(monkeypatch):
    config.ensure_dirs()
    path = config.DATA_DIR / "team_index.json"
    path.write_text(json.dumps({"updated": 9e12, "leagues": {"nhl": [["Bruins", "Boston Bruins"]]}}), encoding="utf-8")
    monkeypatch.setattr(teamindex, "_index", None)
    assert teamindex.leagues_for("Boston Bruins") == {"nhl"}
    monkeypatch.setattr(espn, "teams", lambda p: [pro("Boston Bruins", "Bruins")] if p == "hockey/nhl" else None)
    assert teamindex.refresh()
    assert teamindex.is_full_name("Boston Bruins") and not teamindex.is_full_name("Bruins")
    teamindex.set_index({})


# ------------------------------------------------------------------ a show's league


@pytest.fixture
def shows(index):
    from app.formatting import sports

    listings = [
        {"title": "All-Time Games", "sub_title": "2001 World Series, Game 7: New York Yankees at Arizona Diamondbacks",
         "categories": ["Series"]},
        {"title": "All-Time Games - 2005 World Series, Game 4: Houston Astros at Texas Rangers"},
        {"title": "Prem Classics", "sub_title": "Chelsea v Arsenal", "categories": ["Soccer"]},
        {"title": "Prem Classics", "sub_title": "Tottenham v Newcastle", "categories": ["Soccer"]},
        {"title": "Prem Classics", "sub_title": "Tottenham v Newcastle", "categories": ["Soccer"]},  # same listing again
        {"title": "Once", "sub_title": "Chelsea v Arsenal", "categories": ["Soccer"]},  # one listing: not enough
    ]
    sports.set_show_leagues(sports.learn_show_leagues(listings))
    yield sports
    sports.set_show_leagues({})


def test_show_names(shows):
    assert shows.show_key("All-Time Games - 2004 ALCS Game 5: Yankees at Red Sox", None) == "all-time games"
    assert shows.show_key("Prem Classics: Spurs v Arsenal", None) == "prem classics"
    assert shows.show_key("Live Prem Classics", "Spurs v Arsenal") == "prem classics"
    assert shows.show_key("SC - CFL Games of the Year", None) is None  # too short to be sure of
    assert shows.learn_show_leagues([]) == {}


def test_league_from_the_shows_other_listings(shows):
    info = parse_sports("All-Time Games", "2002 World Series, Game 7: Giants at Angels", ["Series"])
    assert (info.league, info.league_from_show, info.away_team, info.home_team) == ("mlb", True, "Giants", "Angels")
    assert parsed("All-Time Games - 2004 ALCS Game 5: Yankees at Rangers", None, ())[0] == "mlb"
    # Derby are in the Championship now; Man United are in the league the show is about.
    assert parsed("Prem Classics", "Manchester United v Derby County", ("Soccer",))[0] == "epl"
    assert parsed("Elsewhere", "Manchester United v Derby County", ("Soccer",))[0] is None
    assert not shows._fits_show_league("epl", "Derby", "Real Madrid", ["Soccer"])  # neither plays in it
    # A misspelled team.
    assert shows._fits_show_league("mlb", "New York Yankees", "Arizona Diamonbacks", ["Baseball"])
    assert not shows._fits_show_league("mlb", "New York Yankees", "Arizona Coyotes", ["Baseball"])
    assert not shows._fits_show_league("epl", "Derby", "Bruins", ["Soccer"])  # not both soccer teams
    assert not shows._fits_show_league("epl", "Chelsea", "Somewhere", ["Soccer"])  # an unknown team
    assert parsed("All-Time Games", "Giants at Angels", ("News",))[0] is None
    assert parsed("Once", "Manchester United v Derby County", ("Soccer",))[0] is None  # one listing isn't enough
    assert parse_sports("All-Time Games", "Giants at Angels", ["Series"], hints=False).league is None


def test_a_show_with_mixed_leagues_learns_nothing(index):
    from app.formatting import sports

    mixed = [{"title": "Classics", "sub_title": s, "categories": ["Sports"]} for s in (
        "Boston Bruins vs. Florida Panthers", "San Jose Sharks vs. Winnipeg Jets", "Chicago Bulls vs. Toronto Raptors")]
    assert sports.learn_show_leagues(mixed) == {}  # 2 of 3 is under 80%


def test_efl_division_from_the_teams(index):
    # Sky's live listings don't say the division; the teams do.
    assert parsed("Live EFL: Sheff Utd v West Ham Utd") == ("championship", "West Ham Utd", "Sheff Utd")
    assert parsed("Live EFL: Burnley v Preston NE")[0] == "epl"  # Burnley isn't known: the Premier League
    assert parse_sports("Live EFL: Sheff Utd v West Ham Utd", None, ["Sports"]).league_name == "EFL Championship"
    # Different divisions (a cup tie, or an old game): the Premier League, whose feeders game-thumbs searches.
    i = parse_sports("EFL 15/16: Bolton v Derby County", None, ["Sports"])
    assert (i.league, i.league_name) == ("epl", "EFL")
    assert parsed("EFL: Bolton v Peterborough Utd")[0] == "league-one"


def test_flags_for_international_games(index):
    assert parsed("Live 3rd ODI SA V BAN") == ("country", "Bangladesh", "South Africa")
    assert parsed("New Zealand v Bangladesh - 1st T20") == ("country", "Bangladesh", "New Zealand")
    assert parsed("Nations Championship 2026", "South Africa vs. France") == ("country", "France", "South Africa")
    assert parsed("2026 Global Lacrosse Games", "Men's: Canada vs. United States") == ("country", "United States", "Canada")
    # Not both countries: no flags ("Kent" would come out as Kentucky).
    assert parsed("County Cricket", "Surrey v Kent")[0] == ""
    assert parsed("Premiership Rugby - Sale Sharks vs. Exeter Chiefs")[0] == "prem"
    # "Georgia" is a college more often than a country.
    assert parsed("Women's College Volleyball", "Texas vs. Georgia")[0] == "ncaawvb"


def test_more_leagues_with_art():
    assert parse_sports("Saudi League Soccer", "Al Kholood vs. Al Hilal").league == "ksa.1"
    assert parse_sports("Women's College Soccer", "SEC Tournament: Texas vs. South Carolina").league == "ncaaws"
    assert parse_sports("Men's College Water Polo", "Stanford vs. UCLA").league == "ncaawp"
    assert parse_sports("Scottish Championship", "Ayr v Partick").league == "sch"
    assert parse_sports("IPL Cricket", "Mumbai Indians v Chennai Super Kings").league == "ipl"
