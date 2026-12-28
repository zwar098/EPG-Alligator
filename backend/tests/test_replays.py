"""Marking replays from ESPN, using real listings and ESPN results from December 2026."""

from datetime import datetime, timezone

import pytest

from app.formatting.sports import parse_sports as parse
from app.sportsdata import espn, replays


def ts(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def game(gid, start, home, away, home_loc="", away_loc="", venue="", time_valid=True, note="", post=False,
         postponed=False):
    def side(name, loc, where):
        return {"homeAway": where, "team": {"id": f"{gid}{where[0]}", "displayName": name, "location": loc or name}}
    return {"id": gid, "date": start, "competitions": [{
        "competitors": [side(home, home_loc, "home"), side(away, away_loc, "away")],
        "venue": {"fullName": venue}, "timeValid": time_valid, "notes": [{"headline": note}] if note else [],
        "status": {"type": {"name": "STATUS_POSTPONED" if postponed else "STATUS_FINAL"}}}],
        "seasonType": {"type": 3 if post else 2}}


# path -> ESPN (US Eastern) day -> games
SCOREBOARD = {
    "soccer/uefa.champions": {
        "20261209": [game("1", "2026-12-09T20:00Z", "Liverpool", "FC Porto"),
                     game("2", "2026-12-09T17:45Z", "Real Betis", "Como")],
        "20261216": [game("6", "2026-12-16T20:00Z", "FC Porto", "Liverpool")],  # the second leg
    },
    "hockey/nhl": {
        "20261208": [game("3", "2026-12-09T01:00Z", "Winnipeg Jets", "Philadelphia Flyers")],
        "20261209": [game("4", "2026-12-10T00:00Z", "New Jersey Devils", "Detroit Red Wings")],
        # ESPN's placeholder time (midnight Eastern) for a game whose time isn't set yet
        "20261211": [game("7", "2026-12-11T05:00Z", "Boston Bruins", "Toronto Maple Leafs", time_valid=False)],
    },
    # Red Sox at Yankees, Aug 28-30 2026, as ESPN has it: a doubleheader on Saturday.
    "baseball/mlb": {
        "20260828": [game("70", "2026-08-28T23:15Z", "New York Yankees", "Boston Red Sox")],
        "20260829": [game("71", "2026-08-29T17:05Z", "New York Yankees", "Boston Red Sox", note="Doubleheader - Game 1"),
                     game("72", "2026-08-29T23:15Z", "New York Yankees", "Boston Red Sox", note="Doubleheader - Game 2")],
        "20260830": [game("73", "2026-08-30T17:35Z", "New York Yankees", "Boston Red Sox")],
    },
    "football/college-football": {
        "20261212": [game("8", "2026-12-12T20:00Z", "Army Black Knights", "Navy Midshipmen", "Army", "Navy")],
    },
    "basketball/mens-college-basketball": {
        "20261209": [game("5", "2026-12-09T23:00Z", "Pittsburgh Panthers", "West Virginia Mountaineers",
                          "Pittsburgh", "West Virginia")],
    },
}
TEAMS = {
    "soccer/sco.1": [("257", "Rangers"), ("256", "Celtic")],
    "soccer/eng.league_cup": [("359", "Arsenal"), ("1", "Fleetwood Town")],
    "football/college-football": [("349", "Army Black Knights", "Army"), ("2426", "Navy Midshipmen", "Navy"),
                                  ("84", "Indiana Hoosiers", "Indiana"), ("194", "Ohio State Buckeyes", "Ohio State")],
    "soccer/eng.3": [("346", "Barnsley"), ("391", "Millwall")],
    "baseball/mlb": [("10", "New York Yankees"), ("2", "Boston Red Sox"), ("29", "Arizona Diamondbacks"),
                     ("12", "Seattle Mariners"), ("3", "Los Angeles Angels")],
    # This season's FA Cup has neither team; the leagues do.
    "soccer/eng.1": [("360", "Manchester United")],
    "soccer/eng.2": [("350", "Portsmouth")],
}
# (path, team id, season) -> games
SCHEDULES = {
    # This season's Old Firm game was at Celtic Park; last season's at Ibrox.
    ("soccer/sco.1", "257", None): [game("13", "2026-09-27T11:00Z", "Celtic", "Rangers")],
    ("soccer/sco.1", "257", 2025): [game("14", "2026-01-02T12:00Z", "Rangers", "Celtic")],
    ("soccer/eng.3", "391", None): [game("53", "2026-09-05T14:00Z", "Millwall", "Barnsley")],
    ("soccer/sco.1", "257", 2024): [game("10", "2024-09-01T11:00Z", "Celtic", "Rangers"),
                                    game("11", "2025-01-02T12:00Z", "Rangers", "Celtic"),
                                    game("12", "2025-03-16T12:00Z", "Celtic", "Rangers")],
    ("soccer/eng.league_cup", "359", None): [game("20", "2026-10-27T19:45Z", "Fleetwood Town", "Arsenal")],
    ("football/college-football", "2426", None): [game("30", "2026-12-12T20:00Z", "Army Black Knights", "Navy Midshipmen",
                                                       "Army", "Navy")],
    ("football/college-football", "194", 2025): [game("40", "2025-12-07T01:00Z", "Ohio State Buckeyes", "Indiana Hoosiers",
                                                      "Ohio State", "Indiana")],
    ("soccer/eng.3", "346", 2015): [game("50", "2015-08-18T18:45Z", "Millwall", "Barnsley", venue="The Den"),
                                    game("51", "2016-01-02T15:00Z", "Barnsley", "Millwall", venue="Oakwell"),
                                    game("52", "2016-05-29T14:00Z", "Barnsley", "Millwall", venue="Wembley Stadium")],
    # Man United's cup schedule is missing the tie; Portsmouth's has it.
    # 2004: the ALCS is only in the postseason schedule; ESPN's notes just say "ALCS".
    ("baseball/mlb", "10", 2004): [game("80", "2004-09-26T17:05Z", "Boston Red Sox", "New York Yankees")],
    ("baseball/mlb", "10", 2004, "post"): [
        game(str(81 + i), when, home, away, note="ALCS", post=True, postponed=i == 2) for i, (when, home, away) in enumerate([
            ("2004-10-12T23:00Z", "New York Yankees", "Boston Red Sox"), ("2004-10-13T23:00Z", "New York Yankees", "Boston Red Sox"),
            ("2004-10-16T00:00Z", "Boston Red Sox", "New York Yankees"),  # Game 3, rained out: ESPN keeps it as "postponed"
            ("2004-10-16T23:00Z", "Boston Red Sox", "New York Yankees"), ("2004-10-17T23:00Z", "Boston Red Sox", "New York Yankees"),
            ("2004-10-18T21:00Z", "Boston Red Sox", "New York Yankees"), ("2004-10-20T00:00Z", "New York Yankees", "Boston Red Sox"),
            ("2004-10-21T00:00Z", "New York Yankees", "Boston Red Sox")])],
    # 2001: ESPN lists Games 4 and 5 twice, the copies with notes "2635" and "2636".
    ("baseball/mlb", "10", 2001, "post"): [
        game(str(200 + i), when, home, away, note=note, post=True) for i, (when, home, away, note) in enumerate([
            ("2001-10-27T23:30Z", "Arizona Diamondbacks", "New York Yankees", ""),
            ("2001-10-29T00:30Z", "Arizona Diamondbacks", "New York Yankees", ""),
            ("2001-10-31T01:00Z", "New York Yankees", "Arizona Diamondbacks", ""),
            ("2001-11-01T01:00Z", "New York Yankees", "Arizona Diamondbacks", ""),
            ("2001-11-01T01:00Z", "New York Yankees", "Arizona Diamondbacks", "2635"),
            ("2001-11-02T01:00Z", "New York Yankees", "Arizona Diamondbacks", ""),
            ("2001-11-02T01:00Z", "New York Yankees", "Arizona Diamondbacks", "2636"),
            ("2001-11-04T00:30Z", "Arizona Diamondbacks", "New York Yankees", ""),
            ("2001-11-05T00:30Z", "Arizona Diamondbacks", "New York Yankees", "")])],
    # December: ESPN's current MLB season is next year's, with nothing played yet.
    ("baseball/mlb", "3", None): [game("300", "2027-04-02T02:00Z", "Los Angeles Angels", "Seattle Mariners")],
    ("baseball/mlb", "3", 2026): [game("301", "2026-06-20T02:00Z", "Los Angeles Angels", "Seattle Mariners"),
                                  game("302", "2026-09-14T02:00Z", "Los Angeles Angels", "Seattle Mariners")],
    ("baseball/mlb", "3", 2025): [game("303", "2025-09-14T02:00Z", "Los Angeles Angels", "Seattle Mariners")],
    ("soccer/eng.fa", "360", 2007): [game("60", "2008-02-16T17:15Z", "Manchester United", "Arsenal")],
    ("soccer/eng.fa", "350", 2007): [game("61", "2008-03-08T17:15Z", "Manchester United", "Portsmouth")],
    ("football/college-football", "2426", 2025): [game("31", "2025-12-13T20:00Z", "Navy Midshipmen", "Army Black Knights",
                                                       "Navy", "Army")],
}


@pytest.fixture
def espn_data(monkeypatch):
    calls = []

    def fetch_day(path, params, day):
        calls.append(("day", path, day))
        return espn.parse_events({"events": SCOREBOARD.get(path, {}).get(day, [])}, path)

    def teams(path):
        return [espn.Team(display=t[1], location=t[2] if len(t) > 2 else t[1], id=t[0]) for t in TEAMS.get(path, [])]

    def schedule(path, team_id, season=None, postseason=False):
        calls.append(("schedule", path, team_id, season) + (("post",) if postseason else ()))
        key = (path, team_id, season) + (("post",) if postseason else ())
        return espn.parse_events({"events": SCHEDULES.get(key, [])}, path)

    monkeypatch.setattr(espn, "fetch_day", fetch_day)
    monkeypatch.setattr(espn, "teams", teams)
    monkeypatch.setattr(espn, "schedule", schedule)
    return calls


def check(title, sub, start, minutes=120, cats=("Sports",), **flags):
    d = {"title": title, "sub_title": sub, "categories": list(cats), **flags}
    result = replays.ReplayFinder("America/New_York").check(d, ts(start), ts(start) + minutes * 60)
    return result and (result[0], result[1])


def test_live_game_is_marked_live_and_new(espn_data):
    out, fields = check("UCL: Liverpool v Porto", None, "2026-12-09T19:45")
    assert out["is_live"] and out["is_new"] and fields == ["is_live", "is_new"]
    assert out["_espn_live"]["home"] and "previously_shown" not in out
    out, fields = check("NHL Hockey", "Detroit Red Wings at New Jersey Devils", "2026-12-10T00:00", is_new=True)
    assert out["is_live"] and fields == ["is_live"]


def test_live_game_flagged_repeat_by_the_source_loses_the_flag(espn_data):
    # SkyCast alt-casts of a live game come flagged as repeats.
    out, fields = check("UCL: Liverpool v Porto", None, "2026-12-09T19:45", previously_shown=True,
                        previously_shown_date="2026-12-01")
    assert out["is_live"] and out["is_new"]
    assert "previously_shown" not in out and "previously_shown_date" not in out
    assert fields == ["is_live", "is_new", "previously_shown"]


# Rugby has no team schedules at ESPN: a competition's whole calendar year comes at once.
URC, PREM = "rugby/270557", "rugby/267979"
RUGBY_YEARS = {
    (URC, "2025"): [game("r0", "2025-12-27T15:00Z", "Edinburgh", "Glasgow Warriors")],
    (URC, "2026"): [game("r1", "2026-05-09T15:00Z", "Glasgow Warriors", "Edinburgh"),
                    game("r2", "2026-12-19T13:30Z", "Zebre", "Benetton Treviso"),
                    game("r3", "2026-12-27T13:30Z", "Benetton Treviso", "Zebre"),
                    game("r4", "2026-12-27T15:00Z", "Edinburgh", "Glasgow Warriors")],
    (PREM, "2026"): [game("r5", "2026-10-03T14:00Z", "Bristol Rugby", "Newcastle Falcons")],
}


@pytest.fixture
def rugby(monkeypatch):
    def get_json(url, params=None):
        path, day = "/".join(url.split("/")[-3:-1]), params["dates"]
        assert url.endswith("/scoreboard")  # never a team's schedule: ESPN's rugby ones fail
        events = [e for (p, _), es in RUGBY_YEARS.items() if p == path for e in es]
        return {"events": [e for e in events if e["date"].replace("-", "").startswith(day)]}

    monkeypatch.setattr(espn, "get_json", get_json)
    monkeypatch.setattr(espn, "save_cache", lambda: None)
    espn.clear_cache()
    yield
    espn.clear_cache()


def test_a_rugby_replay_gets_the_day_it_was_played(rugby):
    # Sportsnet World gives the showing's own day as the air date.
    out, _ = check("United Rugby Championship", "Edinburgh vs. Glasgow Warriors", "2026-12-29T01:00",
                   previously_shown=True, original_air_date="2026-12-28")
    assert out["original_air_date"] == "2026-12-27" and out["_espn_replay"]["id"] == "r4"


def test_a_rugby_match_on_now_is_live(rugby):
    out, _ = check("United Rugby Championship", "Edinburgh vs. Glasgow Warriors", "2026-12-27T14:55")
    assert out["is_live"] and out["_espn_live"]["id"] == "r4"


def test_an_older_rugby_match_is_found_without_a_team_schedule(rugby):
    out, _ = check("PREM Rugby", "Bristol Bears v Newcastle Red Bulls", "2026-12-29T01:00")
    assert out["original_air_date"] == "2026-10-03"
    out, _ = check("Premiership Rugby", "Bristol Rugby v Newcastle Falcons", "2026-12-29T01:00")  # their old names
    assert out["original_air_date"] == "2026-10-03"
    out, _ = check("United Rugby Championship 2025/26", "Glasgow Warriors v Edinburgh", "2026-12-20T01:00")
    assert out["original_air_date"] == "2026-05-09"  # the season's spring half


def test_leagues_espn_covers():
    def path(title, sub, cats):
        info = parse(title, sub, cats)
        return [p for p, _ in espn.targets_for(" | ".join((title, sub, *cats)), info.league)]
    assert path("PWHL Hockey", "New York Sirens at Seattle Torrent", ["Hockey"]) == ["hockey/pwhl"]
    assert path("Live: Big Bash", "Hobart Hurricanes v Melbourne Stars", ["Cricket"]) == ["cricket/8044"]
    assert path("Women's Big Bash", "Hobart Hurricanes v Melbourne Stars", ["Cricket"]) == []
    assert path("2026 World Baseball Classic", "Final: Venezuela vs. United States", ["Baseball"]) == ["baseball/world-baseball-classic"]
    assert path("Saudi League Soccer", "Al Nassr vs. Al Hilal", ["Soccer"]) == ["soccer/ksa.1"]
    assert path("Women's College Soccer", "Virginia vs. North Carolina", ["Soccer"]) == ["soccer/usa.ncaa.w.1"]
    assert espn.home_first("cricket/8044") and not espn.home_first("soccer/usa.ncaa.w.1")


def test_a_world_baseball_classic_final(rugby, monkeypatch):
    # Not in the teams' schedules, only among the year's games.
    def get_json(url, params=None):
        assert url.endswith("world-baseball-classic/scoreboard")
        return {"events": [game("w1", "2026-03-18T00:00Z", "United States", "Venezuela")] if params["dates"] in ("2026", "20260317") else []}
    monkeypatch.setattr(espn, "get_json", get_json)
    out, _ = check("2026 World Baseball Classic", "Final: Venezuela vs. United States", "2027-01-02T06:00")
    assert out["original_air_date"] == "2026-03-17"


def test_the_rugby_home_side_comes_first(rugby):
    out, _ = check("United Rugby Championship", "Zebre Parma vs. Benetton", "2026-12-29T01:00")
    assert out["original_air_date"] == "2026-12-19"  # not the later one, at Benetton
    out, _ = check("United Rugby Championship", "Benetton vs. Zebre Parma", "2026-12-29T01:00")
    assert out["original_air_date"] == "2026-12-27"


@pytest.mark.parametrize("text, code, path", [
    ("PREM Rugby", None, "rugby/267979"), ("Gallagher Premiership", None, "rugby/267979"),
    ("Gallagher Premiership Rugby", None, "rugby/267979"), ("Premiership Women's Rugby", None, None),
    ("United Rugby Championship", "urc", "rugby/270557"), ("Six Nations", "6n", "rugby/180659"),
    ("U20 Six Nations", "6n", None), ("Investec Champions Cup", None, "rugby/271937"),
    ("CONCACAF Champions Cup | Soccer", None, None), ("Champions Cup | Sports | Rugby", None, "rugby/271937"),
    ("Challenge Cup | Rugby union", None, "rugby/272073"), ("Challenge Cup | Rugby League", None, None),
    ("Top 14", None, "rugby/270559"), ("Super Rugby Pacific", None, "rugby/242041"), ("Super Rugby Aupiki", None, None),
])
def test_which_rugby_competition(text, code, path):
    got = espn.targets_for(text, code)
    assert (got[0][0] if got else None) == path


def live_title(title, **flags):
    return replays.live_in_title({"title": title, "categories": ["Sports"], **flags}, "2026-12-09")


def test_live_in_the_title():
    out, fields = live_title("Live EFL: Bolton v Blackburn", previously_shown=True)
    assert out["is_live"] and out["is_new"] and "previously_shown" not in out
    assert fields == ["is_live", "is_new", "previously_shown"]
    assert live_title("LIVE: Rangers v Celtic")[0]["is_live"]
    assert live_title("Live Bundesliga Football") is None  # not a game
    assert live_title("Liverpool v Porto") is None  # no "Live"
    assert live_title("Live EFL: Bolton v Blackburn", is_live=True) is None  # already live
    assert live_title("Live EFL: Bolton v Blackburn", original_air_date="2026-12-01") is None  # dated earlier
    assert live_title("Live EFL: Bolton v Blackburn", original_air_date="2026-12-09")[0]["is_live"]


def test_live_in_the_title_of_any_sport():
    d = {"title": "Live Abu Dhabi F1 GP: Qualifying", "categories": ["Sports"]}
    assert replays.live_in_title(d, "2026-12-09") is None  # no teams, and nothing says it's sport
    assert replays.live_in_title(d, "2026-12-09", lambda: True)[0]["is_live"]
    assert replays.live_in_title({"title": "Live with Kelly and Mark"}, "2026-12-09", lambda: False) is None
    # A talk show whose subtitle reads like a game ("Shopping Day at Live") isn't one.
    kelly = {"title": "Live with Kelly and Mark", "sub_title": "Shopping Day at Live", "categories": ["Talk"]}
    assert replays.live_in_title(kelly, "2026-12-09", lambda: False) is None
    # No categories yet to say it's sport: two teams in the title do.
    assert replays.live_in_title({"title": "Live UCoL: Brighton v Monaco"}, "2026-12-09", lambda: False)[0]["is_live"]


def test_overnight_encore_of_tonights_game(espn_data):
    out, fields = check("UCL: Liverpool v Porto", None, "2026-12-10T01:00")
    assert out["previously_shown"] and out["original_air_date"] == "2026-12-09" and out["_espn_dated"]
    assert fields == ["previously_shown", "original_air_date"]


def test_source_repeat_with_the_showing_day_as_air_date_is_corrected(espn_data):
    # NHL Network gave the replay's own day; the game was the night before (Eastern).
    out, fields = check("NHL Hockey", "Philadelphia Flyers at Winnipeg Jets", "2026-12-09T17:00",
                        previously_shown=True, original_air_date="2026-12-09", is_new=True)
    assert out["original_air_date"] == "2026-12-08" and "is_new" not in out
    assert fields == ["previously_shown", "is_new", "original_air_date"]


def test_source_with_an_earlier_air_date_or_live_flag_is_trusted(espn_data):
    assert check("NHL Hockey", "Philadelphia Flyers at Winnipeg Jets", "2026-12-09T17:00",
                 original_air_date="2026-12-08") is None
    assert check("UCL: Real Betis v Como", None, "2026-12-10T00:00", is_live=True) is None
    assert espn_data == []


def test_game_still_on_is_not_a_replay(espn_data):
    # West Virginia vs. Pittsburgh started 90 minutes before this listing: joined in progress.
    assert check("College Basketball", "West Virginia vs. Pittsburgh", "2026-12-10T00:30") is None
    out, _ = check("College Basketball", "West Virginia vs. Pittsburgh", "2026-12-10T05:00", previously_shown=True)
    assert out["original_air_date"] == "2026-12-09"


def test_preview_before_the_game_is_not_a_replay(espn_data):
    assert check("UCL: Liverpool v Porto", None, "2026-12-09T09:00") is None
    # Army-Navy is on Dec 12: two days before, an unmarked half-hour "Navy vs. Army" is a preview...
    assert check("College Football", "Navy vs. Army", "2026-12-10T02:00", minutes=30) is None
    # ...but a whole game's slot is a replay, last year's game.
    out, _ = check("College Football", "Navy vs. Army", "2026-12-10T02:00", minutes=180)
    assert out["original_air_date"] == "2025-12-13"


def test_series_encores_between_games(espn_data):
    # Friday night's game shown Saturday morning, before the doubleheader; the source doesn't mark it.
    out, _ = check("MLB Baseball", "Boston Red Sox at New York Yankees", "2026-08-29T13:00", minutes=180)
    assert out["original_air_date"] == "2026-08-28"
    # A half-hour show before Saturday's games is a preview.
    assert check("MLB Baseball", "Boston Red Sox at New York Yankees", "2026-08-29T13:00", minutes=30) is None


def test_doubleheader_game_number(espn_data):
    def aired(sub):
        out, _ = check("MLB Baseball", sub, "2026-08-30T09:00", minutes=180)
        return out["original_air_date"], out["_espn_replay"]["id"]
    assert aired("Boston Red Sox at New York Yankees, Game 1") == ("2026-08-29", "71")
    assert aired("Boston Red Sox at New York Yankees, Game 2") == ("2026-08-29", "72")
    assert aired("Boston Red Sox at New York Yankees") == ("2026-08-29", "72")  # the latest


def test_postseason_game_number(espn_data):
    out, _ = check("MLB Baseball", "2004 ALCS, Game 7: Boston Red Sox at New York Yankees", "2026-12-06T17:00",
                   minutes=240)
    assert out["original_air_date"] == "2004-10-20"  # 00:00Z on the 21st is the evening of the 20th
    out, _ = check("MLB Baseball", "2004 ALCS, Game 4: New York Yankees at Boston Red Sox", "2026-12-06T17:00",
                   minutes=240)
    assert out["original_air_date"] == "2004-10-17"
    assert ("schedule", "baseball/mlb", "10", 2004, "post") in espn_data


def test_first_leg_shown_before_the_second_is_still_a_replay(espn_data):
    out, _ = check("UCL: Liverpool v Porto", None, "2026-12-12T10:00")
    assert out["original_air_date"] == "2026-12-09"
    # Named the other way round, it's about the second leg at Porto.
    assert check("UCL: Porto v Liverpool", None, "2026-12-12T10:00") is None


def test_game_at_a_placeholder_time_is_not_a_replay(espn_data):
    # ESPN has Toronto at Boston on Dec 11 with no time set; the listing has the real time.
    assert check("NHL Hockey", "Toronto Maple Leafs at Boston Bruins", "2026-12-12T00:00") is None


def test_older_game_from_the_team_schedule(espn_data):
    out, _ = check("EFL Cup Hlts: Fleetwood v Arsenal", None, "2026-12-09T10:00", minutes=30)
    assert out["original_air_date"] == "2026-10-27"


def test_last_season_when_this_season_has_no_meeting_yet(espn_data):
    # Army-Navy 2026 is on Dec 12; CBSSN's "Navy vs. Army" two days before is last year's game.
    out, _ = check("College Football", "Navy vs. Army", "2026-12-10T02:00", minutes=180, previously_shown=True)
    assert out["original_air_date"] == "2025-12-13"


def test_season_in_the_title_picks_the_home_meeting(espn_data):
    out, _ = check("SPFL 24/25: Rangers v Celtic", None, "2026-12-09T09:00")
    assert out["previously_shown"] and out["original_air_date"] == "2025-01-02"
    assert ("schedule", "soccer/sco.1", "257", 2024) in espn_data


def test_description_picks_the_meeting(espn_data):
    def aired(desc):
        out, _ = check("SPFL 24/25: Celtic v Rangers", None, "2026-12-09T09:00", desc=desc)
        return out.get("original_air_date")
    assert aired("The first Old Firm derby of the Scottish Premiership season comes from Celtic Park. (01.09)") == "2024-09-01"
    assert aired("Celtic host Rangers at Celtic Park. (16.03)") == "2025-03-16"
    assert aired("The first Old Firm derby of the season comes from Celtic Park.") == "2024-09-01"
    assert aired("Rangers visit Parkhead for the final Old Firm derby meeting of the 2024-25 season.") == "2025-03-16"
    assert aired("Celtic meet Rangers in the last Old Firm derby of 2025.") == "2025-03-16"
    assert aired("Celtic host Rangers at Celtic Park in a tense encounter.") is None  # nothing to go on


def test_final_is_the_last_meeting_of_the_season(espn_data):
    out, _ = check("EFL League 1 Play-Off Final: 15/16", "League One: Play-Off Final: Barnsley v Millwall",
                   "2026-12-08T06:00", desc="Barnsley meet Millwall at Wembley Stadium in the play-off final.")
    assert out["original_air_date"] == "2016-05-29"


def test_ohio_st_is_ohio_state(espn_data):
    out, _ = check("Greatest Games: College Football", "2025: Big Ten Championship: Indiana vs Ohio St.",
                   "2026-12-09T17:00", minutes=210)
    assert out["original_air_date"] == "2025-12-06"  # Saturday evening Eastern


def test_teams_found_in_other_leagues(espn_data):
    out, _ = check("FA Cup Classics - 2007/2008: Manchester United vs. Portsmouth", None, "2026-12-06T17:00",
                   desc="Another vintage batch of footage from the FA Cup.")
    assert out["original_air_date"] == "2008-03-08"


def test_season_with_several_meetings_gives_the_year(espn_data):
    out, fields = check("SPFL 24/25: Celtic v Rangers", None, "2026-12-09T09:00")
    # Celtic hosted Rangers twice that season, in 2024 and 2025: no single date or year to give.
    assert out["previously_shown"] and not out.get("original_air_date") and not out.get("year")
    assert fields == ["previously_shown"]


def test_date_from_the_description_when_espn_has_none(espn_data):
    out, _ = check("FA Cup Classics - 2007: Chelsea vs. Blackburn Rovers", None, "2026-12-06T17:00",
                   desc="From April 15, 2007.")
    assert out["original_air_date"] == "2007-04-15" and not out.get("year")
    out, _ = check("FA Cup Classics - 2007: Chelsea vs. Blackburn Rovers", None, "2026-12-06T17:00", desc="Classic.")
    assert out["year"] == "2007" and not out.get("original_air_date")
    assert replays.desc_date("From Feb. 16, 2008. (Soccer) - 2020-07-29", "2026-12-06") == "2008-02-16"
    assert replays.desc_date("Played Sept 3, 2025 and May 1, 2026", "2026-12-06") is None  # two dates: unsure


def test_unknown_teams_and_espn_down(espn_data, monkeypatch):
    assert check("UCL: Man United v RB Leipzig", None, "2026-12-09T08:00") is None
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, day: None)
    assert check("UCL: Liverpool v Porto", None, "2026-12-10T01:00") is None


