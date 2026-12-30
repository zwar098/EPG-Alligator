"""Sorting sports listings into Games, Events, Game Replays, Event Replays, Classics and Sports Shows."""

from datetime import date, datetime, timezone

import pytest

from app.formatting import sports
from app.formatting.formats import Formatter, normalize_formats
from app.formatting.sportsort import (
    CLASSICS, EVENT_REPLAYS, EVENTS, GAME_REPLAYS, GAMES, SHOWS, SPORTS_TYPES, is_old, played_on, played_text, season_label, season_of,
    words_pattern,
)

DEC = int(datetime(2026, 12, 3, 20, tzinfo=timezone.utc).timestamp())  # a December evening in 2026
MAR = int(datetime(2026, 3, 1, 20, tzinfo=timezone.utc).timestamp())


@pytest.fixture(autouse=True)
def no_show_hints():
    sports.set_show_leagues({})
    yield
    sports.set_show_leagues({})


@pytest.fixture
def fm():
    return Formatter(normalize_formats(None), "America/New_York")


def kind(fm, title, sub=None, cats=("Sports",), start=DEC, **extra):
    d = {"title": title, "sub_title": sub, "categories": list(cats), **extra}
    return fm.classify(d, start)["id"]


@pytest.mark.parametrize("title,sub,cats,expected", [
    ("NFL Football", "Bills at Chiefs", ["Sports"], GAMES),
    ("Bills at Chiefs Postgame", None, ["Sports"], SHOWS),
    ("SportsCenter", None, ["Sports talk"], SHOWS),
    ("NFL Live", None, ["Sports"], SHOWS),  # sport, but no game or event named
    ("Premier League Review", None, ["Sports"], SHOWS),
    ("UFC Fight Night", None, ["Sports"], EVENTS),  # a card is many fights
    ("PGA Tour Golf", "Hero World Challenge, Final Round", ["Golf"], EVENTS),
    # A race the source files as a non-event: the event word wins over the show category.
    ("Alpine Skiing World Cup", "Beaver Creek: Men's Downhill", ["Sports non-event"], EVENTS),
    ("College Football", "Teams TBA", ["Sports"], GAMES),
    ("NBA Basketball", None, ["Sports"], GAMES),  # a game broadcast, teams not listed yet
    ("PL Retro", "Arsenal v Spurs", ["Sports"], CLASSICS),  # no date: the Classics word decides
    ("Poker Night in America", None, ["Classic sport event"], EVENT_REPLAYS),  # some give it to any replay
])
def test_sorting(fm, title, sub, cats, expected):
    assert kind(fm, title, sub, cats) == expected


def test_just_the_leagues_name_is_a_game_broadcast(fm):
    assert kind(fm, "Premier League", cats=["Sports event"]) == GAMES
    assert kind(fm, "EFL Championship") == GAMES  # "Championship" is an Events word, but it's the league
    assert kind(fm, "Live: EFL Championship") == GAMES
    assert kind(fm, "Premier League Review") == SHOWS


def test_a_whole_match_with_a_show_category(fm):
    d = {"title": "Int Rugby U: AUS v NZ 2nd Test", "categories": ["Sports non-event"]}
    assert fm.classify(d, DEC, DEC + 130 * 60)["id"] == GAMES
    assert fm.classify(d, DEC, DEC + 60 * 60)["id"] == SHOWS  # highlights length: the category stands
    assert fm.classify({"title": "Xtra Time", "sub_title": "Chelsea v Liverpool", "categories": ["Sports non-event"],
                        "is_live": True}, DEC, DEC + 30 * 60)["id"] == SHOWS


@pytest.mark.parametrize("title", ["Live Grand Prix Sunday: Abu Dhabi", "F1 Chequered Flag - Abu Dhabi Grand Prix",
                                   "Formula 1 Pre Qualifying - Abu Dhabi Grand Prix", "UEFA Euro 2028 Qualifying Draw",
                                   "SpeedFreaks", "All Access the ACC Life"])
def test_shows_with_event_words(fm, title):
    assert kind(fm, title, cats=["Sports event"], original_air_date="2020-03-16") == SHOWS


def test_team_names_dont_count_as_words(fm):
    # "Central" is a Sports Shows word, but here it's part of a team's name.
    assert kind(fm, "College Basketball: North Carolina Central at Duke") == GAMES


def test_an_alternate_broadcasts_name_doesnt_count_as_words(fm):
    # "Center" and "Film Room" are Sports Shows words, but here they name a broadcast of the game.
    assert kind(fm, "College Football", "Command Center: Indiana at BYU") == GAMES
    assert kind(fm, "College Football", "Film Room: Indiana at BYU") == GAMES
    assert kind(fm, "College Football", "Command Center") != GAMES  # no game: a show
    assert kind(fm, "College Football", "Postgame Watch Party: Indiana at BYU") != GAMES


def test_recent_replays_are_games_older_are_classics(fm):
    # In December 2026 the NFL season is 2026; last season (2025) still counts as Games.
    assert kind(fm, "NFL Football", "Bills at Chiefs", original_air_date="2025-10-12") == GAMES
    assert kind(fm, "NFL Football", "Bills at Chiefs", original_air_date="2024-10-12") == CLASSICS
    t, why = fm.classify_why({"title": "All-Time Games", "categories": ["Sports"], "original_air_date": "2001-11-04",
                              "sub_title": "2001 World Series, Game 7: New York Yankees at Arizona Diamondbacks"}, DEC)
    assert t["id"] == CLASSICS and "2001-11-04" in why


