"""Your fixes: exceptions for one show, made from its listing."""

import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import backup, config, db, fixes, history, pipeline, rulebook, scheduler, settings_store
from app.api import guide as guide_api
from app.api import rules as api
from app.formatting.formats import Formatter, normalize_formats
from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source
from app.preview import raw
from app.sources.ingest import refresh_source
from app.sportsdata import teamindex

from .test_pipeline import HOUR, xmltv

SPORT = "<category>Sports</category><category>Hockey</category>"
NOW = int(time.time()) // HOUR * HOUR


def ch(n=1, uuid=None):
    return SimpleNamespace(dispatcharr_id=n, uuid=uuid, name=f"Ch {n}")


def fix(title="1st Look", teams=None, channel=None, **what):
    return {"title": title, "teams": teams, "channel": channel, **what}


# ------------------------------------------------------------------ matching


def test_the_whole_title_must_match():
    f = fixes.Fixes([fix("Today", type="series")])
    for title, hit in (("Today", True), ("TODAY!", True), (" today ", True), ("Early Today", False), ("Today Show", False)):
        assert bool(f.notes(ch(), {"title": title}, [])) is hit
    # The title its sources give, whatever the build made of it since.
    steps = [{"r": "tmdb_split", "c": {"title": ["Today", "Something"]}}]
    assert f.notes(ch(), {"title": "Something"}, steps) == {"_sort_as": "series"}


def test_channels_teams_and_which_wins():
    here, other = fixes.channel_of(ch(1, "u1")), ch(2, "u2")
    f = fixes.Fixes([
        fix("NHL Hockey", ["Bruins", "Panthers"], type="sports_shows"), fix("NHL Hockey", type="news"),
        fix("NHL Hockey", channel=here, type="kids"), fix("NHL Hockey", channel=here, skip="live_title")])
    game = {"title": "NHL Hockey", "sub_title": "Florida Panthers at Boston Bruins", "categories": ["Sports"]}
    assert f.notes(other, game, []) == {"_sort_as": "news"}
    assert f.notes(ch(1, "u1"), game, []) == {"_sort_as": "kids", "_skip": ["live_title"]}
    assert f.notes(ch(9, "u1"), game, [])["_sort_as"] == "kids"  # Dispatcharr's id changed, not the channel
    named = fixes.Fixes([fix("NHL Hockey", type="news"), fix("NHL Hockey", ["Boston Bruins", "Florida Panthers"], type="kids")])
    assert named.notes(other, game, [])["_sort_as"] == "kids"  # either way round, and the most specific
    assert named.notes(other, {**game, "sub_title": "Boston Bruins at Dallas Stars"}, [])["_sort_as"] == "news"


@pytest.mark.parametrize("bad", [
    {}, "x", fix(""), fix("!!"), fix(), fix(type="series", skip="live_news"), fix(type="sports_classics"),
    fix(skip="merged"), fix(skip="nope"), fix(teams=["A"], type="series"), fix(channel={"name": "x"}, type="series")])
def test_bad_fixes(bad):
    with pytest.raises(ValueError):
        rulebook.check({"fixes": [bad]})


def test_a_new_type_replaces_the_old_one():
    a, b, c = fix(type="series"), fix("1ST LOOK!", type="news"), fix(skip="live_news")
    assert fixes.with_added([a, c], b) == [c, b]
    assert rulebook.check({"fixes": [c, c]})["fixes"] == [c]
    assert len(fixes.with_added([a], fix(channel=fixes.channel_of(ch()), type="news"))) == 2


# ------------------------------------------------------------------ sorting


def sort(d, minutes=150):
    return Formatter(normalize_formats(None)).classify_why(d, NOW, NOW + minutes * 60)


def test_sorted_as_the_fix_says():
    d = {"title": "1st Look", "categories": ["News"]}
    assert sort(d)[0]["id"] == "news"
    t, why = sort({**d, "_sort_as": "series"})
    assert (t["id"], why) == ("series", "your fix")
    assert sort({**d, "_sort_as": "gone"})[0]["id"] == "news"
    ad = {"title": "Paid Programming", "categories": ["Paid Programming"], "_sort_as": "series"}
    assert sort(ad)[0]["id"] == "series" and not Formatter(normalize_formats(None)).is_ad(ad)


@pytest.mark.parametrize("extra,minutes,want", [
    ({}, 30, "sports"), ({"previously_shown": True}, 150, "sports_game_replays"),
    ({"previously_shown": True, "is_live": True}, 150, "sports"),
    ({"original_air_date": "1994-05-01"}, 150, "sports_classics")])