def test_season_hints():
    assert replays.season_hint("SPFL 24/25: Rangers v Celtic", 2026) == ([2024], None)
    assert replays.season_hint("SPFL 2018/19: Hearts v Celtic", 2026) == ([2018], None)
    assert replays.season_hint("EFL Cup 07/08: Chelsea v Spurs", 2026) == ([2007], None)
    assert replays.season_hint("SPFL 26/27: Hibernian v Rangers", 2026) is None  # this season
    assert replays.season_hint("2026 FIFA U-17 World Cup", 2026) is None
    assert replays.season_hint("2016 ACC Championship", 2026) == ([2015, 2016], 2016)
    assert replays.season_hint("Score 12/14", 2026) is None
    # Two four-digit years are a season too, not the year 2013 (that was the 2012/13 final).
    assert replays.season_hint("FA Cup Classics - 2013/2014: Manchester City vs. Wigan", 2026) == ([2013], None)
    assert replays._espn_seasons("basketball/mens-college-basketball", [2024], None) == [2025]
    assert replays._espn_seasons("football/college-football", [2015, 2016], 2016) == [2016]


def test_description_clues():
    assert replays.short_date("Rangers face Celtic at Ibrox. (02.01)", ([2024], None)) == "2025-01-02"
    assert replays.short_date("(01.09)", ([2024], None)) == "2024-09-01"
    assert replays.short_date("No date here (2-1 win).", ([2024], None)) is None
    assert replays.order_word("This is new Rangers boss Steven Gerrard's first Old Firm derby.") == "first"
    assert replays.order_word("Hearts host Celtic at Tynecastle Park in an early-season encounter.") == "first"
    assert replays.order_word("Rangers host rivals Celtic at Ibrox in the final Old Firm derby meeting of the "
                              "2018-19 season. Rangers won 1-0 the last time the sides met on this ground.") == "last"
    assert replays.order_word("with the final place in next season's League One on the line") is None
    assert replays.order_word("Rangers won 1-0 the last time the sides met on this ground.") is None
    teams = ("Celtic", "Rangers")
    assert replays.venue_named("Barnsley meet Millwall at Wembley Stadium", "Wembley Stadium", ("Barnsley", "Millwall"))
    assert replays.venue_named("Newport County and Tranmere face off at Wembley", "Wembley Stadium", ("Newport", "Tranmere"))
    assert replays.venue_named("Celtic host Rangers at Celtic Park", "Celtic Park", teams)
    assert not replays.venue_named("Celtic travel to face Rangers at Ibrox", "Celtic Park", teams)  # just the team