def classics(on=True, seasons=2):
    fmts = normalize_formats(None)
    rules = next(t for t in fmts["types"] if t["id"] == CLASSICS)["rules"]
    rules.update({"enabled": on, "seasons": seasons})
    return Formatter(normalize_formats(fmts), "America/New_York")


def test_replays(fm):
    assert kind(fm, "NFL Football", "Bills at Chiefs", previously_shown=True) == GAME_REPLAYS
    assert kind(fm, "NFL Football", "Bills at Chiefs", previously_shown=True, original_air_date="2026-11-30") == GAME_REPLAYS
    assert kind(fm, "PGA Tour Golf", "Hero World Challenge, Final Round", ["Golf"], previously_shown=True) == EVENT_REPLAYS
    assert kind(fm, "UFC Fight Night", "Bisping v Henderson", previously_shown=True) == EVENT_REPLAYS  # a card, not a game
    # Live or New isn't a replay, and no flag isn't either.
    assert kind(fm, "NFL Football", "Bills at Chiefs", previously_shown=True, is_live=True) == GAMES
    assert kind(fm, "NFL Football", "Bills at Chiefs", previously_shown=True, is_new=True) == GAMES
    assert kind(fm, "NFL Football", "Bills at Chiefs") == GAMES
    # A short replay is still highlights, and a show marked Repeat is still a show.
    d = {"title": "NFL Football", "sub_title": "Bills at Chiefs", "categories": ["Sports"], "previously_shown": True}
    assert fm.classify(d, DEC, DEC + 3600)["id"] == SHOWS
    assert kind(fm, "SportsCenter", previously_shown=True) == SHOWS
    # A classic stays a classic, flagged or not.
    assert kind(fm, "NFL Football", "Bills at Chiefs", previously_shown=True, original_air_date="2001-10-12") == CLASSICS
    t, why = fm.classify_why({**d, "previously_shown": True}, DEC)
    assert t["id"] == GAME_REPLAYS and "Repeat" in why


CLASSIC_EVENT = ["Sports", "Sports event", "Classic Sport Event"]


@pytest.mark.parametrize("sub, desc, expected", [
    ("3rd Test, Day 3: Australia v New Zealand", "Test match cricket action from Australia.", GAME_REPLAYS),
    ("Final: Aston Villa v Derby County", "A chance to relive a classic match from years gone by.", CLASSICS),
    ("Final: Aston Villa v Derby County", "Here, the 2019 play-off final between the two.", CLASSICS),
    ("Man City v Tottenham", "It was a classic at the Etihad with seven goals.", CLASSICS),
    ("Man City v Tottenham", "Relive the 2026 final.", GAME_REPLAYS),  # a recent year
    ("Charlton v Sunderland", "The sides met in the play-off final back in 1998.", GAME_REPLAYS),  # another game's year
    ("Mexico City Grand Prix", "It's lights out in Mexico City.", EVENT_REPLAYS),
])
def test_classic_sport_event_alone_isnt_a_classic(fm, sub, desc, expected):
    assert kind(fm, "Sport", sub, CLASSIC_EVENT, desc=desc) == expected
    assert kind(fm, "Sport", sub, CLASSIC_EVENT, desc=desc, previously_shown=True) == expected


def test_classic_sport_event_with_a_date_or_live(fm):
    assert kind(fm, "NFL Football", "Bills at Chiefs", CLASSIC_EVENT, original_air_date="2001-10-12") == CLASSICS
    assert kind(fm, "NFL Football", "Bills at Chiefs", CLASSIC_EVENT, is_live=True) == GAMES


def test_your_own_classics_category_is_enough():
    fmts = normalize_formats(None)
    next(t for t in fmts["types"] if t["id"] == CLASSICS)["rules"]["categories"] = ["Old games"]
    assert kind(Formatter(normalize_formats(fmts), "America/New_York"), "NFL Football", "Bills at Chiefs", ["Old games"]) == CLASSICS


def test_classics_switched_off():
    fm = classics(on=False)
    assert kind(fm, "NFL Football", "Bills at Chiefs", original_air_date="2001-10-12") == GAME_REPLAYS  # no flag needed
    assert kind(fm, "PL Retro", "Arsenal v Spurs") == GAME_REPLAYS  # the Classics word, a game
    assert kind(fm, "Poker Night in America", None, ["Classic sport event"]) == EVENT_REPLAYS
    t, why = fm.classify_why({"title": "PL Retro", "sub_title": "Arsenal v Spurs", "categories": ["Sports"]}, DEC)
    assert "Classics is off" in why


