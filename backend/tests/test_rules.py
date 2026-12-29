"""The Rules page: every rule is listed and explained, and counts and listings match the guide."""

import re

import pytest
from fastapi import HTTPException

from app import db, history, rulebook, scheduler, settings_store
from app.api import rules as api
from app.api.system import EDITABLE, check_settings
from app.formatting import flags, guessing, lists, sports
from app.models import OutputChannel, OutputProgramme
from app.pipeline import formatter_inputs
from app.settings_store import DEFAULTS
from app.sportsdata import replays, tba


def test_every_rule_is_in_one_group_and_explained():
    listed = [r for g in rulebook.GROUPS for r in g.rules]
    assert sorted([*listed, "fixed"]) == sorted(history.RULES)  # your fixes have their own section
    assert len({r.name for r in history.RULES.values()}) == len(history.RULES)
    for values in (DEFAULTS, {**DEFAULTS, "merge_mode": "majority", "event_note_source": "espn"}):
        how = rulebook.explain(values)
        assert set(how) == set(listed)
        for x in how.values():
            assert all(isinstance(p, str) and p.endswith(".") for p in [*x["points"], *x["steps"]] if not p.endswith(":"))
            assert x["steps"] or not any(p.endswith(":") for p in x["points"])  # ":" leads to the numbered steps
            assert all(isinstance(i, str) and i for ls in x["lists"] for i in ls["items"])


def test_switches_are_real_settings_and_have_a_place_to_change_them():
    for rule, keys in rulebook.SWITCHES.items():
        assert history.setting(rule) and all(k in DEFAULTS for k in keys)
    assert rulebook.is_on("tmdb_fill", DEFAULTS) is False and rulebook.is_on("tmdb_fill", {"tmdb_enabled": True}) is True
    assert rulebook.is_on("merged", DEFAULTS) is None
    assert set(rulebook.ESPN) < set(rulebook.OFF) and rulebook.switch("event_note")["off"] is None
    for rule in {*rulebook.OFF, *rulebook.SENTENCES}:
        sw = rulebook.switch(rule)  # whatever can be edited has its place in the sentence
        keys = [x["key"] for kind in ("numbers", "choices", "tables", "texts") for x in sw[kind]]
        named = re.findall(r"{(\w+)}", sw["sentence"] or "")
        others = [f"other_{x['key']}" for x in sw["choices"] if len(x["options"]) == 2]  # the one not picked, in words
        assert [k for k in named if k not in others] == keys
    for rule in rulebook.OFF:
        assert rulebook.is_on(rule, DEFAULTS) is True and rulebook.is_on(rule, {"rules_off": [rule]}) is False
        assert history.setting(rule)["to"] == f"/rules#{rule}"
    assert not set(rulebook.OFF) & set(rulebook.SWITCHES)


def test_known_leagues_are_grouped_by_sport():
    leagues = rulebook.explain(DEFAULTS)["read_game"]["lists"][0]
    groups = {g["label"]: g["items"] for g in leagues["groups"]}
    names = [n for items in groups.values() for n in items]
    assert sorted(names) == sorted({n for _, n, _ in sports.LEAGUES}) == sorted(leagues["items"])  # each once
    assert "NFL" in groups["Football"] and "MLS" in groups["Soccer: leagues and cups"]
    assert "UEFA Euro" in groups["Soccer: national teams"] and "TGL" in groups["Other sports"]


def test_examples_match_their_patterns():
    for title in rulebook.EXAMPLES["guess_news_title"]:
        assert guessing.NEWS.search(title), title
    for title in rulebook.EXAMPLES["guess_sports_title"]:
        assert guessing.SPORTS_TITLE.search(title), title
    for title in flags.TAPED_SHOWS:
        assert flags.TAPED_NEWS.search(f"{title} special"), title


def test_limits_come_from_the_settings_and_code():
    assert "12 hours" in " ".join(rulebook.explain(DEFAULTS)["aired_earlier"]["points"])
    assert "8 hours" in " ".join(rulebook.explain({**DEFAULTS, "aired_earlier_hours": 8})["aired_earlier"]["points"])
    default = rulebook.Choices(DEFAULTS)
    assert (default.aired_earlier_within, default.simulcast_within, default.live_early_start) == \
        (flags.REAIRED_WITHIN, flags.SIMULCAST_WITHIN, replays.EARLY_START)
    assert (default.tba_window, default.game_hours) == (tba.WINDOW, (replays.GAME_HOURS, replays.LONG_GAME_HOURS))
    assert rulebook.Choices({"live_early_minutes": 0}).live_early_start == 0
    assert default.taped.pattern == flags.TAPED_NEWS.pattern
    assert not re.search(r"\d+ seconds", str(rulebook.explain(DEFAULTS)))