def test_team_names():
    aggies = espn.Team("Texas A&M Aggies", "Texas A&M", "Texas A&M", "Aggies", "TA&M")
    longhorns = espn.Team("Texas Longhorns", "Texas", "Texas", "Longhorns", "TEX")
    assert aggies.is_named("Texas A&M") and not longhorns.is_named("Texas A&M") and not aggies.is_named("Texas")
    assert espn.Team("Manchester United", "Manchester United", "Man Utd").is_named("Man United")
    assert espn.Team("Bodø/Glimt", "Bodø/Glimt").is_named("Bodo/Glimt")
    assert espn.Team("Iowa State Cyclones", "Iowa State").is_named("Iowa State")
    assert espn.Team("RC Lens", "Lens").is_named("Lens")
    assert espn.Team("Arkansas-Pine Bluff Golden Lions", "Arkansas-Pine Bluff").is_named("Arkansas-Pine Bluff")
    assert espn.Team("Ohio State Buckeyes", "Ohio State").is_named("Ohio St.")
    assert espn.Team("Michigan State Spartans", "Michigan State").is_named("Michigan St")
    assert espn.Team("St. John's Red Storm", "St. John's").is_named("St. John's")


def test_archive_shows_without_a_season_are_only_marked_repeats(espn_data):
    out, fields = check("PL Retro: Chelsea v Man United", None, "2026-12-04T15:00")
    assert out["previously_shown"] and "original_air_date" not in fields  # not their latest meeting