def test_classic_age_in_seasons():
    # December 2026: NFL season 2026. Two seasons ago (2024) is a classic by default; with 3, not yet.
    two_ago = {"original_air_date": "2024-10-12"}
    assert kind(classics(seasons=2), "NFL Football", "Bills at Chiefs", **two_ago) == CLASSICS
    assert kind(classics(seasons=3), "NFL Football", "Bills at Chiefs", **two_ago) == GAMES
    assert kind(classics(seasons=3), "NFL Football", "Bills at Chiefs", previously_shown=True, **two_ago) == GAME_REPLAYS
    assert kind(classics(seasons=1), "NFL Football", "Bills at Chiefs", original_air_date="2025-10-12") == CLASSICS
    t, why = classics(seasons=3).classify_why({"title": "NFL Football", "sub_title": "Bills at Chiefs",
                                               "categories": ["Sports"], "original_air_date": "2020-10-12"}, DEC)
    assert t["id"] == CLASSICS and "3 or more seasons ago" in why
    assert is_old({"original_air_date": "2024-10-12"}, DEC, "nfl", seasons=3) is False


def test_classics_rules_are_cleaned():
    fmts = normalize_formats(None)
    rules = next(t for t in fmts["types"] if t["id"] == CLASSICS)["rules"]
    rules.update({"enabled": "yes", "seasons": "0"})
    cleaned = next(t for t in normalize_formats(fmts)["types"] if t["id"] == CLASSICS)["rules"]
    assert cleaned["enabled"] is True and cleaned["seasons"] == 1


def test_replays_start_as_copies_of_games_and_events():
    stored = normalize_formats(None)
    stored["types"] = [t for t in stored["types"] if t["id"] not in (GAME_REPLAYS, EVENT_REPLAYS)]
    games = next(t for t in stored["types"] if t["id"] == GAMES)
    games["templates"]["sub_title"] = "{matchup|fullteams}"
    games["options"]["include_new"] = False
    events = next(t for t in stored["types"] if t["id"] == EVENTS)
    events["templates"]["title"] = "{event_note}"
    types = {t["id"]: t for t in normalize_formats(stored)["types"]}
    gr, er = types[GAME_REPLAYS], types[EVENT_REPLAYS]
    assert gr["name"] == "Game Replays" and gr["rules"] == {}
    assert gr["templates"]["sub_title"] == "{matchup|fullteams}" and gr["options"]["include_new"] is False
    assert gr["art"] == types[GAMES]["art"]
    assert er["name"] == "Event Replays" and er["templates"]["title"] == "{event_note}"
    # Once saved, they're their own: Games changing later doesn't change them.
    saved = normalize_formats(stored)
    next(t for t in saved["types"] if t["id"] == GAMES)["templates"]["sub_title"] = "{title}"
    again = {t["id"]: t for t in normalize_formats(saved)["types"]}
    assert again[GAME_REPLAYS]["templates"]["sub_title"] == "{matchup|fullteams}"


def test_a_shows_first_air_date_doesnt_make_it_a_classic(fm):
    assert kind(fm, "SportsCenter", original_air_date="1979-09-07") == SHOWS
    assert kind(fm, "The Greatest Show", None, original_air_date="1999-01-01") == SHOWS


def test_seasons_follow_the_league():
    assert season_of(date(2026, 12, 3), "nfl") == 2026
    assert season_of(date(2026, 3, 1), "nfl") == 2025  # the 2025 season's playoffs
    assert season_of(date(2026, 3, 1), "mlb") == 2026  # calendar-year league
    assert season_of(date(2026, 3, 1), None) == 2026
    # March 2026, NFL: current season 2025, last season 2024.
    assert is_old({"original_air_date": "2024-09-10"}, MAR, "nfl") is False
    assert is_old({"original_air_date": "2024-03-01"}, MAR, "nfl") is True  # the 2023 season
    # December 2026, MLB: current 2026, last 2025.
    assert is_old({"original_air_date": "2025-08-01"}, DEC, "mlb") is False
    assert is_old({"original_air_date": "2024-08-01"}, DEC, "mlb") is True
    assert is_old({}, DEC, "mlb") is None


def test_the_airing_day_as_air_date_is_ignored():
    today = date(2026, 12, 3)
    # US sources give the showing's own day (and year): no help, so the title's year decides.
    d = {"title": "MotoGP Rewind: Valencia 2023", "original_air_date": "2026-12-03", "year": 2026}
    assert played_on(d, today) == (None, 2023)
    # `today` is the showing's local day, so the day before is the game's (last night's game).
    assert played_on({"original_air_date": "2026-12-02", "year": 2026}, today) == (date(2026, 12, 2), None)
    # ESPN found the game that same day: a replay that evening.
    assert played_on({"original_air_date": "2026-12-03", "_espn_dated": True}, today) == (date(2026, 12, 3), None)
    assert played_on({"original_air_date": "2016-10-08"}, today) == (date(2016, 10, 8), None)
    # "A look back at UFC 204 from 2016"
    assert played_on({"desc": "A look back at UFC 204 from 2016 in Manchester."}, today) == (None, 2016)
    assert played_on({"desc": "UFC Fight Night in Dublin from October 2015."}, today) == (None, 2015)


def test_ufc_replay_dated_on_its_airing_day_is_a_classic(fm):
    assert kind(fm, "UFC Reloaded", "UFC 270: Ngannou vs. Gane", original_air_date="2026-12-03", year=2026) == CLASSICS


