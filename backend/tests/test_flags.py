from datetime import datetime, timezone

from lxml import etree

from app.formatting import flags
from app.formatting.formats import Formatter, normalize_formats
from app.sources.xmltv_parser import normalize_programme

T0 = int(datetime(2026, 12, 5, 5, 5, tzinfo=timezone.utc).timestamp())


def kimmel(**d):
    return {"title": "Jimmy Kimmel Live!", "categories": ["Talk"], **d}


def test_same_episode_on_another_channel():
    boston = kimmel(sub_title="Jason Bateman; David Sedaris; Maggie Rose", season=25, episode=40,
                    original_air_date="2026-11-23", previously_shown=True)
    tampa = kimmel(season=25, episode=40, desc="Jason Bateman; David Sedaris; Maggie Rose Actor Jason Bateman sits down.")
    out = flags.share_episodes([(boston, T0), (tampa, T0)], [True, True])
    new, changed = out[1]
    assert new["sub_title"] == boston["sub_title"] and new["original_air_date"] == "2026-11-23"
    assert new["previously_shown"] and new["desc"] == "Actor Jason Bateman sits down."
    assert set(changed) == {"sub_title", "original_air_date", "previously_shown", "desc"}
    assert 0 not in out  # Boston has everything already


def test_flags_only_from_the_same_broadcast():
    first = kimmel(season=25, episode=45, is_new=True)
    later = kimmel(season=25, episode=45)
    assert 1 not in flags.share_episodes([(first, T0), (later, T0 + 6 * 3600)], [True, True])  # a later re-air
    new, _ = flags.share_episodes([(first, T0), (later, T0 + 600)], [True, True])[1]
    assert new["is_new"]


def test_sports_and_news_dont_share():
    a = {"title": "NFL Live", "sub_title": "Highlights", "original_air_date": "2026-11-01"}
    b = {"title": "NFL Live", "sub_title": "Highlights"}
    assert flags.share_episodes([(a, T0), (b, T0)], [False, False]) == {}


def test_matched_on_the_gracenote_episode_id():
    a = kimmel(dd_progid="EP00545579.4330", original_air_date="2026-11-23")
    b = kimmel(dd_progid="EP00545579.4330")
    show = kimmel(dd_progid="SH00462474.0000", original_air_date="2026-11-23")
    assert flags.share_episodes([(a, T0), (b, T0)], [True, True])[1][0]["original_air_date"] == "2026-11-23"
    assert flags.episode_keys(show) == []  # a show id, not an episode's


def sportscenter(**d):
    return {"title": "SportsCenter", "season": 2026, "episode": 1205, "is_new": True, **d}


def test_replays_of_a_live_show():
    midnight = sportscenter(is_live=True)
    simulcast = sportscenter()  # the same broadcast on another channel
    overnight = sportscenter()
    other_day = sportscenter(episode=1206)
    listings = [(overnight, T0 + 3600), (midnight, T0), (simulcast, T0 + 600), (other_day, T0 + 3600)]
    out = flags.replays_of_live(listings, [True] * 4)
    assert list(out) == [0]  # before its live airing: no; a simulcast: no; another day's episode: no
    new, fields = out[0]
    assert "is_new" not in new and not new.get("previously_shown") and fields == ["is_new"]
    assert flags.replays_of_live(listings, [False] * 4) == {}  # not a sports show or newscast
    assert flags.replays_of_live([(midnight, T0), (sportscenter(is_live=True), T0 + 7200)], [True, True]) == {}
    # No episode number to go by: left alone.
    bare = [({"title": "SportsCenter", "is_new": True, "is_live": True}, T0), ({"title": "SportsCenter", "is_new": True}, T0 + 3600)]
    assert flags.replays_of_live(bare, [True, True]) == {}


