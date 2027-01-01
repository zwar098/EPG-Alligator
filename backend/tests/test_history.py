"""A listing's history: every change is recorded, and the steps read well."""

import json

import pytest

from app import history
from app.formatting import flags
from app.formatting.formats import Formatter, normalize_formats
from app.history import History, changes, dropped_words, record, replay, shorten

T0 = 1798394400  # Dec 27, 2026


def fmt(**kw):
    formats = kw.pop("formats", None)
    return Formatter(normalize_formats(formats), "America/New_York", kw.pop("art", ""), **kw)


def public(d):
    return {k: v for k, v in d.items() if not k.startswith("_") and history._value(v) is not None}


LISTINGS = [
    {"title": "College Football", "sub_title": "Wasabi Fenway Bowl: James Madison vs. Pittsburgh",
     "desc": "They meet in the Wasabi Fenway Bowl at Fenway Park.", "categories": ["Sports", "Football"],
     "previously_shown": True, "season": 2026, "dd_progid": "EP1"},
    {"title": "Eyewitness News", "categories": ["News"], "is_new": True, "is_live": True, "season": 3, "episode": 0},
    {"title": "Mufasa", "categories": ["Movie"], "year": 1999, "is_premiere": True, "is_new": True, "icon": "http://x/a.jpg"},
    {"title": "Dune", "categories": ["Movie"], "year": 2026, "is_premiere": True, "is_new": True, "rating": "PG"},
    {"title": "The View", "sub_title": "Guests", "season": 2, "episode": 4, "original_air_date": "2020-01-02",
     "categories": ["Talk"], "keywords": ["k"], "credits": {"actor": ["A"]}},
    {"title": "Something"},
]


@pytest.mark.parametrize("keep", [True, False])
def test_formatting_steps_account_for_every_change(keep):
    formats = json.loads(json.dumps(normalize_formats(None)))
    if not keep:
        for t in formats["types"]:
            t["options"] = {k: False for k in t["options"]}
    f = fmt(formats=formats, art="http://thumbs")
    for d in LISTINGS:
        steps = []
        out = f.format(d, T0, T0 + 7200, steps)
        assert out == f.format(d, T0, T0 + 7200)  # recording changes nothing
        assert replay(d, steps) == public(out)
        json.dumps(steps)  # stored with the listing


def test_replay_catches_an_unrecorded_change():
    steps = []
    record(steps, "live_news", {"title": "a", "is_new": True}, {"title": "b", "is_new": True})
    with pytest.raises(ValueError):
        replay({"title": "z"}, steps)


def test_record_keeps_only_real_changes():
    steps = []
    record(steps, "classic", {"a": None, "_x": 1, "b": False}, {"a": "", "_x": 2})
    assert steps == []
    assert changes({"episode": 0}, {"episode": None}) == {"episode": [0, None]}  # 0 is a value, not empty