def test_words_are_whole_words():
    rx = words_pattern(["now", "best of"])
    assert rx.search("NHL Now") and rx.search("Best Of BMX")
    assert not rx.search("Snow Report") and not rx.search("nowhere")
    assert words_pattern([]) is None and words_pattern(["", "  "]) is None


def test_shows_get_no_team_variables(fm):
    d = {"title": "Bills at Chiefs Postgame", "categories": ["Sports"]}
    t = fm.classify(d, DEC)
    assert t["id"] == SHOWS
    v = fm.variables(d, t, DEC, DEC + 3 * 3600)
    assert not v.get("home_team") and not v.get("away_team") and not v.get("matchup")
    d = {"title": "NFL Football", "sub_title": "Bills at Chiefs", "categories": ["Sports"]}
    t = fm.classify(d, DEC)
    assert fm.variables(d, t, DEC, DEC + 3 * 3600)["home_team"] == "Chiefs"


def test_word_lists_are_editable():
    formats = normalize_formats(None)
    shows = next(t for t in formats["types"] if t["id"] == SHOWS)
    assert "highlights" in shows["rules"]["words"]
    shows["rules"]["words"] = ["jam session"]
    fm = Formatter(formats, "America/New_York")
    assert kind(fm, "NBA Jam Session") == SHOWS
    assert kind(fm, "NBA Highlights") == SHOWS  # "Highlights" is gone, but no game is named either
    events = next(t for t in formats["types"] if t["id"] == EVENTS)
    events["rules"]["words"] = []
    fm = Formatter(formats, "America/New_York")
    assert kind(fm, "World Darts Championship", cats=["Sports"]) == SHOWS


def test_old_sports_type_upgrades_to_four():
    stored = {"types": [
        {"id": "movies", "name": "Movies"},
        {"id": "sports", "name": "Sports", "rules": {"categories": ["sports", "sports event", "sports talk"]}},
        {"id": "other", "name": "Other"},
    ]}
    types = normalize_formats(stored)["types"]
    ids = [t["id"] for t in types]
    at = ids.index(GAMES)
    n = len(SPORTS_TYPES)
    assert ids[at:at + n] == list(SPORTS_TYPES)
    assert ids[0] == "movies" and ids[-1] == "other"
    assert types[at]["name"] == "Games"
    assert [t["name"] for t in types[at + 1:at + n]] == ["Events", "Game Replays", "Event Replays", "Classics",
                                                        "Sports Shows"]
    assert all(isinstance(t["rules"]["words"], list) for t in types if t["id"] in (EVENTS, CLASSICS, SHOWS))


def test_format_records_type_and_reason(fm):
    out = fm.format({"title": "NFL Football", "sub_title": "Bills at Chiefs", "categories": ["Sports"]},
                    DEC, DEC + 3 * 3600)
    assert out["_type"] == GAMES and "Bills" in out["_why"]


def test_classics_say_when_the_game_was_played(fm):
    d = {"title": "All-Time Games", "categories": ["Sports"], "desc": "Game 7.", "original_air_date": "2001-11-04",
         "sub_title": "2001 World Series, Game 7: New York Yankees at Arizona Diamondbacks"}
    assert fm.format(d, DEC, DEC + 3 * 3600)["desc"] == "Game 7. (Played Nov 4, 2001)"
    # Dated on the day it's shown: the replay's real date isn't known, so nothing is added.
    d = {"title": "UFC Reloaded", "sub_title": "UFC 270: Ngannou vs. Gane", "categories": ["Sports"],
         "desc": "Heavyweights.", "original_air_date": "2026-12-03", "year": 2026}
    assert fm.format(d, DEC, DEC + 3 * 3600)["desc"] == "Heavyweights."
    d = {"title": "PL Greatest: Coventry/Man Utd 1997", "categories": ["Sports"], "desc": "Goals."}
    assert fm.format(d, DEC, DEC + 3 * 3600)["desc"] == "Goals. (Played 1997)"


def sort_len(fm, minutes, title, sub=None, cats=("Sports",), **extra):
    d = {"title": title, "sub_title": sub, "categories": list(cats), **extra}
    return fm.classify_why(d, DEC, DEC + minutes * 60)


def test_short_games_are_highlights_or_condensed_replays(fm):
    t, why = sort_len(fm, 15, "EFL 26/27: Sheff Utd v West Ham")
    assert t["id"] == SHOWS and why.startswith("15 min: highlights")
    assert sort_len(fm, 60, "College Football", "Big Ten Championship: Indiana vs. UCLA")[0]["id"] == SHOWS
    assert sort_len(fm, 61, "College Football", "Big Ten Championship: Indiana vs. UCLA")[0]["id"] == GAMES
    assert sort_len(fm, 180, "NFL Football", "Bills at Chiefs")[0]["id"] == GAMES
    # Marked live or new: coverage joined in progress, not highlights.
    assert sort_len(fm, 30, "NFL Football", "Texans at Steelers", is_new=True)[0]["id"] == GAMES
    assert sort_len(fm, 30, "NFL Football", "Texans at Steelers", is_live=True)[0]["id"] == GAMES
    # No end time (classify without one): no length rule.
    assert fm.classify({"title": "EFL 26/27: Sheff Utd v West Ham", "categories": ["Sports"]}, DEC)["id"] == GAMES