def test_short_year_is_a_season_clue():
    assert replays.season_hint("PL Greatest: Man City v QPR '12", 2026) == ([2011, 2012], 2012)
    assert replays.season_hint("Retro C'Ship 98: Charlton v S'land", 2026) is None  # a bare "98" proves nothing
    assert replays.season_hint("Barcelona v Real Madrid 2001/02", 2026) == ([2001], None)


def test_duplicate_espn_entries_dont_shift_game_numbers(espn_data):
    from app.sportsdata import teamindex

    teamindex.set_index({"mlb": [["New York Yankees", "Yankees"], ["Arizona Diamondbacks", "Diamondbacks"]]})
    try:
        out, _ = check("All-Time Games", "2001 World Series, Game 7: New York Yankees at Arizona Diamondbacks",
                       "2026-12-06T17:00", cats=("Baseball",), previously_shown=True)
    finally:
        teamindex.set_index({})
    assert out["original_air_date"] == "2001-11-04"


def test_off_season_looks_at_the_season_just_played(espn_data):
    out, _ = check("MLB Baseball", "Seattle Mariners at Los Angeles Angels", "2026-12-06T17:00", previously_shown=True)
    assert out["original_air_date"] == "2026-09-13"  # 02:00Z on the 14th is the evening of the 13th, not 2025
    # An archive show naming this year: one of this year's meetings, not necessarily the last.
    out, fields = check("MLB Games of the Year", "2026: Seattle Mariners at Los Angeles Angels", "2026-12-06T17:00",
                        previously_shown=True)
    assert out["year"] == "2026" and not out.get("original_air_date")


