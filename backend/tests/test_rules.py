"""The Rules page: every rule is listed and explained, and counts and listings match the guide."""

import re

from app import db, history, rulebook
from app.api import rules as api
from app.formatting import flags, guessing
from app.models import OutputChannel, OutputProgramme
from app.settings_store import DEFAULTS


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
    assert rulebook.is_on("college_league", {"espn_mark_replays": True}) is True
    assert rulebook.is_on("sponsors", {"drop_sponsors": False}) is False
    assert rulebook.is_on("live_news", DEFAULTS) is None


def test_examples_match_their_patterns():
    for title in rulebook.EXAMPLES["guess_news_title"]:
        assert guessing.NEWS.search(title), title
    for title in rulebook.EXAMPLES["guess_sports_title"]:
        assert guessing.SPORTS_TITLE.search(title), title
    for title in flags.TAPED_SHOWS:
        assert flags.TAPED_NEWS.search(f"{title} special"), title


def test_limits_come_from_the_code(monkeypatch):
    assert "12 hours" in " ".join(rulebook.explain(DEFAULTS)["aired_earlier"]["points"])
    monkeypatch.setattr(flags, "REAIRED_WITHIN", 8 * 3600)
    assert "8 hours" in " ".join(rulebook.explain(DEFAULTS)["aired_earlier"]["points"])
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