def test_short_events_have_their_own_limit(fm):
    assert sort_len(fm, 15, "MotoGP Rewind: Valencia 2026", "Valencia Grand Prix")[0]["id"] == SHOWS
    assert sort_len(fm, 20, "Biathlon World Cup", "Hochfilzen: Men's Sprint")[0]["id"] == SHOWS
    # 30 minutes is short for a game, not for an event.
    assert sort_len(fm, 30, "Biathlon World Cup", "Hochfilzen: Men's Sprint")[0]["id"] == EVENTS
    assert sort_len(fm, 15, "UFC Fight Night")[0]["id"] == SHOWS


def test_short_classics_stay_classics(fm):
    assert sort_len(fm, 15, "PL Greatest: Coventry/Man Utd 1997")[0]["id"] == CLASSICS


def test_short_limits_are_settings():
    formats = normalize_formats(None)
    by_id = {t["id"]: t for t in formats["types"]}
    assert by_id[GAMES]["rules"]["short_minutes"] == 60 and by_id[EVENTS]["rules"]["short_minutes"] == 20
    by_id[GAMES]["rules"]["short_minutes"] = 0  # off
    by_id[EVENTS]["rules"]["short_minutes"] = 45
    fm = Formatter(formats, "America/New_York")
    assert sort_len(fm, 15, "EFL 26/27: Sheff Utd v West Ham")[0]["id"] == GAMES
    assert sort_len(fm, 30, "Biathlon World Cup", "Hochfilzen: Men's Sprint")[0]["id"] == SHOWS
    # Saved formats from before the setting get the defaults; nonsense falls back to them.
    stored = {"types": [{"id": GAMES, "name": "Games", "rules": {"categories": ["sports"]}},
                        {"id": EVENTS, "name": "Events", "rules": {"short_minutes": "abc"}}]}
    by_id = {t["id"]: t for t in normalize_formats(stored)["types"]}
    assert by_id[GAMES]["rules"]["short_minutes"] == 60 and by_id[EVENTS]["rules"]["short_minutes"] == 20
    assert "short_minutes" not in by_id["movie" if "movie" in by_id else "other"]["rules"]


def test_season_labels():
    assert season_label("EFL 15/16: Huddersfield v Reading") == (2015, "2015/16")
    assert season_label("SPFL 2017/18: Celtic v Rangers") == (2017, "2017/18")
    assert season_label("EFL P/O 99-00: Barnsley v Ipswich") == (1999, "1999/00")
    assert season_label("Played 12/09/26") is None  # a date, not a season
    assert season_label("Score 3-4") is None
    assert season_label("2015/16 and 2016/17") is None  # two seasons: can't tell


def test_old_season_labels_are_classics(fm):
    t, why = sort_len(fm, 120, "EFL 15/16: Huddersfield v Reading")
    assert t["id"] == CLASSICS and "2015" in why
    assert sort_len(fm, 120, "EFL 25/26: Huddersfield v Reading")[0]["id"] == GAMES  # last season
    assert played_text({"title": "EFL 15/16: Huddersfield v Reading"}, DEC) == "2015/16"


def test_each_type_keeps_only_the_rules_it_uses():
    stored = {"types": [
        {"id": "sports", "name": "Games", "rules": {"categories": ["sports"], "title_pattern": "NFL", "has_episode": True,
                                                     "words": ["x"], "short_minutes": "45"}},
        {"id": "sports_shows", "name": "Sports Shows", "rules": {"title_pattern": "zzz", "has_episode": True}},
        {"id": "movies", "name": "Movies", "rules": {"categories": ["movie"], "words": ["y"]}},
        {"id": "custom-1", "name": "Custom 1", "rules": {"categories": ["cooking"]}},
        {"id": "other", "name": "Other", "rules": {"categories": ["consumer"], "title_pattern": "x", "has_episode": True}},
    ]}
    rules = {t["id"]: t["rules"] for t in normalize_formats(stored)["types"]}
    assert rules[GAMES] == {"categories": ["sports"], "title_pattern": "NFL", "short_minutes": 45}
    assert set(rules[SHOWS]) == {"categories", "words"} and "highlights" in rules[SHOWS]["words"]
    assert set(rules[EVENTS]) == {"categories", "words", "short_minutes"}
    assert set(rules[CLASSICS]) == {"categories", "words", "enabled", "seasons"}
    assert rules["movies"] == {"categories": ["movie"], "title_pattern": "", "has_episode": False}
    assert rules["custom-1"] == {"categories": ["cooking"], "title_pattern": "", "has_episode": False}
    assert rules["other"] == {"categories": ["consumer"]}


def test_sports_types_stay_one_block():
    # Saved with the sports types apart: they come back together where the first one was.
    stored = {"types": [
        {"id": "sports_shows", "name": "Sports Shows"},
        {"id": "movie", "name": "Movies"},
        {"id": "sports", "name": "Games"},
        {"id": "news", "name": "News"},
        {"id": "sports_classics", "name": "Classics"},
        {"id": "sports_events", "name": "Events"},
        {"id": "other", "name": "Other"},
    ]}
    n = len(SPORTS_TYPES)
    ids = [t["id"] for t in normalize_formats(stored)["types"]]
    assert ids[:n] == list(SPORTS_TYPES)
    assert ids[n:n + 2] == ["movie", "news"] and ids[-1] == "other"
    stored["types"].insert(0, stored["types"].pop(1))  # Movies first
    ids = [t["id"] for t in normalize_formats(stored)["types"]]
    assert ids[0] == "movie" and ids[1:n + 1] == list(SPORTS_TYPES)