def test_repeat_by_date():
    ep = {"season": 25, "episode": 40}
    out, fields = flags.repeat_by_date(kimmel(original_air_date="2026-11-23", **ep), "2026-12-05")
    assert out["previously_shown"] and fields == ["previously_shown"]
    assert flags.repeat_by_date(kimmel(original_air_date="2026-12-05", **ep), "2026-12-05") is None
    assert flags.repeat_by_date(kimmel(original_air_date="2026-11-23", is_new=True, **ep), "2026-12-05") is None
    assert flags.repeat_by_date(kimmel(original_air_date="2026-11-23", is_live=True, **ep), "2026-12-05") is None
    assert flags.repeat_by_date(kimmel(year=2001, **ep), "2026-12-05") is None  # a year isn't a date
    # Not an episode: EPGenius dates a daily show with when it began.
    assert flags.repeat_by_date({"title": "Sportsnet Central", "original_air_date": "2014-10-08"}, "2026-12-05") is None


def snl(**d):
    return {"title": "Saturday Night Live", "sub_title": "Jennifer Lopez; DaBaby", "season": 2026, "episode": 1219,
            "desc": "From Dec. 7, 2019; host Jennifer Lopez; DaBaby performs.", "original_air_date": "2026-12-19",
            "year": 2026, "is_new": True, **d}


def test_a_description_dated_earlier_makes_a_repeat():
    # NBC's 10 PM rerun: every source calls it New and dates it today; Gracenote's description doesn't.
    out, fields = flags.dated_in_desc(snl(), "2026-12-19")
    assert out["previously_shown"] and "is_new" not in out
    assert out["previously_shown_date"] == out["original_air_date"] == "2019-12-07" and out["year"] == 2019
    assert set(fields) == {"previously_shown", "previously_shown_date", "is_new", "original_air_date", "year"}
    # Shown that day (the Raptors' game recap at 11 PM): left alone.
    assert flags.dated_in_desc(snl(desc="From Dec. 19, 2026; recap."), "2026-12-19") is None
    # Already a repeat, Live or a Premiere: left alone.
    for flag in ("previously_shown", "is_live", "is_premiere"):
        assert flags.dated_in_desc(snl(**{flag: True}), "2026-12-19") is None
    # The source's own earlier date stays (the FA Cup Classics episode vs the match it shows).
    out, fields = flags.dated_in_desc(snl(original_air_date="2018-05-01", is_new=False), "2026-12-19")
    assert out["original_air_date"] == "2018-05-01" and out["year"] == 2026 and "original_air_date" not in fields
    # Only a date at the start, spelled out.
    assert flags.dated_in_desc(snl(desc="Highlights from Dec. 7, 2019."), "2026-12-19") is None
    assert flags.dated_in_desc(snl(desc="From 2019: the best sketches."), "2026-12-19") is None
    assert flags.desc_date("From Sept. 30, 2023; a classic.") == "2023-09-30"
    assert flags.desc_date("From June 18, 2014") == "2014-06-18"
    assert flags.desc_date("From Mars 1, 2014") is None


def test_live_news():
    out, fields = flags.live_news({"title": "Eyewitness News at 11", "is_new": True}, "news")
    assert out["is_live"] and fields == ["is_live"]
    assert flags.live_news({"title": "Eyewitness News at 11"}, "news") is None  # not new
    assert flags.live_news({"title": "Nightline", "is_new": True}, "news") is None  # taped
    assert flags.live_news({"title": "Dateline NBC", "is_new": True}, "news") is None
    assert flags.live_news({"title": "The Office", "is_new": True}, "series") is None


def test_live_replaces_new():
    d = {"title": "Eyewitness News at 11", "categories": ["News"], "is_new": True, "is_live": True}
    out = Formatter(normalize_formats(None), "UTC", "").format(d, T0, T0 + 1800)
    assert out.get("is_live") and not out.get("is_new")
    out = Formatter(normalize_formats(None), "UTC", "", live_replaces_new=False).format(d, T0, T0 + 1800)
    assert out.get("is_live") and out.get("is_new")


def prog(xml):
    return etree.fromstring(xml)


def test_parser_reads_a_leading_episode_number():
    d = normalize_programme(prog("<programme><title>Jimmy Kimmel Live!</title>"
                                 "<desc>S25 E40 Jason Bateman; David Sedaris Actor Jason Bateman.</desc></programme>"))
    assert (d["season"], d["episode"]) == (25, 40) and d["desc"] == "Jason Bateman; David Sedaris Actor Jason Bateman."
    d = normalize_programme(prog("<programme><title>X</title><desc>Sunday's top stories.</desc></programme>"))
    assert "season" not in d