def test_a_build_records_every_change(tmp_path, monkeypatch):
    """A whole build: each listing's steps lead from what was merged to what's in the guide."""
    import copy
    import time

    from sqlalchemy import select

    from app import config, db, pipeline
    from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source
    from app.sources.ingest import refresh_source
    from .test_pipeline import HOUR, xmltv

    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'history.db'}")
    base = int(time.time()) // HOUR * HOUR
    new = "<category>News</category><new/>"
    (tmp_path / "a.xml").write_text(xmltv("a", [
        (base, base + HOUR, "Eyewitness News", new),
        (base + HOUR, base + 2 * HOUR, "Jeopardy!", ""),
        (base + 2 * HOUR, base + 3 * HOUR, "Lost Show", "<sub-title>Pilot</sub-title><desc>From Dec. 7, 2019; x</desc><new/>"),
        (base + 3 * HOUR, base + 4 * HOUR, "Old Tale", "<desc>A tale. (Crime drama, Action) - 2019-11-28</desc>"),
    ]))
    with db.session_scope() as s:
        src = Source(name="A", kind="file", location=str(tmp_path / "a.xml"), priority=1)
        ch = OutputChannel(dispatcharr_id=1, name="One", number=1, selected=True)
        s.add_all([src, ch])
        s.flush()
        s.add(ChannelMapping(channel_id=ch.id, source_id=src.id, xmltv_id="a", rank=0))
        sid = src.id
    assert refresh_source(sid)
    merged = {}
    real = pipeline.merge_channel

    def merge_channel(*args):
        got = real(*args)
        merged.update({mp.start: copy.deepcopy(mp.data) for mp in got})
        return got

    monkeypatch.setattr(pipeline, "merge_channel", merge_channel)
    assert pipeline.build()
    rules = {}
    with db.session_scope() as s:
        for p in s.scalars(select(OutputProgramme)):
            assert replay(merged[p.start], p.data["_steps"]) == public(p.data["_out"])
            rules[p.data["title"]] = [x["r"] for x in p.data["_steps"]]
    assert {"live_news", "live_replaces_new"} <= set(rules["Eyewitness News"])
    assert "guess_known" in rules["Jeopardy!"] and "desc_dated" in rules["Lost Show"]
    assert "desc_tags" in rules["Old Tale"]


def test_words():
    text = "The James Madison Dukes and the Pittsburgh Panthers football teams face off in the {} at Fenway Park in Boston."
    before, after = shorten(text.format("Wasabi Fenway Bowl"), text.format("Fenway Bowl"))
    assert before == "… face off in the Wasabi Fenway Bowl at Fenway …"
    assert after == "… face off in the Fenway Bowl at Fenway …"
    assert dropped_words([("Wasabi Fenway Bowl: A", "Fenway Bowl: A"), ("the Wasabi Fenway", "the Fenway")]) == ["Wasabi"]


def test_borrowed_flags_say_where_from():
    live = {"title": "Curling", "sub_title": "Final", "is_live": True}
    bare = {"title": "Curling", "sub_title": "Final"}
    lenders = {}
    got = flags.share_simulcasts([(live, T0), (bare, T0)], [True, True], lenders)
    assert set(got) == {1} and lenders == {1: {0}}
    ep = {"title": "Show", "season": 1, "episode": 2, "sub_title": "Pilot"}
    lenders = {}
    got = flags.share_episodes([({"title": "Show", "season": 1, "episode": 2}, T0), (ep, T0)], [True, True], lenders)
    assert got[0][0]["sub_title"] == "Pilot" and lenders == {0: {1}}


def test_history_in_words():
    d = LISTINGS[0]
    steps = []
    record(steps, "left_out", force=True, source=9, agree=12)
    marked = {**d, "original_air_date": "2026-12-26"}
    record(steps, "espn_replay", {**d, "previously_shown": None}, marked)
    out = fmt().format(marked, T0, T0 + 7200, steps)
    data = {**marked, "_steps": steps, "_out": out, "_sources": [3, 4], "_method": "primary", "_prov": {"title": 3, "desc": 4},
            "_espn_replay": {"home": "Pittsburgh Panthers", "away": "James Madison Dukes", "start": 1798311600},
            "_espn_check": {"tba": "no_game"}}
    h = History(data, sources={3: "Boston", 4: "US", 9: "Odd"}, channels={}, types={"sports_game_replays": "Game Replays"},
                tz="America/New_York", espn_reasons={"tba": {"no_game": "ESPN has no game"}})
    got = {s["rule"]: s for s in h.steps()}
    order = [s["rule"] for s in h.steps()]
    assert order[0] == "merged" and order.index("espn_replay") < order.index("sorted") < order.index("sponsors")
    assert "left_out" not in order
    assert got["merged"]["text"] == "Boston" and got["merged"]["note"] == "US added the description."
    assert got["espn_replay"]["text"] == "Replay of the game on Dec 26 at 2:00 PM, found by ESPN"
    assert (got["sorted"]["label"], got["sorted"]["text"]) == ("Content type", "Game Replays")
    assert "two sides" not in got["sorted"]["note"]  # the teams are in their own step
    h.start = 1830000000  # it airs in another year: the game's is said
    assert "Dec 26, 2026 at 2:00 PM" in {s["rule"]: s for s in h.steps()}["espn_replay"]["text"]
    assert got["sponsors"]["text"] == "Removed “Wasabi”" and got["sponsors"]["setting"]["to"] == "/rules#sponsors"
    assert h.checked()[0].startswith("Odd was left out") and "12%" in h.checked()[0]
    assert h.checked()[1] == "ESPN, for the teams: ESPN has no game"


