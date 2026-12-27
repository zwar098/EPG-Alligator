"""Filling "Teams TBA" listings from ESPN, using real listings and ESPN games from December 2026."""

from datetime import datetime, timezone

import pytest

from app.sportsdata import espn, tba


def ts(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def game(gid, start, home, away, networks=(), note="", home_loc="", away_loc=""):
    def side(name, loc, where):
        return {"homeAway": where, "team": {"id": gid + where[0], "displayName": name, "location": loc or name}}
    return {
        "id": gid, "date": start,
        "competitions": [{
            "competitors": [side(home, home_loc, "home"), side(away, away_loc, "away")],
            "broadcasts": [{"names": list(networks)}] if networks else [],
            "notes": [{"headline": note}] if note else [],
        }],
    }


# path -> ESPN (US Eastern) day -> games, as ESPN returned them
SCHEDULE = {
    "soccer/usa.1": {
        "20261205": [game("1", "2026-12-06T00:30Z", "New England Revolution", "Columbus Crew", ["Apple TV"])],
        "20261206": [
            game("2", "2026-12-06T17:00Z", "Charlotte FC", "FC Cincinnati", ["Apple TV"]),
            game("3", "2026-12-06T20:30Z", "FC Dallas", "St. Louis CITY SC", ["Apple TV", "FS1"]),
        ],
    },
    "football/college-football": {
        "20261205": [
            game("10", "2026-12-06T01:00Z", "Indiana Hoosiers", "UCLA Bruins", ["Fox"], "Big Ten Championship",
                 "Indiana", "UCLA"),
            game("11", "2026-12-06T01:00Z", "UTSA Roadrunners", "North Texas Mean Green", ["ABC"],
                 "American Championship", "UTSA", "North Texas"),
            game("12", "2026-12-06T03:00Z", "South Dakota Coyotes", "Northern Arizona Lumberjacks", ["ESPN"],
                 "FCS Championship - Second Round", "South Dakota", "Northern Arizona"),
        ],
    },
    # Saturday Oct 3, 2026: both ALDS series (TBS/truTV) and two NLDS games (FOX, FS1), as ESPN had them.
    "baseball/mlb": {
        "20261003": [
            game("50", "2026-10-03T17:00Z", "Cleveland Guardians", "Chicago White Sox", ["TBS", "truTV"], "ALDS - Game 1"),
            game("51", "2026-10-03T20:00Z", "Los Angeles Dodgers", "Atlanta Braves", ["FOX"], "NLDS - Game 1"),
            game("52", "2026-10-03T22:30Z", "Tampa Bay Rays", "New York Yankees", ["TBS", "truTV"], "ALDS - Game 1"),
            game("53", "2026-10-04T00:30Z", "Milwaukee Brewers", "San Diego Padres", ["FS1"], "NLDS - Game 1"),
        ],
        "20261012": [
            game("54", "2026-10-13T00:00Z", "Tampa Bay Rays", "Cleveland Guardians", ["TBS", "truTV"], "ALCS - Game 1"),
        ],
        # Made up: an ALDS and an NLDS game ten minutes apart.
        "20261005": [
            game("55", "2026-10-05T21:00Z", "Cleveland Guardians", "Chicago White Sox", [], "ALDS - Game 2"),
            game("56", "2026-10-05T21:10Z", "Los Angeles Dodgers", "Atlanta Braves", [], "NLDS - Game 2"),
        ],
    },
    # NHL first round, Apr 18 2026: an East and a West game at the same time on ESPN+/TNT-style
    # channels ESPN doesn't list (made up times; ESPN's labels).
    "hockey/nhl": {
        "20260418": [
            game("60", "2026-04-18T23:00Z", "Carolina Hurricanes", "Ottawa Senators", [], "East 1st Round - Game 1"),
            game("61", "2026-04-18T23:00Z", "Dallas Stars", "Minnesota Wild", [], "West 1st Round - Game 1"),
        ],
    },
    "basketball/nba": {
        "20260518": [
            game("62", "2026-05-19T00:30Z", "Oklahoma City Thunder", "San Antonio Spurs", [], "West Finals - Game 1"),
            game("63", "2026-05-19T00:40Z", "New York Knicks", "Cleveland Cavaliers", [], "East Finals - Game 1"),
        ],
    },
    "football/nfl": {
        "20260110": [
            game("64", "2026-01-10T21:30Z", "Carolina Panthers", "Los Angeles Rams", [], "NFC Wild Card Playoffs"),
            game("65", "2026-01-10T21:35Z", "Jacksonville Jaguars", "Buffalo Bills", [], "AFC Wild Card Playoffs"),
        ],
    },
    "soccer/fifa.world.u17": {
        "20261204": [
            game("20", "2026-12-04T13:00Z", "Mali U17", "Venezuela U17"),
            game("21", "2026-12-04T14:00Z", "Greece U17", "Senegal U17"),
        ],
    },
}


@pytest.fixture
def espn_calls(monkeypatch):
    calls = []

    def fetch(path, params, day):
        calls.append((path, day))
        return espn.parse_events({"events": SCHEDULE.get(path, {}).get(day, [])}, path)

    monkeypatch.setattr(espn, "fetch_day", fetch)
    return calls


def fill(title, sub, start, channel, minutes=120, cats=("Sports",)):
    d = {"title": title, "sub_title": sub, "categories": list(cats)}
    result = tba.TbaFiller().fill(d, ts(start), ts(start) + minutes * 60, channel)
    return result and (result[0].get(result[1]), result[1])


def test_fills_the_missing_team_from_the_game_on_that_network(espn_calls):
    assert fill("MLS Soccer", "TBA at FC Dallas", "2026-12-06T20:30", "Fox Sports 1") == (
        "St. Louis CITY SC at FC Dallas", "sub_title")


def test_how_far_the_game_may_start_from_the_listing(espn_calls):
    d = {"title": "MLS Soccer", "sub_title": "TBA at FC Dallas", "categories": ["Sports"]}
    start = ts("2026-12-06T20:30") - 3600
    finders = [tba.TbaFiller(), tba.TbaFiller(90 * 60)]
    assert [bool(f.fill(d, start, start + 3 * 3600, "Fox Sports 1")) for f in finders] == [False, True]
    assert finders[0].last_reason == "no_game" and finders[1].days_needed([(d, start, start + 7200)])


def test_known_team_finds_the_game_when_the_channel_is_unknown(espn_calls):
    # TSN isn't in ESPN's network lists; Columbus Crew is enough. ESPN files it under Dec 5 (Eastern).
    assert fill("MLS Soccer - Columbus Crew at TBA", None, "2026-12-06T00:30", "TSN 2") == (
        "MLS Soccer - Columbus Crew at New England Revolution", "title")
    assert ("soccer/usa.1", "20261205") in espn_calls


def test_keeps_the_round_and_uses_college_names(espn_calls):
    assert fill("College Football", "FCS Division I Championship, Second Round: Teams TBA", "2026-12-06T03:00", "ESPN") == (
        "FCS Division I Championship, Second Round: Northern Arizona at South Dakota", "sub_title")


def test_two_games_at_once_are_not_guessed(espn_calls):
    assert fill("College Football - Teams TBA", None, "2026-12-06T01:00", "TSN 3") is None


def test_the_network_picks_between_simultaneous_games(espn_calls):
    assert fill("College Football", "Teams TBA", "2026-12-06T01:00", "FOX - Boston, MA (WFXT)")[0] == "UCLA at Indiana"
    assert fill("College Football", "Teams TBA", "2026-12-06T01:00", "ABC - New York, NY (WABC)")[0] == "North Texas at UTSA"


def test_a_game_on_another_network_is_ruled_out(espn_calls):
    # The only MLS game at 17:00 is on Apple TV, not FS1.
    assert fill("MLS Soccer", "Teams TBA", "2026-12-06T17:00", "Fox Sports 1") is None


def test_youth_suffix_dropped_and_soccer_reads_home_first(espn_calls):
    assert fill("2026 FIFA U-17 World Cup", "Last 16: Teams TBA", "2026-12-04T12:48", "Fox Sports 2") == (
        "Last 16: Mali vs. Venezuela", "sub_title")


def test_named_team_must_be_in_the_game(espn_calls):
    assert fill("MLS Soccer", "TBA at Seattle Sounders", "2026-12-06T20:30", "Fox Sports 1") is None


def test_both_teams_tba(espn_calls):
    assert fill("MLB Baseball", "2026 ALCS: TBA vs TBA", "2026-10-13T00:00", "TSN 2") == (
        "2026 ALCS: Tampa Bay Rays vs. Cleveland Guardians", "sub_title")
    assert fill("MLB Baseball", "2026 ALCS: TBA at TBA", "2026-10-13T00:00", "TBS")[0] == (
        "2026 ALCS: Cleveland Guardians at Tampa Bay Rays")


def test_two_division_series_on_one_day(espn_calls):
    # Each ALDS listing gets the series playing in its slot.
    assert fill("MLB Baseball", "2026 ALDS: TBA at TBA", "2026-10-03T17:00", "TBS")[0] == (
        "2026 ALDS: Chicago White Sox at Cleveland Guardians")
    assert fill("MLB Baseball", "2026 ALDS: TBA at TBA", "2026-10-03T22:30", "TSN 2")[0] == (
        "2026 ALDS: New York Yankees at Tampa Bay Rays")
    assert fill("MLB Baseball", "2026 NLDS: TBA at TBA", "2026-10-04T00:30", "Fox Sports 1")[0] == (
        "2026 NLDS: San Diego Padres at Milwaukee Brewers")


def test_the_round_rules_out_the_other_league(espn_calls):
    # Ten minutes apart on a channel ESPN doesn't know: the round decides.
    assert fill("MLB Baseball", "ALDS Game 2: Teams TBA", "2026-10-05T21:05", "TSN 2")[0] == (
        "ALDS Game 2: Chicago White Sox at Cleveland Guardians")
    assert fill("MLB Baseball", "NLDS Game 2: Teams TBA", "2026-10-05T21:05", "TSN 2")[0] == (
        "NLDS Game 2: Atlanta Braves at Los Angeles Dodgers")
    # Without a round, two games that close together stay TBA.
    assert fill("MLB Baseball", "Teams TBA", "2026-10-05T21:05", "TSN 2") is None
    assert tba.playoff_round("2027 American League Division Series") == ("al", 2)
    assert tba.playoff_round("NLWC - Game 1") == ("nl", 1)


def test_conference_picks_the_game_in_other_leagues(espn_calls):
    assert fill("NHL Hockey", "Eastern Conference First Round, Game 1: Teams TBA", "2026-04-18T23:00", "Sportsnet ONE")[0] == (
        "Eastern Conference First Round, Game 1: Ottawa Senators at Carolina Hurricanes")
    assert fill("NHL Hockey", "Western Conference First Round: TBA at TBA", "2026-04-18T23:00", "Sportsnet ONE")[0] == (
        "Western Conference First Round: Minnesota Wild at Dallas Stars")
    assert fill("NBA Basketball", "Western Conference Finals, Game 1: Teams TBA", "2026-05-19T00:30", "TSN 2")[0] == (
        "Western Conference Finals, Game 1: San Antonio Spurs at Oklahoma City Thunder")
    assert fill("NBA Basketball", "Eastern Conference Finals, Game 1: Teams TBA", "2026-05-19T00:30", "TSN 2")[0] == (
        "Eastern Conference Finals, Game 1: Cleveland Cavaliers at New York Knicks")
    assert fill("NFL Football", "AFC Wild Card Game: TBA at TBA", "2026-01-10T21:30", "TSN 1")[0] == (
        "AFC Wild Card Game: Buffalo Bills at Jacksonville Jaguars")
    # No conference given: both games fit, so nothing is guessed.
    assert fill("NFL Football", "NFL Wild Card: TBA at TBA", "2026-01-10T21:30", "TSN 1") is None
    assert fill("NHL Hockey", "Stanley Cup Playoffs, First Round: Teams TBA", "2026-04-18T23:00", "Sportsnet ONE") is None


def test_round_names():
    r = tba.playoff_round
    assert r("East 1st Round - Game 3") == ("east", 1) == r("Eastern Conference First Round")
    assert r("East Semifinals - Game 2") == ("east", 2) == r("NBA Playoffs: Eastern Conference Semifinals")
    assert r("East 2nd Round - Game 4") == ("east", 2) == r("Stanley Cup Playoffs: Eastern Conference Second Round")
    assert r("West Finals - Game 1") == ("west", 3) == r("Western Conference Finals")
    assert r("West Final - Game 2") == ("west", 3) == r("Stanley Cup Playoffs: Western Conference Final")
    assert r("NBA Finals - Game 7") == (None, 4) == r("Stanley Cup Final - Game 1")
    assert r("NBA Play-In - East - 9th Place vs 10th Place") == ("east", 0) == r("Eastern Conference Play-In Tournament")
    assert r("AFC Divisional Playoffs") == ("afc", 2) == r("AFC Divisional Round")
    assert r("NFC Championship") == ("nfc", 3) == r("NFC Championship Game")
    assert r("Super Bowl LX") == (None, 4) == r("Super Bowl LXI")
    assert r("NFL Wild Card: TBA at TBA") == (None, 1)
    assert r("Pro Bowl Games") is None and r("Regular season") is None
    assert tba.same_round(("east", 1), (None, 1)) and not tba.same_round(("east", 1), ("west", 1))
    assert not tba.same_round((None, 2), (None, 3)) and tba.same_round(None, ("al", 2))


def test_leaves_other_listings_alone(espn_calls):
    assert fill("To Be Announced", None, "2026-12-05T21:30", "CBS - Boston, MA (WBZ)", cats=()) is None
    assert fill("Para Ice Hockey - Para Cup, Gold Medal: Teams TBA", None, "2026-12-05T19:30", "TSN 4") is None
    assert fill("College Football", "Alabama at Georgia", "2026-12-06T01:00", "ESPN") is None
    assert espn_calls == []  # none of these needed ESPN


def test_replay_at_another_time_stays_tba(espn_calls):
    assert fill("MLS Soccer", "TBA at FC Dallas", "2026-12-07T09:00", "Fox Sports 1") is None


def test_espn_not_knowing_the_teams_yet(monkeypatch):
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, day: espn.parse_events(
        {"events": [game("30", "2026-12-06T20:30Z", "TBD", "TBD", ["FS1"])]}, path))
    assert fill("MLS Soccer", "Teams TBA", "2026-12-06T20:30", "Fox Sports 1") is None