def test_ambiguous_date_in_the_description_read_by_the_seasons_meetings(espn_data):
    def aired(desc):
        out, _ = check("MLB Games of the Year", "2026: Seattle Mariners at Los Angeles Angels", "2026-12-09T17:00",
                       previously_shown=True, desc=desc)
        return out.get("original_air_date"), out.get("year")
    # 12 September (day first) is a day from their 13 September meeting; 9 December is the showing.
    assert aired("Back and forth game. 12/09/26.") == ("2026-09-13", None)
    assert aired("Walk-off win. 06/19/26.") == ("2026-06-19", None)  # month first
    assert aired("Back and forth game. 12/10/26.") == (None, "2026")  # neither reading is a meeting
    assert replays.slash_dates("12/09/26 and 31/12/1999") == {"2026-12-09", "2026-09-12", "1999-12-31"}
    assert replays.slash_dates("2026/12/09, 1/2") == set()


# ------------------------------------------------------------------ college games without "college"


def college(title, start, minutes=120, cats=()):
    from app.sportsdata.college import CollegeFinder

    d = {"title": title, "categories": list(cats)}
    finder = CollegeFinder()
    return finder.league(d, ts(start), ts(start) + minutes * 60)


def test_college_league_from_espn(espn_data):
    assert college("West Virginia at Pittsburgh", "2026-12-09T23:00") == "ncaam"
    assert college("West Virginia at Pittsburgh", "2026-12-10T15:00") == "ncaam"  # the next day's replay
    assert college("Navy vs. Army", "2026-12-12T20:00") == "ncaaf"
    assert college("Navy vs. Army", "2026-12-12T20:00", cats=("Basketball",)) is None  # the category says which sport
    assert college("Navy at Army", "2026-12-20T20:00", cats=("Series",)) is None  # "Army-Navy Express": no game then
    assert college("Navy at Army", "2026-12-12T20:00", cats=("News",)) is None
    assert college("NBA Basketball: West Virginia at Pittsburgh", "2026-12-09T23:00") is None  # has a league already


