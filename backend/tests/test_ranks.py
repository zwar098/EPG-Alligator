"""Team ranks: one poll per sport, game-time ranks first, {*_rank} variables and empty badges."""

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from app.formatting import artwork, sportsort
from app.formatting.formats import Formatter, normalize_formats
from app.sportsdata import espn, ranks
from app.sportsdata.espn import school_name  # the real one: conftest.py turns it off

NOW = datetime(2026, 11, 20, 12, tzinfo=timezone.utc).timestamp()
FRESH, STALE = "2026-11-18T08:00Z", "2026-09-01T08:00Z"


def entry(rank, tid, name):
    return {"current": rank, "team": {"id": tid, "location": name, "name": "Team", "abbreviation": name[:3].upper()}}


def poll_of(kind, date=FRESH, name=None, *teams):
    return {"type": kind, "name": name or kind.upper(), "date": date,
            "ranks": [entry(r, tid, n) for r, tid, n in teams]}


AP = poll_of("ap", FRESH, "AP Top 25", (1, "1", "Ohio State"), (5, "2", "Texas"), (7, "3", "Wake Forest"))
CFP = poll_of("cfp", FRESH, "Playoff Rankings", (1, "1", "Ohio State"), (3, "2", "Texas"))
COACHES = poll_of("usa", FRESH, "AFCA Coaches Poll", (2, "2", "Texas"), (6, "3", "Wake Forest"))


def ranked(teams):
    return {t.id: t.rank for t in teams}


def test_football_takes_the_playoff_rankings_alone_when_theyre_out():
    assert ranked(espn.choose_poll({"rankings": [AP, COACHES, CFP]}, NOW)) == {"1": 1, "2": 3}


def test_else_the_ap_poll_and_never_the_coaches():
    assert ranked(espn.choose_poll({"rankings": [COACHES, AP]}, NOW)) == {"1": 1, "2": 5, "3": 7}
    assert espn.choose_poll({"rankings": [COACHES]}, NOW) == []


def test_a_sport_with_one_poll_uses_it_but_never_seedings():
    uscho = poll_of("USCHOMENSPOLL", FRESH, "USCHO.com Poll", (4, "9", "Boston College"))
    seeds = poll_of("tournament", FRESH, "Tournament Seeds", (1, "8", "Maine"))
    assert ranked(espn.choose_poll({"rankings": [uscho, seeds]}, NOW)) == {"9": 4}
    assert espn.choose_poll({"rankings": [seeds]}, NOW) == []


def test_an_old_poll_means_no_ranks():
    old_ap = {**AP, "date": STALE}
    assert espn.choose_poll({"rankings": [old_ap]}, NOW) == []
    assert ranked(espn.choose_poll({"rankings": [{**CFP, "date": STALE}, AP]}, NOW)) == {"1": 1, "2": 5, "3": 7}


def test_unranked_is_no_rank():
    assert espn._rank(99) is None and espn._rank("7") == 7 and espn._rank(None) is None and espn._rank(0) is None


# --- one listing's ranks ---------------------------------------------------------------------

WAKE, MIAMI = espn.Team(id="3", display="Wake Forest Demon Deacons", location="Wake Forest"), \
    espn.Team(id="4", display="Miami Hurricanes", location="Miami")
GAME = {"title": "College Football", "sub_title": "Wake Forest at Miami", "categories": ["Sports"]}
DAY = datetime(2026, 11, 20, 17, tzinfo=timezone.utc)
START = int(DAY.timestamp())


@pytest.fixture
def espn_teams(monkeypatch):
    found = {"Wake Forest": WAKE, "Miami": MIAMI}
    monkeypatch.setattr(espn, "find_team", lambda path, name: found.get(name))
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, day: [])
    polls = []
    monkeypatch.setattr(espn, "poll", lambda path: polls.append(path) or
                        [espn.Team(id="3", display="Wake Forest", rank=7), espn.Team(id="99", display="Ohio State", rank=1)])
    return polls


def test_espns_game_gives_the_ranks_at_the_time(espn_teams):
    marker = {"away_id": "3", "home_id": "4", "away_rank": 12, "home_rank": 6}
    r = ranks.Ranker(timezone.utc)
    assert r.ranks({**GAME, "_espn_replay": marker}, START, sportsort.GAME_REPLAYS) == {"away": 12, "home": 6, "from": "game"}
    assert espn_teams == [] and r.from_games == 1


def test_a_listing_naming_the_home_team_first_is_turned_round(espn_teams):
    marker = {"away_id": "4", "home_id": "3", "away_rank": 6, "home_rank": 12}
    got = ranks.Ranker(timezone.utc).ranks({**GAME, "_espn": marker}, START, sportsort.GAMES)
    assert got == {"away": 12, "home": 6, "from": "game"}