def test_espn_down(monkeypatch):
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, day: None)
    assert fill("MLS Soccer", "TBA at FC Dallas", "2026-12-06T20:30", "Fox Sports 1") is None


def test_parsing_and_networks():
    [e] = espn.parse_events({"events": [game("40", "2026-12-06T20:30Z", "FC Dallas", "TBD", ["ESPN+", "FS1"])]},
                            "soccer/usa.1")
    assert e.networks == {"espnplus", "fs1"} and e.away.tbd and not e.home.tbd
    assert espn.parse_events({"events": [{"id": "x", "date": "garbage"}]}, "soccer/usa.1") == []
    assert tba.channel_networks("ESPN2") == {"espn2"}
    assert tba.channel_networks("ESPN") == {"espn"}
    assert tba.channel_networks("TNT Sports 1") is None  # UK, not US TNT
    assert tba.channel_networks("TBS") == {"tbs"}
    assert tba.channel_networks("CBS Sports Network") == {"cbssn", "cbssportsnetwork"}
    assert tba.channel_networks("Sky Sports Premier League") is None


def test_fetch_day_caches_and_fails_soft(monkeypatch):
    import httpx

    espn.clear_cache()
    calls = []

    def boom(*a, **kw):
        calls.append(1)
        raise httpx.ConnectError("down")

    monkeypatch.setattr(espn.httpx, "get", boom)
    assert espn.fetch_day("soccer/usa.1", (), "20261206") is None
    assert espn.fetch_day("soccer/usa.1", (), "20261206") is None
    assert len(calls) == 1  # the failure is remembered for a few minutes
    espn.clear_cache()