@pytest.mark.parametrize("title,expected", [
    ("College Football", True), ("NBA Basketball", True), ("Live: FA Cup Football", True),
    ("2026 Men's College Basketball", True), ("Premier League Soccer", True),
    ("Always College Football", False), ("Inside College Football", False),  # a show named for the sport
])
def test_league_game_broadcasts(title, expected):
    from app.formatting.sportsort import is_broadcast
    assert is_broadcast(title) is expected


def test_a_new_show_named_for_a_sport_is_no_game(fm):
    # New, so the 60-minute rule doesn't apply: only the title could make it a game.
    assert kind(fm, "Always College Football", cats=["Series"], is_new=True) == SHOWS


def test_pickleball_and_fishing_are_sport(fm):
    assert kind(fm, "Pickleball - APP Atlantic Cup", cats=["Pickleball"]) == EVENTS
    assert kind(fm, "Major League Fishing - 2026 Redcrest Special", cats=["Fishing"]) == SHOWS
    assert fm.classify({"title": "Daily Burn 365", "categories": ["Exercise"]})["id"] == "series"


def test_played_is_measured_from_the_local_day():
    from zoneinfo import ZoneInfo

    ny = ZoneInfo("America/New_York")
    # 4 AM in New York on Dec 6 (09:00 UTC): last night's game, dated Dec 5.
    early = int(datetime(2026, 12, 6, 9, tzinfo=timezone.utc).timestamp())
    assert played_text({"original_air_date": "2026-12-05"}, early, ny) == "Dec 5, 2026"
    # 9 PM in New York on Dec 5 (Dec 6 in UTC): Dec 5 is the showing's own day there, so it says nothing.
    evening = int(datetime(2026, 12, 6, 2, tzinfo=timezone.utc).timestamp())
    assert played_text({"original_air_date": "2026-12-05"}, evening, ny) is None
    assert played_text({"original_air_date": "2026-12-05", "_espn_dated": True}, evening, ny) == "Dec 5, 2026"


def test_this_year_counts_when_the_title_says_it():
    assert played_text({"title": "Games of the Year", "sub_title": "2026: Chicago Cubs at Chicago White Sox"}, DEC) == "2026"
    assert played_text({"title": "NFL Football", "sub_title": "Bills at Jets", "year": 2026}, DEC) is None
    assert played_text({"title": "NFL Football", "sub_title": "Bills at Jets", "year": 2019}, DEC) == "2019"


def test_a_previous_showings_date_is_set_aside():
    # The build sets _played: another showing's date, or "" for none.
    d = {"original_air_date": "2026-12-07"}
    assert played_text({**d, "_played": "2026-04-04"}, DEC + 5 * 86400) == "Apr 4, 2026"
    assert played_text({**d, "_played": ""}, DEC + 5 * 86400) is None


def test_sports_names_are_fixed():
    """A sports type renamed before names were fixed, or in an old backup, gets its own name back."""
    from app.formatting.sportsort import SPORTS_TYPES

    stored = normalize_formats(None)
    for t in stored["types"]:
        t["name"] = f"My {t['name']}"
    names = {t["id"]: t["name"] for t in normalize_formats(stored)["types"]}
    want = {t["id"]: t["name"] for t in normalize_formats(None)["types"]}
    assert {i: names[i] for i in SPORTS_TYPES} == {i: want[i] for i in SPORTS_TYPES}
    assert names["movie"] == "My Movies"  # the others can be renamed


def test_the_rules_page_tells_the_order():
    from app import rulebook

    def steps(formats=None):
        return rulebook.explain({"formats": formats})["sorted"]["steps"]
    assert len(steps()) == 8 and "2 or more seasons ago" in steps()[1] and "off" not in steps()[1]
    f = normalize_formats(None)
    next(t for t in f["types"] if t["id"] == CLASSICS)["rules"].update(enabled=False, seasons=1)
    assert "last season or earlier" in steps(f)[1] and "Classics is off" in steps(f)[1]