def test_every_rule_can_be_put_into_words():
    for rule in history.RULES:
        h = History({"_steps": [{"r": rule, "h": ["season"]}], "_out": {}}, sources={}, channels={}, types={})
        assert all(s["label"] and s["text"] for s in h.steps())
        assert history.RULES[rule].setting is None or history.RULES[rule].setting in history.SETTINGS


def test_artwork_says_which_team_it_lacks():
    def told(shown, *tried, teams=("A", "B")):
        return History({}, sources={}, channels={}, types={})._art({"as": shown, "teams": list(teams), "tried": list(tried)}, {})

    ok, plain = ["nfl", "A", "A", "ok"], ("Matchup artwork from game-thumbs", "")
    assert told("matchup") == plain  # its own names worked
    assert told("matchup", ["nfl", "A", "A", "wrong"], ["nfl", "A", "A Bison", "ok"], ["nfl", "B", "B", "ok"]) == plain
    # Another league has both teams.
    assert told("matchup", ok, ["nfl", "B", "B", "missing"], ["ufl", "A", "A", "ok"], ["ufl", "B", "B", "ok"]) == plain
    text, why = told("matchup", ok, ["nfl", "B", "B", "missing"])
    assert text.endswith("missing one team") and why == "It has no picture for B, so a placeholder is shown."
    text, why = told("matchup", ["nfl", "A", "A", "missing"], ["nfl", "B", "B", "missing"])
    assert text.endswith("missing both teams") and "A and B, so placeholders are" in why
    assert "hasn't answered yet" in told("matchup", ok, ["nfl", "B", "B", None])[1]
    assert told("league", ok, ["nfl", "B", "B", "wrong"]) == (
        "League artwork from game-thumbs", "The matchup would have shown the wrong team for B.")
    assert told("league", teams=())[1] == "There are no two teams to show."


def test_a_fight_has_competitors():
    read = {"league": "Boxing", "home": "Elif Turhan", "away": "Alycia Baumgardner", "fight": True}
    art = {"as": "matchup", "fight": True, "teams": ["A", "B"], "tried": [["boxing", "A", "A", "missing"], ["boxing", "B", "B", "ok"]]}
    h = History({"_steps": [{"r": "read_game", "x": read}, {"r": "art", "x": art}], "_out": {}}, sources={}, channels={}, types={})
    got = {s["rule"]: s for s in h.steps()}
    assert (got["read_game"]["label"], got["read_game"]["note"]) == ("Sport and competitors", "Elif Turhan vs. Alycia Baumgardner.")
    assert got["art"]["text"].endswith("missing one competitor")


def test_a_formats_link_opens_the_listings_type():
    from app import history

    assert history.setting("template", "sports_classics")["to"] == "/formats#sports_classics"
    assert history.setting("template")["to"] == "/formats"  # the Rules page's, about no one listing
    assert history.setting("merged", "series")["to"] == "/settings#merging"


def test_a_replay_by_its_category_says_so():
    said = [next(s for s in history.History({"_steps": [{"r": "classic", "c": {"previously_shown": [None, True]}, **x}]},
                            sources={}, types={}, tz="UTC", channels={}, espn_reasons={}, start=0).steps()
                 if s["rule"] == "classic")
            for x in ({}, {"x": {"category": "classic sport event"}})]
    assert said[0]["text"] == "Added: a game from a past season"
    assert said[1]["text"] == "Added: a replay by its category" and "classic sport event" in said[1]["note"]