def test_counts_and_listings(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'rules.db'}")
    news = {"r": "live_news", "c": {"is_live": [None, True]}}
    with db.session_scope() as s:
        ch = OutputChannel(dispatcharr_id=5, name="Five", number=5, selected=True)
        s.add(ch)
        s.flush()
        for i, (title, steps) in enumerate([("Early Today", [news]), ("Early Today", [news]), ("Today", [news]),
                                            ("Film", [{"r": "hidden", "h": ["dd_progid"]}])]):
            s.add(OutputProgramme(channel_id=ch.id, start=i * 3600, stop=i * 3600 + 3600,
                                  data={"title": "raw", "_out": {"title": title}, "_steps": steps}))
        s.flush()
        got = api.rules(s)
        by_id = {r["id"]: r for g in got["groups"] for r in g["rules"]}
        assert got["counted"] and got["listings"] == 4
        assert by_id["live_news"]["count"] == 3 and by_id["merged"]["count"] is None
        assert by_id["hidden"]["count"] == 0  # only internal ids: not shown in the history either
        titles = api.listings("live_news", s)["titles"]
        assert [(t["title"], t["count"], len(t["airings"])) for t in titles] == [("Early Today", 2, 2), ("Today", 1, 1)]
        assert titles[0]["airings"][0]["channel"] == "Five"
        s.execute(OutputProgramme.__table__.delete())


def test_taped_shows_keep_only_the_changes():
    text = rulebook.taped_text()
    assert flags.taped_changes(text) is None
    edited = text.replace("Dateline\n", "") + "\n GMA3 \ngma3\n"
    changes = flags.taped_changes(edited)
    assert changes == {"removed": ["dateline"], "added": ["GMA3"]}
    assert flags.taped_changes(rulebook.taped_text(changes)) == changes
    taped = flags.taped_pattern(flags.taped_shows(changes))
    show = lambda t: flags.live_news({"title": t, "is_new": True}, "news", taped)  # noqa: E731
    assert show("GMA3: What You Need to Know") is None and show("Nightline") is None
    assert show("Dateline NBC") and show("GMA30")
    everything = {"removed": list(flags.TAPED_SHOWS), "added": []}
    assert flags.taped_changes("") == everything
    assert flags.live_news({"title": "Nightline", "is_new": True}, "news",
                           flags.taped_pattern(flags.taped_shows(everything)))  # an empty list: nothing is taped


def test_saving_from_the_page(tmp_path, monkeypatch):
    db.init_engine(f"sqlite:///{tmp_path / 'rules.db'}")
    builds = []
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: builds.append(kw))
    with db.session_scope() as s:
        start = api.rules(s)["settings"]
        assert api.save(api.RulesBody(**start), s) == start and not builds  # nothing changed
        got = api.save(api.RulesBody(rules_off=["classic", "unknown"], aired_earlier_hours=6,
                                     taped_shows=start["taped_shows"] + "\nGMA3"), s)
        assert got["rules_off"] == ["classic"] and got["aired_earlier_hours"] == 6 and got["taped_shows"].endswith("\nGMA3")
        assert len(builds) == 1 and settings_store.get(s, "taped_changes") == {"removed": [], "added": ["GMA3"]}
        by_id = {r["id"]: r for g in api.rules(s)["groups"] for r in g["rules"]}
        assert by_id["classic"]["on"] is False and by_id["classic"]["switch"]["off"]
        assert by_id["merged"]["switch"] is None
        lines = {"added_leagues": "WSL=WSL\n\nWSL = WSL",
                 "own_team_names": "Plymouth P. = Plymouth Parkway",
                 "known_shows": start["known_shows"].replace("Wheel Of Fortune = Series, Game Show\n", "") + "\nMy Show = News"}
        got = api.save(api.RulesBody(**lines), s)
        assert got["added_leagues"] == "WSL = WSL" and got["known_shows"].endswith("\nMy Show = News")
        assert settings_store.get(s, "known_changes") == {"removed": ["wheel of fortune"], "added": ["My Show = News"]}
        for key in lines:
            with pytest.raises(HTTPException, match="both parts"):
                api.save(api.RulesBody(**{key: "NFL ="}), s)
        rows = [{"league": " NFL ", "name": "Pro  Football"}, {"league": "NBA", "name": "NBA", "sport": True},
                {"league": "MLB", "sport": False}, {"league": "", "name": "x"}]
        got = api.save(api.RulesBody(league_names=rows), s)["league_names"]  # one that changes nothing goes
        assert got == [{"league": "NFL", "name": "Pro Football", "sport": True}, {"league": "MLB", "name": "", "sport": False}]
        with pytest.raises(HTTPException, match="characters"):
            api.save(api.RulesBody(league_names=[{"league": "NFL", "name": "x" * 121}]), s)
        with pytest.raises(HTTPException, match="damaged"):
            api.league_shows(api.LeaguesBody(rows=[{"league": 5}]), s)
        with pytest.raises(HTTPException, match="at least 2 letters"):
            api.save(api.RulesBody(added_leagues="A = a, ,"), s)
        api.save(api.RulesBody(rules_off=[]), s)  # switched back on; the rest stays
        assert settings_store.get(s, "rules_off") == [] and settings_store.get(s, "aired_earlier_hours") == 6
        for bad in ({"aired_earlier_hours": 0}, {"aired_earlier_hours": 1.5}, {"simulcast_minutes": 61}, {"live_early_minutes": 181}, {"game_hours": 0}, {"tba_minutes": 0},
                    {"event_note_source": "nonsense"}, {"new_film_years": 101}):
            with pytest.raises(HTTPException):
                api.save(api.RulesBody(**bad), s)
    assert not EDITABLE & set(rulebook.SETTING_KEYS)  # only here, where saving rebuilds
    with pytest.raises(HTTPException):  # and a setup file's are checked too
        check_settings({"taped_changes": {"added": [1]}})
    with pytest.raises(HTTPException):
        check_settings({"league_names": 5})
    # 0.4.0's text, from a backup of it
    assert rulebook.check({"league_names": "NFL = Pro"})["league_names"] == [{"league": "NFL", "name": "Pro", "sport": False}]


