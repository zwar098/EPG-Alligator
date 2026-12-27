"""The Rules page: every rule is listed and explained, and counts and listings match the guide."""

import re

import pytest
from fastapi import HTTPException

from app import db, history, rulebook, scheduler, settings_store
from app.api import rules as api
from app.api.system import EDITABLE, check_settings
from app.formatting import flags, guessing
from app.models import OutputChannel, OutputProgramme
from app.pipeline import formatter_inputs
from app.settings_store import DEFAULTS
from app.sportsdata import replays, tba


def test_every_rule_is_in_one_group_and_explained():
    listed = [r for g in rulebook.GROUPS for r in g.rules]
    assert sorted(listed) == sorted(history.RULES)
    assert len({r.name for r in history.RULES.values()}) == len(history.RULES)
    for values in (DEFAULTS, {**DEFAULTS, "merge_mode": "majority", "event_note_source": "espn"}):
        how = rulebook.explain(values)
        assert set(how) == set(history.RULES)
        for x in how.values():
            assert all(isinstance(p, str) and p.endswith((".", "”.")) for p in x["points"])
            assert all(isinstance(i, str) and i for ls in x["lists"] for i in ls["items"])


def test_switches_are_real_settings_and_have_a_place_to_change_them():
    for rule, keys in rulebook.SWITCHES.items():
        assert history.setting(rule) and all(k in DEFAULTS for k in keys)
    assert rulebook.is_on("tmdb_fill", DEFAULTS) is False and rulebook.is_on("tmdb_fill", {"tmdb_enabled": True}) is True
    assert rulebook.is_on("merged", DEFAULTS) is None
    assert set(rulebook.ESPN) < set(rulebook.OFF) and rulebook.switch("event_note")["off"] is None
    for rule in [*rulebook.OFF, "event_note"]:
        sw = rulebook.switch(rule)  # whatever can be edited has its place in the sentence
        keys = [n["key"] for n in sw["numbers"] + sw["choices"]] + ([sw["text"]["key"]] if sw["text"] else [])
        assert re.findall(r"{(\w+)}", sw["sentence"] or "") == keys
    for rule in rulebook.OFF:
        assert rulebook.is_on(rule, DEFAULTS) is True and rulebook.is_on(rule, {"rules_off": [rule]}) is False
        assert history.setting(rule)["to"] == f"/rules#{rule}"
    assert not set(rulebook.OFF) & set(rulebook.SWITCHES)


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
        api.save(api.RulesBody(rules_off=[]), s)  # switched back on; the rest stays
        assert settings_store.get(s, "rules_off") == [] and settings_store.get(s, "aired_earlier_hours") == 6
        for bad in ({"aired_earlier_hours": 0}, {"aired_earlier_hours": 1.5}, {"simulcast_minutes": 61}, {"live_early_minutes": 181}, {"game_hours": 0}, {"tba_minutes": 0},
                    {"event_note_source": "nonsense"}, {"new_film_years": 101}):
            with pytest.raises(HTTPException):
                api.save(api.RulesBody(**bad), s)
    assert not EDITABLE & set(rulebook.SETTING_KEYS)  # only here, where saving rebuilds
    with pytest.raises(HTTPException):  # and a setup file's are checked too
        check_settings({"taped_changes": {"added": [1]}})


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
