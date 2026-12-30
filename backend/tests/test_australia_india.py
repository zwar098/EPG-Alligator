"""Australian and Indian leagues: told from the listing, with the team names without the round,
league or show around them."""

import pytest

from app.api.espn import game_url
from app.formatting.sports import parse_sports
from app.formatting.sportsort import season_of
from app.formatting.teamnames import TeamNames
from app.sportsdata import espn, replays, teamindex, thumbs
from app.sportsdata.espn import Event, Team

SPORT, AUSSIE = ["Sports"], ["Australian rules football"]


@pytest.fixture(autouse=True)
def index():
    teamindex.set_index({
        "nba": [["Sacramento Kings", "Kings"], ["Atlanta Hawks", "Hawks"]],
        "nbl": [["Sydney Kings", "Kings"], ["Illawarra Hawks", "Hawks"]],
        "afl": [["Carlton"], ["Geelong Cats"], ["GWS Giants"]],
        "ind.1": [["Bengaluru FC", "Bengaluru"], ["Mumbai City FC", "Mumbai City"]],
    })
    yield
    teamindex.set_index({})


@pytest.mark.parametrize("title, sub, cats, league, home, away, note", [
    ("AFL - Round 7 Port Adelaide vs Geelong", None, SPORT, "AFL", "Port Adelaide", "Geelong", "Round 7"),
    ("AFL - Round 7 STK v WC", None, SPORT, "AFL", "St Kilda", "West Coast", "Round 7"),
    ("LIVE: AFL - Collingwood v Carlton", None, SPORT, "AFL", "Collingwood", "Carlton", None),
    ("AFL THRILLERS - 2014 R21 CAR v GEE", None, SPORT, "AFL", "Carlton", "Geelong", "Round 21"),
    ("Old Matches - 1994 GF West Coast v Geelong", None, AUSSIE, None, "West Coast", "Geelong", "Grand Final"),
    ("AFLW Mini - RND2 MEL v GWS", None, SPORT, "AFLW", "Melbourne", "GWS Giants", "Round 2"),
    ("AFL Women's Premiership Football", "Grand Final: North Melbourne Kangaroos v Melbourne Demons", AUSSIE,
     "AFLW", "North Melbourne Kangaroos", "Melbourne Demons", "Grand Final"),
    ("NRL - R10 Cowboys v Eels", None, SPORT, "NRL", "Cowboys", "Eels", "Round 10"),
    ("State of Origin", "Game 1: New South Wales Blues v Queensland Maroons", ["Rugby league"],
     "State of Origin", "New South Wales Blues", "Queensland Maroons", "Game 1"),
    ("NBL", "Tasmania Jackjumpers v Perth Wildcats", SPORT, "NBL", "Tasmania Jackjumpers", "Perth Wildcats", None),
    ("LIVE: WNBL - Tasmania Jewels vs. Sydney Flames", None, SPORT, "WNBL", "Tasmania Jewels", "Sydney Flames", None),
    ("Super Netball", "Grand Final: Adelaide Thunderbirds vs. Melbourne Vixens", ["Netball"], "Super Netball",
     "Adelaide Thunderbirds", "Melbourne Vixens", "Grand Final"),
    ("Mumbai City FC vs Inter Kashi; Indian Super League Highlights", None, SPORT, "Indian Super League",
     "Mumbai City FC", "Inter Kashi", None),
    ("Delhi Capitals v Gujarat Giants; TATA WPL Highlights", None, SPORT, "Women's Premier League",
     "Delhi Capitals", "Gujarat Giants", None),
    ("Manchester City v Hull City; Premier League", None, SPORT, "English Premier League", "Manchester City",
     "Hull City", None),
    ("ICC Mens T20 WC 2024: India vs England - 2nd Semi Final; Cricket Highlights", None, SPORT, "Cricket", "India",
     "England", "2nd Semi Final"),
    ("Test Cricket", "Australia v England - Day 4", ["Cricket"], "Cricket", "Australia", "England", None),
    ("Test Cricket", "Australia v New Zealand: Test 3 - Day 5", ["Cricket"], "Cricket", "Australia", "New Zealand", "Test 3"),
])
def test_league_and_clean_teams(title, sub, cats, league, home, away, note):
    info = parse_sports(title, sub, cats)
    assert (info.league_name, info.home_team, info.away_team, info.event_note) == (league, home, away, note)
    assert info.matchup("sport") == f"{home} v {away}"  # home first, as Australia and India say it


def test_leagues_with_artwork_have_a_code():
    codes = [parse_sports(t, None, SPORT).league for t in
             ("AFL - Carlton v Geelong", "NRL - Eels v Storm", "NBL - Kings v Hawks", "A v B; Indian Super League")]
    assert codes == ["afl", "nrl", "nbl", "ind.1"]