def test_parser_drops_a_repeat_dated_the_day_it_airs():
    d = normalize_programme(prog("<programme><title>X</title><date>20261205</date><previously-shown /></programme>"), T0)
    assert "original_air_date" not in d and "year" not in d and d["previously_shown"]
    d = normalize_programme(prog("<programme><title>X</title><date>20261123</date><previously-shown /></programme>"), T0)
    assert d["original_air_date"] == "2026-11-23"
    d = normalize_programme(prog("<programme><title>X</title><date>20261205</date><new /></programme>"), T0)
    assert d["original_air_date"] == "2026-12-05"  # a new episode airing on its date


# ------------------------------------------------------------------ games and events


def nhl(**d):
    return {"title": "NHL Hockey - Winnipeg Jets at Vegas Golden Knights", "categories": ["Sports"], **d}


def test_simulcasts_share_live():
    live = {"title": "Grand Slam of Curling - GSOC Open: Men's Finals", "is_live": True, "is_new": True}
    bare = {"title": "Grand Slam of Curling - GSOC Open: Men's Finals"}
    new_only = {"title": "Para Ice Hockey - Gold Medal", "is_new": True}
    bare2 = {"title": "Para Ice Hockey - Gold Medal"}
    later = {"title": "Grand Slam of Curling - GSOC Open: Men's Finals"}
    out = flags.share_simulcasts([(live, T0), (bare, T0 + 300), (new_only, T0), (bare2, T0), (later, T0 + 7200)],
                                 [True] * 5)
    assert out[1][0]["is_live"] and out[1][1] == ["is_live", "is_new"]
    assert out[3][0]["is_new"] and not out[3][0].get("is_live")
    assert 4 not in out and 0 not in out  # hours later isn't the same broadcast; flagged ones stay
    assert flags.share_simulcasts([(live, T0), (bare, T0)], [True, False]) == {}  # not a game or event


def test_dated_replay():
    out, fields = flags.dated_replay(nhl(original_air_date="2026-12-04"), "2026-12-05")
    assert out["previously_shown"] and fields == ["previously_shown"]
    assert flags.dated_replay(nhl(original_air_date="2026-12-05"), "2026-12-05") is None  # today
    assert flags.dated_replay(nhl(original_air_date="2026-12-04", is_live=True), "2026-12-05") is None
    assert flags.dated_replay(nhl(year=2026), "2026-12-05") is None  # a year isn't a date


def test_reaired_games():
    first = nhl()
    second, third = nhl(), nhl()
    tomorrow = nhl()  # a series: the same teams the next day
    other = {"title": "NHL Hockey - Dallas Stars at Vancouver Canucks", "categories": ["Sports"]}
    flagged = nhl(is_live=True)
    out = flags.reaired_games([(first, T0), (second, T0 + 9000), (third, T0 + 18000), (tomorrow, T0 + 26 * 3600),
                               (other, T0 + 9000), (flagged, T0 + 9000)], [True] * 6)
    assert sorted(out) == [1, 2] and out[1][0]["previously_shown"]


def test_classic_repeat():
    assert flags.classic_repeat({"title": "PL Retro"})[0]["previously_shown"]
    assert flags.classic_repeat({"title": "PL Retro", "is_live": True}) is None