def test_a_game_is_still_a_replay_or_a_classic(extra, minutes, want):
    # "Highlights" makes it a show, and 30 minutes too, unless a fix says it's a game.
    d = {"title": "Stanley Cup Highlights", "categories": ["Sports"], "_sort_as": "sports", **extra}
    assert sort({k: v for k, v in d.items() if k != "_sort_as"}, minutes)[0]["id"] == "sports_shows"
    assert sort(d, minutes)[0]["id"] == want


def test_formatting_rules_can_be_skipped():
    f = Formatter(normalize_formats(None))
    news = {"title": "News", "categories": ["News"], "is_live": True, "is_new": True}
    assert "is_new" not in f.format(news, NOW, NOW + HOUR)
    assert f.format({**news, "_skip": ["live_replaces_new"]}, NOW, NOW + HOUR)["is_new"]
    film = {"title": "Old", "categories": ["Movie"], "is_premiere": True, "is_new": True, "year": 1990}
    assert "is_premiere" not in f.format(film, NOW, NOW + HOUR)
    kept = f.format({**film, "_skip": ["old_film", "premiere_replaces_new"]}, NOW, NOW + HOUR)
    assert kept["is_premiere"] and kept["is_new"]
    bowl = {"title": "College Football", "sub_title": "Allstate Sugar Bowl: Texas at Ohio State", "categories": ["Sports"]}
    assert "Allstate" not in str(f.format(bowl, NOW, NOW + 3 * HOUR))
    steps = []
    assert "Allstate" in str(f.format({**bowl, "_skip": ["sponsors"]}, NOW, NOW + 3 * HOUR, steps))
    assert not any(x["r"] == "sponsors" for x in steps)


# ------------------------------------------------------------------ the whole way


@pytest.fixture
def guide(tmp_path, monkeypatch):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'fixes.db'}")
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: None)
    monkeypatch.setattr(pipeline, "NoteFinder", lambda: None)
    teamindex.set_index({})
    look = ("1st Look", "<category>News</category><new/>")
    shows = {"a": [look, ("NHL Hockey", f"<sub-title>Bruins at Panthers</sub-title>{SPORT}"),
                   ("NHL Hockey", f"<sub-title>Stars at Kings</sub-title>{SPORT}"), ("Early Look", look[1])],
             "b": [look, look]}
    with db.session_scope() as s:
        settings_store.set_many(s, {"rules_off": sorted(rulebook.ESPN)})
        ids = []
        for n, (x, listed) in enumerate(shows.items(), 1):
            (tmp_path / f"{x}.xml").write_text(xmltv(x, [
                (NOW + 3 * i * HOUR, NOW + 3 * (i + 1) * HOUR, *t) for i, t in enumerate(listed)]))
            src = Source(name=x, kind="file", location=str(tmp_path / f"{x}.xml"), priority=n)
            c = OutputChannel(dispatcharr_id=n, uuid=f"u{n}", name=f"Ch {n}", number=n, selected=True)
            s.add_all([src, c])
            s.flush()
            s.add(ChannelMapping(channel_id=c.id, source_id=src.id, xmltv_id=x, rank=0))
            ids.append(src.id)
    for i in ids:
        assert refresh_source(i)
    assert pipeline.build()


def rows():
    with db.session_scope() as s:
        return [(p.id, p.channel_id, p.data) for p in s.scalars(
            select(OutputProgramme).order_by(OutputProgramme.channel_id, OutputProgramme.start))]


def save(**body):
    with db.session_scope() as s:
        api.save(api.RulesBody(**body), s)
    assert pipeline.build()