@pytest.mark.parametrize("title, sub, cats", [
    ("RTÉ News with ISL", None, ["News"]),  # Irish Sign Language
    ("1967 AFL Championship: Oilers at Raiders", None, ["Football"]),
    ("Arena Football", "AFL: Albany Firebirds at Orlando Predators", ["Football"]),
    ("WPL Rugby", "Berkeley v Glendale", ["Rugby"]),
    ("Bowls Premier League - BPL", None, SPORT),
])
def test_look_alikes_are_left_alone(title, sub, cats):
    assert not parse_sports(title, sub, cats).league


def test_round_words_stay_elsewhere():
    fishing = parse_sports("Bassmaster Elite Series", "Bassmaster Elite at St. Lawrence River, Day 4", SPORT)
    assert fishing.home_team == "St. Lawrence River, Day 4"
    info = parse_sports("SF Giants at LA Dodgers", None, ["Baseball"])
    assert info.away_team == "SF Giants"


def test_shared_nicknames_stay_the_bigger_leagues():
    assert parse_sports("Basketball", "Kings vs. Hawks", ["Basketball"]).league == "nba"
    assert parse_sports("Basketball", "Sydney Kings vs. Illawarra Hawks", ["Basketball"]).league == "nbl"
    names = TeamNames()
    assert names.full("Kings", "nbl", "Basketball") == "Sydney Kings"
    assert names.full("Kings", "nba", "Basketball") == "Sacramento Kings"
    assert names.full("Bengaluru", "ind.1", "Soccer") == "Bengaluru FC"
    assert names.full("Mumbai City FC", "ind.1", "Soccer") == "Mumbai City"


def test_afl_told_from_its_teams():
    assert parse_sports("Live Footy", "Carlton v Geelong Cats", AUSSIE).league == "afl"


def test_a_place_before_the_name_is_another_club():
    north, port = Team("North Melbourne", nickname="North Melbourne"), Team("Port Adelaide")
    assert not north.is_named("Melbourne") and not port.is_named("Adelaide")
    assert north.is_named("North Melbourne Kangaroos") and Team("Melbourne").is_named("Melbourne Demons")


def test_nrl_clubs_by_full_name():
    assert Team("Cowboys").is_named("North Queensland Cowboys")
    assert Team("Sharks").is_named("Cronulla-Sutherland Sharks")
    assert not Team("Broncos").is_named("North Queensland Cowboys")
    assert espn.nrl_club("Penrith") == "Panthers" and espn.nrl_club("Carlton") is None


def test_nrl_artwork_asks_for_the_nickname():
    """game-thumbs shows the Broncos for any NRL club named in full."""
    thumbs.set_answers({f"nrl|{n}": [a, 9e12] for n, a in {
        "North Queensland Cowboys": "wrong", "Cowboys": "ok", "Brisbane Broncos": "ok"}.items()})
    try:
        assert thumbs.art_path("nrl", "Brisbane Broncos", "North Queensland Cowboys") == "nrl/Brisbane%20Broncos/Cowboys"
    finally:
        thumbs.set_answers({})


def test_seasons(monkeypatch):
    from datetime import date, datetime, timezone
    assert season_of(date(2026, 5, 1), "afl") == season_of(date(2026, 9, 1), "nrl") == 2026
    assert season_of(date(2027, 2, 1), "nbl") == season_of(date(2027, 2, 1), "ind.1") == 2026
    # The NRL's whole season is one calendar year, asked for at once.
    asked = []
    monkeypatch.setattr(espn, "_cached", lambda key, keep, load: asked.append(key[-1]) or [
        Event(id="1", path="rugby-league/3", start=1, home=Team("Eels"), away=Team("Storm"))])
    may = int(datetime(2026, 5, 1, tzinfo=timezone.utc).timestamp())
    [path, _], = espn.targets_for("NRL", "nrl")
    assert len(replays.ReplayFinder._schedule_meetings([(path, ())], "Storm", "Eels", None, may)) == 1
    assert asked == [2026]


def test_rounds_from_espn():
    def event(path, season, week, **more):
        sides = [{"homeAway": w, "team": {"displayName": n}} for w, n in (("home", "Brisbane Lions"), ("away", "Carlton"))]
        payload = {"events": [{"id": "1", "date": "2026-04-26T05:15Z", "season": season, "week": {"number": week},
                               "competitions": [{"competitors": sides}], **more}]}
        return espn.parse_events(payload, path)[0].round
    afl, nrl = "australian-football/afl", "rugby-league/3"
    assert event(afl, {"type": 2}, 7) == 7
    assert event(afl, {"year": 2026}, 3, seasonType={"type": 3}) is None  # the semi finals
    assert event(nrl, {"type": 1, "slug": "2026-reg-nrl"}, 4) == 4
    assert event(nrl, {"type": 2, "slug": "2026-final-nrl"}, 1) is None
    assert event("football/nfl", {"type": 2}, 7) is None