@pytest.mark.parametrize("title, sub, aired, desc, expected", [
    # The episode's date gives way to the season or year the title gives...
    ("MotoGP Classics", "1994: British GP", "2013-08-27", None, "1994"),
    ("Prem Classics", "2007/08: Fulham v Manchester United", "2020-05-03", "Rewind to 2007.", "2007/08"),
    # ...or the date or year the description does.
    ("All-Time Games", "1996: Los Angeles Dodgers at Colorado Rockies", "2020-06-08", "A no-hitter. From Sept. 17, 1996.", "Sep 17, 1996"),
    ("All-Time Games", "1990: Oakland Athletics at Toronto Blue Jays", None, "From June 29, 1990.", "Jun 29, 1990"),
    ("FA Cup Classics", "QPR vs Arsenal", "2020-05-15", "2001 FA Cup.", "2001"),
    # An old-games show that gives neither: no date.
    ("FA Cup Classics", "Manchester United vs. West Ham United", "2001-05-08", "Fourth round.", None),
    ("Poker Masters", "Event #8 $15K NL Hold'em Final Table", "1969-12-31", None, None),
    # Dates that can be the game's stay.
    ("MotoGP Rewind", "Thai Grand Prix", "2026-03-03", None, "Mar 3, 2026"),
    ("EFL Cup Retro", "2010: Aston Villa v Manchester United", "2010-02-28", None, "Feb 28, 2010"),
    ("Prem Classics", "2013/14: Liverpool v Chelsea", "2014-04-27", None, "Apr 27, 2014"),
    ("NFL Football", "2007 Super Bowl: Giants vs. Patriots", "2008-02-03", None, "Feb 3, 2008"),
    ("World Cup 2022 Qualifying", "Canada v Panama", "2021-10-13", None, "Oct 13, 2021"),
    ("NFL Football", "Bills at Jets", "2019-12-29", None, "Dec 29, 2019"),
])
def test_an_archive_shows_date_isnt_the_games(title, sub, aired, desc, expected):
    d = {"title": title, "sub_title": sub, "original_air_date": aired, "year": aired and aired[:4], "desc": desc}
    assert played_text(d, DEC) == expected


def test_a_series_start_date_doesnt_make_a_classic(fm):
    old = {"original_air_date": "2002-09-07", "year": "2002"}
    assert kind(fm, "NFL Football", None, ("Series", "Football"), is_new=True, **old) == GAMES
    assert kind(fm, "NFL Football", None, ("Series", "Football"), previously_shown=True, **old) == GAME_REPLAYS
    assert kind(fm, "College Basketball", None, ("Basketball",), is_live=True, original_air_date="2008-10-28") == GAMES
    assert kind(fm, "NFL Football", "Bills at Jets", ("Football",), original_air_date="2002-09-08") == CLASSICS
    assert kind(fm, "NFL Football", "Bills at Jets", ("Football",), is_live=True, original_air_date="2002-09-08") == GAMES


def test_a_leagues_name_and_sport_is_a_game(fm):
    assert kind(fm, "High School Football", "Next All-America Game", ("Sports event",)) == EVENTS
    assert kind(fm, "League One Volleyball", None, ("Volleyball",)) == GAMES
    assert kind(fm, "FIS World Cup Alpine Skiing", None, ("Skiing",)) == EVENTS


def test_a_shows_dates_that_are_mostly_its_episodes():
    from app.formatting.flags import previous_showings

    def on(title, sub, aired):
        return {"title": title, "sub_title": sub, "original_air_date": aired}, DEC, "2026-12-03"
    darts = [on("Darts Gold", f"{y} World Championship: A v B", "2016-12-14") for y in (2007, 2010, 2016)]
    assert previous_showings(darts) == {2: ""}
    assert played_text({**darts[2][0], "_played": "", "year": 2016}, DEC) == "2016"
    # The showing's own day says nothing, so it isn't set aside.
    ufc = [on("UFC Reloaded", s, a) for s, a in (("UFC 1", "2020-01-01"), ("UFC 2", "2020-01-01"), ("UFC 3", "2026-12-03"))]
    assert previous_showings(ufc) == {}
    cups = [on("EFL Cup Retro", f"{y}: A v B", a) for y, a in ((2010, "2010-02-28"), (2011, "2011-02-27"), (2015, "2022-11-22"))]
    assert previous_showings(cups) == {}


@pytest.mark.parametrize("title, sub, cats, league, sport", [
    ("League One Volleyball", None, ["Volleyball"], "League One Volleyball", "Volleyball"),
    ("League One", "Bolton v Reading", ["Soccer"], "EFL League One", "Soccer"),
    ("Women's Big Bash", "Final: Hobart v Perth", ["Cricket"], "Women's Big Bash League", "Cricket"),
    ("Big Bash", "Hobart v Perth", ["Cricket"], "Big Bash League", "Cricket"),
    ("EFL", "The Championship Play-Off Final: Aston Villa v Derby County", ["Soccer"], "EFL Championship", "Soccer"),
    ("CFP Quarterfinal at the Rose Bowl", "Texas vs. Wake Forest", ["Sports"], "NCAA Football", "Football"),
    ("Postseason Replay", "2026 World Series Game 1: Tampa Bay at Milwaukee Brewers", ["Baseball"], "MLB", "Baseball"),
    ("Little League World Series", "Game 1: Texas vs. Hawaii", ["Baseball"], None, "Baseball"),
    ("College World Series", "Texas vs. LSU", ["Baseball"], None, "Baseball"),
])
def test_leagues_that_look_like_others(title, sub, cats, league, sport):
    info = sports.parse_sports(title, sub, cats)
    assert (info.league_name, info.sport) == (league, sport)