def test_teams_from_another_source():
    d = {"title": "2026 FIFA U-17 World Cup", "sub_title": "Last 16: Teams TBA", "categories": ["Sports", "Soccer"]}
    japan = {"title": "2026 FIFA U-17 World Cup - Japan U17 vs. Colombia U17", "sub_title": None, "source": 5}
    out, field, source = tba.teams_from_sources(d, [japan])
    assert out["sub_title"] == "Last 16: Japan U17 vs. Colombia U17" and field == "sub_title" and source == 5
    # Sources that disagree, or another TBA, settle nothing.
    assert tba.teams_from_sources(d, [japan, {"title": "U-17 World Cup: Mali v Venezuela", "source": 6}]) is None
    assert tba.teams_from_sources(d, [{"title": "2026 FIFA U-17 World Cup", "sub_title": "Teams TBA", "source": 6}]) is None
    # A team the listing names must be on its side.
    dallas = {"title": "MLS Soccer", "sub_title": "TBA at FC Dallas"}
    assert tba.teams_from_sources(dallas, [{"title": "MLS Soccer", "sub_title": "St. Louis CITY SC at FC Dallas", "source": 5}])
    assert tba.teams_from_sources(dallas, [{"title": "MLS Soccer", "sub_title": "FC Dallas at LA Galaxy", "source": 5}]) is None