def test_a_matched_game_with_neither_ranked_gets_none_not_this_weeks_poll(espn_teams):
    marker = {"away_id": "3", "home_id": "4", "away_rank": None, "home_rank": None}
    assert ranks.Ranker(timezone.utc).ranks({**GAME, "_espn_live": marker}, START, sportsort.GAMES) is None
    assert espn_teams == []


def test_otherwise_the_current_poll_for_games_and_recent_replays(espn_teams):
    r = ranks.Ranker(timezone.utc)
    assert r.ranks(GAME, START, sportsort.GAMES) == {"away": 7, "home": None, "from": "poll"}
    assert espn_teams == ["football/college-football"]
    recent = {**GAME, "original_air_date": "2026-11-15"}
    assert r.ranks(recent, START, sportsort.GAME_REPLAYS)["away"] == 7
    assert r.from_polls == 2


def test_no_poll_for_classics_old_or_undated_replays(espn_teams):
    r = ranks.Ranker(timezone.utc)
    assert r.ranks({**GAME, "original_air_date": "2026-11-01"}, START, sportsort.GAME_REPLAYS) is None
    assert r.ranks(GAME, START, sportsort.GAME_REPLAYS) is None
    assert r.ranks({**GAME, "original_air_date": "2026-11-15"}, START, sportsort.CLASSICS) is None
    assert espn_teams == []


def on_day(monkeypatch, day, *events):
    asked = []
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, d: asked.append(d) or (list(events) if d == day else []))
    return asked


def event(eid, away, home, away_rank=None, home_rank=None, **kw):
    return espn.Event(eid, "football/college-football", START, replace(home, rank=home_rank), replace(away, rank=away_rank),
                      set(), **kw)


@pytest.mark.parametrize("kind", [sportsort.GAME_REPLAYS, sportsort.CLASSICS])
def test_a_replay_its_source_dates_gets_that_days_ranks(espn_teams, monkeypatch, kind):
    # Marked a repeat with its air date by the source, so the build never looked for its game.
    on_day(monkeypatch, "20261101", event("1", MIAMI, WAKE, 3, 1))
    r = ranks.Ranker(timezone.utc)
    got = r.ranks({**GAME, "original_air_date": "2026-11-01"}, START, kind)
    assert got == {"away": 1, "home": 3, "from": "game"}  # turned round: ESPN has Wake Forest at home
    assert espn_teams == [] and r.from_games == 1


def test_a_dated_replay_with_neither_ranked_then_gets_none(espn_teams, monkeypatch):
    on_day(monkeypatch, "20261115", event("1", WAKE, MIAMI))
    assert ranks.Ranker(timezone.utc).ranks({**GAME, "original_air_date": "2026-11-15"}, START, sportsort.GAME_REPLAYS) is None
    assert espn_teams == []


def test_two_games_that_day_or_one_called_off_say_nothing(espn_teams, monkeypatch):
    old = {**GAME, "original_air_date": "2026-11-01"}
    on_day(monkeypatch, "20261101", event("1", WAKE, MIAMI, 3, 1), event("2", WAKE, MIAMI, 3, 1))
    assert ranks.Ranker(timezone.utc).ranks(old, START, sportsort.GAME_REPLAYS) is None
    on_day(monkeypatch, "20261101", event("1", WAKE, MIAMI, 3, 1, called_off=True))
    assert ranks.Ranker(timezone.utc).ranks(old, START, sportsort.GAME_REPLAYS) is None


def test_no_lookup_for_games_now_or_without_a_date(espn_teams, monkeypatch):
    asked = on_day(monkeypatch, "20261101")
    r = ranks.Ranker(timezone.utc)
    r.ranks({**GAME, "original_air_date": "2026-11-01"}, START, sportsort.GAMES)
    r.ranks(GAME, START, sportsort.GAME_REPLAYS)
    r.ranks({**GAME, "original_air_date": "2026-11-20"}, START, sportsort.GAME_REPLAYS)  # the showing's own day
    assert asked == []


def test_pro_games_and_shows_get_none(espn_teams):
    nfl = {"title": "NFL Football", "sub_title": "Jets at Patriots", "categories": ["Sports"]}
    assert ranks.Ranker().ranks(nfl, START, sportsort.GAMES) is None
    assert ranks.Ranker().ranks(GAME, START, sportsort.SHOWS) is None


def test_college_paths():
    assert ranks.college_path("ncaaf") == "football/college-football"
    assert ranks.college_path("nfl") is None and ranks.college_path(None) is None


# --- variables and badges --------------------------------------------------------------------

def values(d, **kw):
    f = Formatter(normalize_formats(None), "UTC", **kw)
    return f.variables(d, f.classify(d, START, START + 7200), START, START + 7200)


def test_rank_variables_in_both_styles():
    d = {**GAME, "_ranks": {"away": 7, "home": None, "from": "poll"}}
    v = values(d)
    assert v["away_rank"] == "7" and v["home_rank"] is None
    assert v["away_team_ranked"] == "#7 Wake Forest" and v["home_team_ranked"] == "Miami"
    assert v["matchup_ranked"] == v["matchup"].replace("Wake Forest", "#7 Wake Forest")
    assert values(d, rank_style="no")["matchup_ranked"].startswith("No. 7 Wake Forest")
    assert Formatter(normalize_formats(None), "UTC", rank_style="nonsense").rank_style == "hash"