def test_college_league_needs_exactly_one(espn_data, monkeypatch):
    both = dict(SCOREBOARD, **{"basketball/womens-college-basketball": SCOREBOARD["basketball/mens-college-basketball"]})
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, day: espn.parse_events(
        {"events": both.get(path, {}).get(day, [])}, path))
    assert college("West Virginia at Pittsburgh", "2026-12-09T23:00") is None


def test_college_league_makes_it_a_game(espn_data):
    from app.formatting.sports import is_game, parse_sports

    info = parse_sports("Drake at Michigan State", None, [], "ncaam")
    assert (info.league, info.league_name, info.away_team, info.home_team) == (
        "ncaam", "NCAA Men's Basketball", "Drake", "Michigan State")
    assert is_game("Drake at Michigan State", None, None, "ncaam") and not is_game("Drake at Michigan State", None, None)


def why(title, sub, start, minutes=120, **flags):
    """The reason the ESPN page shows for a check (or "marked")."""
    finder = replays.ReplayFinder("America/New_York")
    d = {"title": title, "sub_title": sub, "categories": ["Sports"], **flags}
    finder.check(d, ts(start), ts(start) + minutes * 60)
    return finder.last_reason


def test_how_early_a_live_game_may_start(espn_data):
    d = {"title": "College Basketball", "sub_title": "West Virginia vs. Pittsburgh", "categories": ["Sports"]}
    start = ts("2026-12-10T00:30")
    began = next(e.start for day in ("20261209", "20261210") for e in espn.fetch_day("basketball/mens-college-basketball", None, day)
                 if e.has("West Virginia", "Pittsburgh"))
    late = start - began
    assert late > replays.EARLY_START
    for early, reason in ((late, "live"), (late - 60, "in_progress"), (0, "in_progress")):
        finder = replays.ReplayFinder("America/New_York", early)
        assert bool(finder.check(d, start, start + 7200)) == (reason == "live") and finder.last_reason == reason