@pytest.mark.parametrize("title, day", [
    ("AFL - Round 7 BRI v ADE", "2026-04-26"),  # not their semi final since
    ("AFL - Brisbane v Adelaide", "2026-09-12"),
    ("AFL - Round 9 BRI v ADE", None),  # they didn't play each other then: some other season's
])
def test_repeat_of_the_round_the_listing_names(monkeypatch, title, day):
    from datetime import datetime, timezone
    path = "australian-football/afl"
    lions, crows = Team("Brisbane Lions", id="11"), Team("Adelaide Crows", id="15")

    def game(when, rnd):
        return Event(when, path, int(datetime.fromisoformat(when + "T08:00+00:00").timestamp()), lions, crows, round=rnd)
    monkeypatch.setattr(espn, "fetch_day", lambda *a: [])
    monkeypatch.setattr(espn, "teams", lambda p: [lions, crows])
    monkeypatch.setattr(espn, "schedule", lambda p, team, season=None, post=False: (
        [game("2026-09-12", None)] if post else [game("2026-04-26", 7)]) if season in (None, 2026) else [])
    start = int(datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp())
    found = replays.ReplayFinder("Australia/Sydney").check(
        {"title": title, "categories": ["Sports"]}, start, start + 9000)
    assert (found[0]["original_air_date"] if found else None) == day


def test_no_espn_page_for_australian_basketball():
    assert game_url("1", "basketball/nbl") is None and game_url("1", "basketball/nba")


NBL_CASES = [
    ("LIVE: NBL - M United vs. Brisbane Bullets", None, ["Sport"], "Melbourne United"),
    ("Basketball", "M United v Sydney Kings", ["Basketball"], "Melbourne United"),
    ("Premier League", "M United v Arsenal", ["Soccer"], "M United"),
    ("Live Football", "M United v Chelsea", ["Sports"], "M United"),
    ("A-League", "M United v Sydney FC", ["Soccer"], "M United"),
]


@pytest.mark.parametrize("title, sub, categories, home", NBL_CASES)
def test_m_united_is_melbourne_only_in_basketball(title, sub, categories, home):
    assert parse_sports(title, sub, categories).home_team == home


@pytest.mark.parametrize("title, sub, first, second, note", [
    ("ATP 1000 Madrid", "Madrid SF 1 Alcaraz v Vacherot", "Alcaraz", "Vacherot", "Madrid Semi-Final 1"),
    ("ATP 1000", "Cincinnati SF1  Nakashima v Tiafoe", "Nakashima", "Tiafoe", "Cincinnati Semi-Final 1"),
    ("ATP 1000 Rome", "Rome Final Sinner v Ruud", "Sinner", "Ruud", "Rome Final"),
    ("ATP 500 Hamburg", "Hamburg QF 2 De Minaur v Paul", "De Minaur", "Paul", "Hamburg Quarter-Final 2"),
    ("ATP Finals", "Singles Final Zverev v Alcaraz", "Zverev", "Alcaraz", "ATP Finals - Singles Final"),
    ("ATP", "Nadal v Djokovic at Monte Carlo", "Nadal", "Djokovic", "Monte Carlo"),
    ("2027 United Cup Tennis", "Day 1 Group Stage CRO v. KAZ", "CRO", "KAZ", "Day 1 Group Stage"),
    ("2026 United Cup Tennis", "2026 United Cup Final POL v. SUI Match 1 'Iga Swiatek; Belinda Bencic'", "POL", "SUI",
     "Final - Match 1"),
    ("United Cup Encore", "United Cup 2027 - AUS v. GBR - 7", "AUS", "GBR", None),
    ("US Open 2026 Tennis", "Men's Final: Alexander Zverev v Ben Shelton", "Alexander Zverev", "Ben Shelton", "Men's Final"),
    # Two matches: neither one's players.
    ("ATP 500", "Halle SFs Zverev v Fritz / Tiafoe v Altmaier", None, None, None),
])
def test_tennis_rounds_are_not_part_of_a_player(title, sub, first, second, note):
    info = parse_sports(title, sub, ["Sports"])
    assert (info.home_team, info.away_team, info.event_note) == (first, second, note)


def test_sf_is_san_francisco_elsewhere():
    info = parse_sports("NFL Football", "SF 49ers v Rams", ["Football"])
    assert info.home_team == "SF 49ers"