def test_unranked_games_read_as_plain():
    v = values(GAME)
    assert v["away_rank"] is None and v["away_team_ranked"] == "Wake Forest" and v["matchup_ranked"] == v["matchup"]


def test_a_badge_for_an_unranked_team_is_left_out():
    art = {**artwork.default_art(), "params": {"badge": "#{away_rank}@tl,#{home_rank}@tr"}}
    assert artwork.build(art, {"thumb_path": "ncaaf/A/B", "away_rank": "7"}).endswith("badge=%237@tl")
    assert "badge" not in artwork.build(art, {"thumb_path": "ncaaf/A/B"})
    art["params"]["badge"] = "HD,{away_rank}@tl"
    assert artwork.build(art, {"thumb_path": "ncaaf/A/B"}).endswith("badge=HD")



# --- the artwork shows the teams in {matchup}'s order ------------------------------------------

def art(d, **kw):
    return Formatter(normalize_formats(None), "UTC", "http://thumbs:3000", **kw).format(d, START, START + 7200)["icon"]


SEC = {"title": "College Football", "sub_title": "SEC Championship: Texas vs. Georgia", "categories": ["Sports"],
       "_ranks": {"away": 1, "home": 3, "from": "poll"}}


def test_a_vs_listing_keeps_its_order_on_the_art():
    assert "/ncaaf/Texas/Georgia/" in art(SEC)
    assert "/ncaam/Drake/Michigan%20State/" in art({"title": "College Basketball", "sub_title": "Drake at Michigan State", "categories": ["Sports"]})
    epl = {"title": "Premier League", "sub_title": "Arsenal v Chelsea", "categories": ["Sports"]}
    assert "/Arsenal/Chelsea/" in art(epl)


def test_the_sport_matchup_style_reorders_the_art_too():
    assert "/ncaaf/Georgia/Texas/" in art(SEC, matchup_style="sport")  # "Georgia at Texas"
    epl = {"title": "Premier League", "sub_title": "Chelsea at Arsenal", "categories": ["Sports"]}
    assert "/Arsenal/Chelsea/" in art(epl, matchup_style="sport")  # "Arsenal v Chelsea"


def test_left_and_right_ranks_follow_the_art():
    v = values(SEC)
    assert v["matchup_ranked"] == "#3 Texas vs. #1 Georgia"
    assert (v["left_rank"], v["right_rank"]) == ("3", "1") and (v["away_rank"], v["home_rank"]) == ("1", "3")
    v = values(SEC, matchup_style="sport")
    assert v["matchup_ranked"] == "#1 Georgia at #3 Texas" and (v["left_rank"], v["right_rank"]) == ("1", "3")
    v = values({**GAME, "_ranks": {"away": 7, "home": None}})  # "Wake Forest at Miami"
    assert (v["left_rank"], v["right_rank"]) == ("7", None)


# --- colleges named as ESPN names them -------------------------------------------------------

def test_colleges_take_espns_school_names(monkeypatch):
    schools = [espn.Team(id="1", display="UTSA Roadrunners", location="UTSA", short="UTSA", nickname="Roadrunners"),
               espn.Team(id="2", display="North Texas Mean Green", location="North Texas", short="North Texas"),
               espn.Team(id="3", display="Pittsburgh Panthers", location="Pittsburgh", short="Pitt", nickname="Panthers")]
    monkeypatch.setattr(espn, "school_name", school_name)
    monkeypatch.setattr(espn, "teams", lambda path: schools)
    monkeypatch.setattr(espn, "_schools", {})
    monkeypatch.setattr(espn.Team, "score", lambda self, name: 100 if name in ("Texas-San Antonio", "UTSA") and self.id == "1"
                        else 100 if name == "North Texas" and self.id == "2" else 100 if name == "Pitt" and self.id == "3" else 0)
    assert school_name("ncaaf", "Texas-San Antonio") == "UTSA"
    assert school_name("ncaaf", "North Texas") is None  # already ESPN's
    assert school_name("ncaaf", "Pitt") is None  # never longer than the listing's
    assert school_name("ncaaf", "Nowhere State") is None and school_name("nfl", "Texans") is None

    game = {"title": "College Football", "sub_title": "American Championship: North Texas at Texas-San Antonio",
            "categories": ["Sports"], "_ranks": {"away": None, "home": 22}}
    v = values(game)
    assert (v["away_team"], v["home_team"], v["matchup"]) == ("North Texas", "UTSA", "North Texas at UTSA")
    assert v["matchup_ranked"] == "North Texas at #22 UTSA"
    assert "/ncaaf/North%20Texas/UTSA/" in art(game)