def test_how_long_a_game_may_still_be_on(espn_data):
    def reason(sub, cats, start, **hours):
        finder = replays.ReplayFinder("America/New_York", **hours)
        finder.check({"title": cats, "sub_title": sub, "categories": ["Sports"]}, ts(start), ts(start) + 3 * 3600)
        return finder.last_reason

    basketball = ("West Virginia vs. Pittsburgh", "College Basketball", "2026-12-10T00:30")  # 90 minutes in
    assert reason(*basketball) == "in_progress" and reason(*basketball, long_game_hours=1) == "in_progress"
    assert reason(*basketball, game_hours=1) == "marked"


def test_why_a_game_was_left_alone(espn_data, monkeypatch):
    assert why("UCL: Liverpool v Porto", None, "2026-12-09T19:45") == "live"
    assert why("UCL: Liverpool v Porto", None, "2026-12-10T01:00") == "marked"
    assert why("UCL: Liverpool v Porto", None, "2026-12-09T09:00") == "no_meeting"
    assert why("College Football", "Navy vs. Army", "2026-12-10T02:00", minutes=30) == "preview"
    assert why("College Basketball", "West Virginia vs. Pittsburgh", "2026-12-10T00:30") == "in_progress"
    assert why("NHL Hockey", "Toronto Maple Leafs at Boston Bruins", "2026-12-12T00:00") == "time_unset"
    assert why("NHL Hockey", "Philadelphia Flyers at Winnipeg Jets", "2026-12-09T17:00",
               original_air_date="2026-12-08") == "source_dated"
    assert why("Cooking Show", None, "2026-12-09T17:00") is None  # not a game: not checked
    monkeypatch.setattr(espn, "fetch_day", lambda path, params, day: None)
    assert why("UCL: Liverpool v Porto", None, "2026-12-10T01:00") == "espn_down"