def test_fixing_a_show_from_its_listing(guide):
    before = rows()
    assert [d["_out"]["_type"] for _, _, d in before] == ["news", "sports", "sports", "news", "news", "news"]
    with db.session_scope() as s:
        o = api.fix_for(before[0][0], s)
        assert o["title"] == "1st Look" and o["teams"] is None and o["type"] == "news" and o["fixes"] == []
        assert [(x["channel"], x["count"]) for x in o["counts"]] == [(False, 3), (True, 1)]
        assert "live_news" in [r["id"] for r in o["rules"]] and o["channel"]["name"] == "Ch 1"
        assert "sports_classics" not in [t["id"] for t in o["types"]]
        got = api.try_out(api.RulesBody(add_fix=fix(type="series")), s)
        assert got["changed"] == 3 and [x["title"] for x in got["changes"]] == ["1st Look"] * 3
        assert settings_store.get(s, "fixes") == []
        steps = guide_api.programme(before[0][0], s)["history"]
        assert [x["rule"] for x in steps if x["skippable"]] == [r["id"] for r in o["rules"]]

    save(add_fix=fix(type="series"))
    now = rows()
    assert [d["_out"]["_type"] for _, _, d in now] == ["series", "sports", "sports", "news", "series", "series"]
    assert "is_live" not in now[0][2]["_out"] and now[3][2]["_out"]["is_live"]  # not news, so not a live newscast
    with db.session_scope() as s:
        step = next(x for x in guide_api.programme(now[0][0], s)["history"] if x["rule"] == "fixed")
        assert step["text"] == "Always sorted as Series." and step["setting"]["to"] == "/rules#fixes"
        page = api.rules(s)
        assert [(f["title"], f["type"], f["count"]) for f in page["fixes"]] == [("1st Look", "series", 3)]
        assert api.fix_for(now[0][0], s)["fixes"][0]["type"] == "series"
        key = page["fixes"][0]["key"]
    # The Formats preview sorts it the same way.
    f = pipeline.make_formatter({"rules_off": []})
    assert f.classify(raw(now[0][2]))["id"] == "series"

    save(remove_fixes=[key])
    assert [d["_out"] for _, _, d in rows()] == [d["_out"] for _, _, d in before]
    with db.session_scope() as s:
        assert settings_store.get(s, "fixes") == [] and api.rules(s)["fixes"] == []


def test_a_rule_kept_off_one_channel_and_one_matchup(guide):
    with db.session_scope() as s:
        channel = fixes.channel_of(s.scalars(select(OutputChannel).where(OutputChannel.name == "Ch 2")).one())
        o = api.fix_for(rows()[1][0], s)
    assert o["teams"] == ["Bruins", "Panthers"]
    assert [(x["teams"], x["channel"], x["count"]) for x in o["counts"]] == [
        (True, False, 1), (True, True, 1), (False, False, 2), (False, True, 2)]
    save(add_fix=fix(channel=channel, skip="live_news"))
    save(add_fix=fix("NHL Hockey", o["teams"], type="sports_shows"))
    with db.session_scope() as s:  # a sports show's format doesn't read teams, but they can still be renamed
        assert api.fix_for(rows()[1][0], s)["names"]["teams"] == ["Bruins", "Panthers"]
    out = [d["_out"] for _, _, d in rows()]
    assert [bool(x.get("is_live")) for x in out] == [True, False, False, True, False, False]
    assert [x["_type"] for x in out[1:3]] == ["sports_shows", "sports"]
    steps = rows()[4][2]["_steps"]
    assert history.History({"_steps": steps}, sources={}, channels={}, types={}).steps()[1]["text"] == \
        "“Marked Live: a new newscast” isn't used on it."


def test_teams_espn_names_in_the_build(guide, monkeypatch):
    # A listing that says TBA until ESPN's step fills it in gets its matchup's fix after that.
    monkeypatch.setattr(pipeline, "live_in_title", lambda d, day, sport: (
        {**d, "sub_title": "Bruins at Panthers"}, ["sub_title"]) if "Stars" in str(d.get("sub_title")) else None)
    save(add_fix=fix("NHL Hockey", ["Bruins", "Panthers"], type="sports_shows"))
    got = [d for _, _, d in rows()][1:3]
    assert [d["_out"]["_type"] for d in got] == ["sports_shows"] * 2
    assert [sum(x["r"] == "fixed" for x in d["_steps"]) for d in got] == [1, 1]


def test_bad_and_stale_requests(guide):
    with db.session_scope() as s:
        with pytest.raises(HTTPException) as e:
            api.save(api.RulesBody(add_fix=fix(skip="merged")), s)
        assert e.value.status_code == 400
        with pytest.raises(HTTPException) as e:
            api.fix_for(10**9, s)
        assert e.value.status_code == 404


def test_backups_keep_them(guide):
    with db.session_scope() as s:
        channel = fixes.channel_of(s.scalars(select(OutputChannel).where(OutputChannel.name == "Ch 2")).one())
    save(add_fix=fix(channel=channel, skip="live_news"))
    with db.session_scope() as s:
        data = backup.export(s)
        assert len(data["settings"]["fixes"]) == 1
        # Another Dispatcharr, which knows the channel by other ids.
        s.scalars(select(OutputChannel).where(OutputChannel.name == "Ch 2")).one().dispatcharr_id = 77
        s.scalars(select(OutputChannel).where(OutputChannel.name == "Ch 2")).one().uuid = "new"
        settings_store.set_many(s, {"fixes": []})
        s.flush()
        from app.api.system import check_settings
        backup.apply(s, data, "replace", check_settings)
        assert settings_store.get(s, "fixes") == [fix(channel={"id": 77, "uuid": "new", "name": "Ch 2"}, skip="live_news")]