def test_well_known_shows_keep_only_the_changes():
    text = lists.known_text()
    assert "Jeopardy = Series, Game Show" in text and lists.known_changes(text) is None
    assert lists.known_shows() == guessing.KNOWN
    edited = text.replace("Jeopardy = Series, Game Show", "Jeopardy! = Quiz").replace("The View = Talk\n", "")
    changes = lists.known_changes(edited)
    assert changes == {"removed": ["the view"], "added": ["Jeopardy! = Quiz"]}
    assert lists.known_text(changes) == edited
    known = lists.known_shows(changes)
    assert known["jeopardy"] == ["Quiz"] and "the view" not in known and rulebook.Choices({"known_changes": changes}).known == known


def test_leagues_to_pick_from(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'rules.db'}")
    read = lambda **x: [{"r": "read_game", "x": x}]  # noqa: E731
    with db.session_scope() as s:
        ch = OutputChannel(dispatcharr_id=5, name="Five", number=5, selected=True)
        s.add(ch)
        s.flush()
        for i, (title, steps) in enumerate([("A", read(name="NFL", league="Pro", own=True)), ("B", read(name="NFL", league="Pro")),
                                            ("C", read(name="NBA", league="NBA")), ("WSL", read(home="X", away="Y")), ("D", [])]):
            s.add(OutputProgramme(channel_id=ch.id, start=i, stop=i + 1, data={"_out": {"title": title}, "_steps": steps}))
        s.flush()
        assert api.leagues(s) == {"names": [{"name": "NFL", "count": 2}, {"name": "NBA", "count": 1}],
                                  "without": [{"name": "WSL", "count": 1}]}
        s.execute(OutputProgramme.__table__.delete())


def test_old_settings_become_switches(tmp_path):
    up = settings_store.upgrade_settings
    assert "rules_off" not in up({"guide_days": 5})
    assert up({"espn_fill_tba": True, "espn_mark_replays": True, "drop_sponsors": True})["rules_off"] == []
    got = up({"espn_fill_tba": True, "espn_mark_replays": False, "live_replaces_new": False})
    assert got == {"rules_off": ["espn_joined", "espn_live", "espn_replay", "live_replaces_new"]}
    both = up({"espn_fill_tba": False, "espn_mark_replays": False})["rules_off"]
    assert sorted(both) == sorted(rulebook.ESPN)  # leagues and rankings ran with either on
    # Merging an older file keeps the switches it says nothing about.
    assert up({"drop_sponsors": True}, ["classic", "sponsors"])["rules_off"] == ["classic"]
    assert all(r in rulebook.OFF for rules in settings_store.NOW_RULES.values() for r in rules)

    db.init_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with db.session_scope() as s:
        settings_store.set_many(s, {"drop_sponsors": False, "premiere_replaces_new": True, "rules_off": ["classic"]})
        for _ in range(2):  # starting again changes nothing more
            settings_store.rename_old_defaults(s)
            assert settings_store.get(s, "rules_off") == ["classic", "sponsors"]
        assert not set(settings_store.NOW_RULES) & set(settings_store.get_all(s))


def test_switches_reach_the_formatter():
    on = formatter_inputs(DEFAULTS)
    off = formatter_inputs({**DEFAULTS, "rules_off": list(rulebook.OFF)})
    keys = ("drop_sponsors", "live_replaces_new", "premiere_replaces_new")
    assert all(on[k] is True and off[k] is False for k in keys)
    assert on["new_film_years"] == 1 and off["new_film_years"] > 1000  # no film is that old