def test_efl_games_of_no_known_division_are_looked_for_in_every_division():
    paths = [p for p, _ in espn.targets_for("EFL 18/19: Leeds Utd v Derby County", "epl")]
    assert paths == ["soccer/eng.2", "soccer/eng.3", "soccer/eng.4", "soccer/eng.1"]
    assert [p for p, _ in espn.targets_for("EFL Cup: Arsenal v Chelsea", "engleaguecup")] == ["soccer/eng.league_cup"]
    assert [p for p, _ in espn.targets_for("Premier League: Arsenal v Chelsea", "epl")] == ["soccer/eng.1"]
    assert [p for p, _ in espn.targets_for("EFL: Blackburn v Norwich", "championship")] == ["soccer/eng.2"]


def test_college_campus_names():
    utsa = espn.Team("UTSA Roadrunners", location="UTSA", short="UTSA", nickname="Roadrunners", abbreviation="UTSA")
    siue = espn.Team("SIU Edwardsville Cougars", location="SIU Edwardsville", short="SIUE", abbreviation="SIUE")
    auburn = espn.Team("Auburn Tigers", location="Auburn", short="Auburn", abbreviation="AUB")
    assert utsa.is_named("Texas-San Antonio")
    assert siue.is_named("Southern Illinois-Edwardsville")
    assert not auburn.is_named("Alabama-Birmingham")
    assert espn.campus_forms("Texas") == set()


def test_a_team_found_in_another_league_is_the_best_fit(monkeypatch):
    qpr = espn.Team("Queens Park Rangers", short="QPR", abbreviation="QPR", id="334")
    queens_park = espn.Team("Queen's Park", id="9")
    lists = {"soccer/eng.2": [qpr], "soccer/sco.2": [queens_park]}
    monkeypatch.setattr(espn, "teams", lambda path: lists.get(path, []))
    monkeypatch.setattr(espn, "_SOCCER_TEAM_LISTS", ("eng.2", "sco.2"))
    assert espn.find_team_anywhere("soccer/eng.1", "QPR") is qpr


def test_a_listing_naming_this_season_shows_a_game_from_it():
    dec = datetime(2026, 12, 4, tzinfo=timezone.utc)
    assert replays.this_season_named("EFL 26/27: Cardiff City v Lincoln", dec) == datetime(2026, 7, 1, tzinfo=timezone.utc)
    assert replays.this_season_named("EFL 25/26: Cardiff City v Lincoln", dec) is None  # last season: season_hint's
    assert replays.this_season_named("EFL 25/26: A v B", datetime(2026, 3, 1, tzinfo=timezone.utc)) is not None
    assert replays.this_season_named("EFL: A v B", dec) is None


def test_a_soccer_replay_is_of_a_game_at_the_named_home_ground(espn_data):
    out, _ = check("SPFL: Celtic v Rangers", None, "2026-12-10T12:00")
    assert out["original_air_date"] == "2026-09-27"
    out, _ = check("SPFL: Rangers v Celtic", None, "2026-12-10T12:00")
    assert out["original_air_date"] == "2026-01-02"  # last season's, at Ibrox
    # Barnsley have only been to Millwall lately: "Barnsley v Millwall" is an older game.
    assert check("EFL League One: Barnsley v Millwall", None, "2026-12-10T12:00") is None
    assert why("EFL League One: Barnsley v Millwall", None, "2026-12-10T12:00") == "other_ground"


def test_a_season_with_a_hyphen():
    assert replays.season_hint("EFL P/O 22-23: Sheff Weds v P'boro", 2026) == ([2022], None)
    assert replays.season_hint("Highlights 12-09-26", 2026) is None  # a date, not a season


def test_padded_espn_team_names_are_tidied():
    from app.sportsdata.espn import _team
    t = _team({"team": {"displayName": "New York             Yankees", "location": "New York  ", "name": "Yankees"}})
    assert (t.display, t.location) == ("New York Yankees", "New York")


def test_as_live_for_filled_in_games():
    # A "Teams TBA" game ESPN filled in is marked live by the build with the same helper.
    out, fields = replays.as_live({"title": "NFL Football", "sub_title": "Bills at Patriots",
                                   "previously_shown": True, "previously_shown_date": "2026-12-01"})
    assert out["is_live"] and out["is_new"] and "previously_shown_date" not in out
    assert fields == ["is_live", "is_new", "previously_shown"]
    assert replays.dated_before({"original_air_date": "2026-12-01"}, "2026-12-09")
    assert not replays.dated_before({"original_air_date": "2026-12-09"}, "2026-12-09")
    assert not replays.dated_before({}, "2026-12-09")


def test_the_regular_season_is_asked_for_by_its_number(monkeypatch):
    """During the bowls, ESPN's own choice is only the bowls: Georgia's December SEC Championship against
    Texas was missing, and its replay got the date and ranks of the year before's meeting."""
    asked = []
    monkeypatch.setattr(espn, "get_json", lambda url, params=None: asked.append(params or {}) or {"events": []})
    monkeypatch.setattr(espn, "_cached", lambda key, keep, load: load())
    espn.schedule("football/college-football", "61")
    espn.schedule("football/college-football", "61", 2025, True)
    espn.schedule("soccer/eng.1", "359")
    espn.schedule("soccer/eng.1", "359", 2025)
    assert asked == [{"seasontype": 2}, {"season": 2025, "seasontype": 3}, {}, {"season": 2025}]