@pytest.mark.parametrize("title, sub, cats, name, sport", [
    ("FIS World Cup Alpine Skiing", "Gosau: Women's Giant Slalom", ["Skiing"], "FIS Alpine Ski World Cup", "Skiing"),
    ("FIS World Cup Ski Jumping", "Wisla", ["Skiing"], "FIS Ski Jumping World Cup", "Ski Jumping"),
    ("Live: IBU World Cup Biathlon", "Pokljuka", ["Biathlon"], "IBU Biathlon World Cup", "Biathlon"),
    ("UCI Cyclo-cross World Cup", "Gavere", ["Bicycle racing"], "UCI Cyclo-Cross World Cup", "Cycling"),
    ("IBSF World Cup", "Cortina", ["Bobsled", "Skeleton"], "IBSF World Cup", "Bobsled"),
    ("FEI World Cup Jumping", "London", ["Horse"], "FEI Jumping World Cup", "Equestrian"),
    ("FIFA World Cup", "Canada v Panama", ["Soccer"], "FIFA World Cup", "Soccer"),
    ("MotoGP", "Thai Grand Prix", ["Motorcycle racing"], None, "Motorcycle Racing"),
    ("2026 Rogue Invitational", "CrossFit Men and Women", ["Series", "Exercise"], None, "CrossFit"),
    ("2026 Rogue Invitational", "STRONGMAN: Viking Press", ["Series", "Exercise"], None, "Strongman"),
    ("Superprestige", "Diegem", ["Bicycle racing"], None, "Cycling"),
    ("Women's Australian Rules", "Final: North Melbourne v Melbourne", ["Australian rules football"], None, "Australian Rules Football"),
])
def test_other_sports_and_their_world_cups(title, sub, cats, name, sport):
    info = sports.parse_sports(title, sub, cats)
    assert (info.league_name, info.sport) == (name, sport)
    assert info.league_title_name() == ("FIFA World Cup" if sport == "Soccer" else None)  # the listing's title says more


def test_last_winters_world_juniors_are_no_classic(fm):
    jan = int(datetime(2027, 1, 3, 20, tzinfo=timezone.utc).timestamp())
    assert kind(fm, "IIHF World Junior Championship", "Canada vs. Sweden", ("Sports", "Hockey"), jan,
                previously_shown=True, original_air_date="2025-12-27") == GAME_REPLAYS


def test_documentaries_and_recaps_are_shows(fm):
    rerun = {"previously_shown": True}
    assert kind(fm, "Keep Calm and Slalom", None, ("Sports", "Skiing", "Documentary"), **rerun) == SHOWS
    assert kind(fm, "30 for 30", "Al Davis vs. The NFL", ("Documentary", "Football"), original_air_date="2021-02-04") == SHOWS
    assert kind(fm, "Lewis Moody v MND", None, ("Special", "Sports"), **rerun) == SHOWS
    assert kind(fm, "Sail Grand Prix: 2026 Wrap-Up & 2027 Lookahead", None, ("Sailing", "Sports")) == SHOWS
    assert kind(fm, "The Greatest Solheim Cup", None, ("Sports", "Golf"), original_air_date="2019-12-25") == SHOWS
    assert kind(fm, "Sail Grand Prix", "Abu Dhabi", ("Sailing", "Sports")) == EVENTS
    assert kind(fm, "2026 Rogue Invitational", None, ("Series", "Exercise")) == EVENTS


def test_new_show_words_reach_a_saved_list():
    from app.formatting.sportsort import NEW_SHOW_WORDS, SHOW_WORDS

    def saved(words):
        stored = normalize_formats(None)
        next(t for t in stored["types"] if t["id"] == SHOWS)["rules"]["words"] = words
        return next(t for t in normalize_formats(stored)["types"] if t["id"] == SHOWS)["rules"]["words"]
    old = [w for w in SHOW_WORDS if w not in NEW_SHOW_WORDS]
    assert saved([*old, "bardown"]) == [*old, "bardown", *NEW_SHOW_WORDS]
    assert saved(old[1:]) == old[1:]  # one was taken out: the list is the user's own
    assert saved([*old, NEW_SHOW_WORDS[0]]) == [*old, NEW_SHOW_WORDS[0]]


@pytest.mark.parametrize("title,sub,extra,expected", [
    ("1990's Classic Matches - 1994 GF West Coast v Geelong", None, {}, CLASSICS),
    ("Test Classic - 2024 NZL v AUS 2nd Test", None, {"year": 2025}, CLASSICS),  # the title's year, not the guide's
    ("Open Mike - Dane Swan", None, {}, SHOWS),
    ("US Open", "Round 1", {}, EVENTS),
    ("LIVE: BBL - Post Game Scorchers v Thunder", None, {"is_live": True}, SHOWS),
    ("LIVE: Test - Pre Game AUS v NZL", None, {"is_live": True}, SHOWS),
    ("LIVE: BBL - Scorchers v Thunder", None, {"is_live": True}, GAMES),
    ("Test Wrap - AUS v NZ Third Test", None, {}, SHOWS),
    ("Live - Women's T20: South Africa vs. India; Adidas Cricket Pre Show", None, {"is_live": True}, SHOWS),
    ("NFL Films Presents", "The Arctic Challenge", {}, SHOWS),
])
def test_shows_and_classics_that_read_like_games(fm, title, sub, extra, expected):
    assert kind(fm, title, sub, ["Sport"], **extra) == expected


def test_anthology_alone_isnt_sport(fm):
    assert kind(fm, "Top of the Pops", "Review of the Year", ["Episode", "Series", "Music", "Anthology"]) == "series"
    assert kind(fm, "Plays of the Month", None, ["Sports", "Anthology"]) == SHOWS