def test_previous_showings():
    from app.formatting.flags import previous_showings

    def at(day: int, hour: int) -> int:
        return int(datetime(2026, 12, day, hour, tzinfo=timezone.utc).timestamp())

    title = "Games of the Year"
    mariners = {"title": title, "sub_title": "2026: Seattle Mariners at Los Angeles Angels"}
    cubs = {"title": title, "sub_title": "2026: Chicago Cubs at Chicago White Sox"}
    oilers = {"title": "NHL Hockey", "sub_title": "Edmonton Oilers at Chicago Blackhawks"}
    listings = [
        ({**mariners, "original_air_date": "2026-04-04"}, at(7, 20), "2026-12-07"),
        ({**mariners, "original_air_date": "2026-12-07"}, at(8, 0), "2026-12-08"),  # the 8 PM showing's day
        (dict(cubs), at(9, 20), "2026-12-09"),
        ({**cubs, "original_air_date": "2026-12-09"}, at(10, 2), "2026-12-10"),  # nothing better known
        # Both showings give the same date: the game's, not an echo.
        ({**oilers, "original_air_date": "2026-12-06", "_espn_dated": True}, at(6, 23), "2026-12-06"),
        ({**oilers, "original_air_date": "2026-12-06"}, at(7, 1), "2026-12-07"),
        # The earlier showing was the live game: the next day's replay keeps its date.
        ({"title": "CFB", "sub_title": "MAC Championship: Toledo vs. Buffalo", "is_live": True}, at(5, 20), "2026-12-05"),
        ({"title": "CFB", "sub_title": "MAC Championship: Toledo vs. Buffalo", "original_air_date": "2026-12-05"},
         at(6, 4), "2026-12-06"),
        # Last year's event under the same name, then this year's: told apart by the description.
        ({"title": "Ski Jumping", "sub_title": "Wisla: Men's HS134", "desc": "Day one of the Men's Large Hill.",
          "original_air_date": "2025-12-07"}, at(5, 19), "2026-12-05"),
        ({"title": "Ski Jumping", "sub_title": "Wisla: Men's HS134", "desc": "Day one of the men's HS314.",
          "original_air_date": "2026-12-05"}, at(6, 6), "2026-12-06"),
    ]
    assert previous_showings(listings) == {1: "2026-04-04", 3: ""}


def test_premiere_replaces_new():
    d = {"title": "The Pitt", "sub_title": "7:00 A.M.", "categories": ["Series", "Drama"], "is_new": True, "is_premiere": True}
    out = Formatter(normalize_formats(None), "UTC", "").format(d, T0, T0 + 3600)
    assert out.get("is_premiere") and not out.get("is_new")
    out = Formatter(normalize_formats(None), "UTC", "", premiere_replaces_new=False).format(d, T0, T0 + 3600)
    assert out.get("is_premiere") and out.get("is_new")
    # A premiere the guide doesn't show keeps New: an old film's...
    film = {"title": "Ferris Bueller's Day Off", "categories": ["Movie", "Comedy"], "year": "1986",
            "is_new": True, "is_premiere": True}
    out = Formatter(normalize_formats(None), "UTC", "").format(film, T0, T0 + 7200)
    assert not out.get("is_premiere") and out.get("is_new")
    # ...or one whose type leaves the Premiere flag out.
    formats = normalize_formats(None)
    for t in formats["types"]:
        t["options"]["include_premiere"] = False
    out = Formatter(formats, "UTC", "").format(d, T0, T0 + 3600)
    assert not out.get("is_premiere") and out.get("is_new")


def test_a_days_play_after_a_break_isnt_a_repeat():
    day = {"title": "Test Cricket", "sub_title": "Australia v New Zealand: Test 3 - Day 5", "categories": ["Sport"]}
    h = 3600
    spans = [("seven", 0, 2 * h), ("seven", 2.6 * h, 4.6 * h), ("seven", 5 * h, 7.5 * h), ("seven", 10 * h, 17 * h),
             ("fox", 3 * h, 5 * h)]
    out = flags.reaired_games([(dict(day), int(T0 + a)) for _, a, _ in spans], [True] * 5,
                              where=[(ch, int(T0 + b)) for ch, _, b in spans])
    assert sorted(out) == [3, 4]  # that evening's replay, and another channel's later showing
    game = {"title": "BBL", "sub_title": "Perth v Sydney Thunder", "categories": ["Sport"]}  # a game has no sessions
    out = flags.reaired_games([(game, T0), (dict(game), T0 + 4 * h)], [True] * 2, where=[("a", T0 + 3 * h), ("a", T0 + 7 * h)])
    assert sorted(out) == [1]
