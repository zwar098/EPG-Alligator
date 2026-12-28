"""One-off events whose teams are named on another channel only."""

import time

import pytest
from sqlalchemy import select

from app import config, db, history, pipeline, rulebook, settings_store
from app.formatting.notetext import Sponsors
from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source
from app.sources.ingest import refresh_source
from app.sportsdata import teamindex
from app.sportsdata.oneoff import find_teams

from .test_pipeline import HOUR, xmltv

PEACH = "CFP Quarterfinal at the Chick-fil-A Peach Bowl"
SPORT = ["Sports", "Show", "Sports event", "Football"]
NOW = int(time.time()) // HOUR * HOUR


def on(title, sub=None, at=0, cats=SPORT):
    d = {"title": title, "categories": cats}
    return NOW + at * 60, NOW + at * 60 + 3 * HOUR, {**d, "sub_title": sub} if sub else d


def test_teams_from_the_same_event():
    assert find_teams([on(PEACH, "SkyCast: BYU vs. Georgia"), on(PEACH, at=10), on(PEACH, "BYU vs. Georgia"), on(PEACH.upper())]) == {
        1: ("BYU vs. Georgia", [0, 2]), 3: ("BYU vs. Georgia", [0, 2])}
    # Either way round is the same game.
    assert 2 in find_teams([on(PEACH, "BYU vs. Georgia"), on(PEACH, "Georgia vs. BYU"), on(PEACH)])


@pytest.mark.parametrize("listings", [
    [on(PEACH), on(PEACH)],  # nobody names them
    [on(PEACH, "Pregame"), on(PEACH)],
    [on(PEACH, "BYU vs. Georgia"), on(PEACH, at=45)],  # another airing
    [on(PEACH, "BYU vs. Georgia"), on(PEACH, "Teams TBA")],  # has a subtitle: the TBA rules'
    [on(PEACH, "BYU vs. Georgia"), on(PEACH, cats=["News"])],
    [on(PEACH, "BYU vs. Georgia"), on(PEACH, cats=["Sports", "Sports non-event"])],
    [on("CFP Semifinal", "BYU vs. Georgia"), on("CFP Semifinal", "Utah vs. Iowa", at=300), on("CFP Semifinal")],  # two games
    [on("NFL Football", "Bengals at Ravens"), on("NFL Football")],  # a league, though the guide has one game
])
def test_left_alone(listings):
    assert find_teams(listings) == {}


def test_a_bowls_replays_take_its_teams():
    assert find_teams([on(PEACH, "BYU vs. Georgia"), on(PEACH, at=36 * 60), on(PEACH, at=-300)]) == {1: ("BYU vs. Georgia", [0])}
    # Other finals may be played more than once.
    assert find_teams([on("NBA Cup Final", "Knicks vs. Spurs"), on("NBA Cup Final", at=36 * 60)]) == {}


def test_sponsors_in_capitals():
    drop = Sponsors().text
    assert drop("CFP Quarterfinal at the VRBO Fiesta Bowl") == "CFP Quarterfinal at the Fiesta Bowl"
    assert drop("SERVPRO First Responder Bowl") == "First Responder Bowl" and drop("Ethos Citrus Bowl") == "Citrus Bowl"


def test_in_a_build(tmp_path, monkeypatch):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'oneoff.db'}")
    monkeypatch.setattr(pipeline, "NoteFinder", lambda: None)
    teamindex.set_index({})
    cats = "".join(f"<category>{c}</category>" for c in SPORT)
    off = sorted(rulebook.ESPN)
    with db.session_scope() as s:
        settings_store.set_many(s, {"rules_off": off})
        ids = []
        for n, (x, sub) in enumerate((("a", "<sub-title>BYU vs. Georgia</sub-title>"), ("b", "")), 1):
            (tmp_path / f"{x}.xml").write_text(xmltv(x, [(NOW, NOW + 3 * HOUR, PEACH, sub + cats)]))
            src = Source(name=x, kind="file", location=str(tmp_path / f"{x}.xml"), priority=n)
            c = OutputChannel(dispatcharr_id=n, name=f"Ch {n}", number=n, selected=True)
            s.add_all([src, c])
            s.flush()
            s.add(ChannelMapping(channel_id=c.id, source_id=src.id, xmltv_id=x, rank=0))
            ids.append(src.id)
    for i in ids:
        refresh_source(i)

    def second():
        pipeline.build()
        with db.session_scope() as s:
            return dict(s.scalars(select(OutputProgramme).where(OutputProgramme.channel_id == 2)).one().data)

    d = second()
    step = next(x for x in d["_steps"] if x["r"] == "same_event")
    assert d["sub_title"] == "BYU vs. Georgia" and step["x"]["from"] == [[1, NOW]]
    assert any(x["r"] == "read_game" for x in d["_steps"])
    told = history.History(d, sources={}, channels={1: "ESPN"}, types={}, tz="UTC")._same_event(step["x"], {})
    assert told[1].startswith("The same event is on ESPN (")
    with db.session_scope() as s:
        settings_store.set_many(s, {"rules_off": [*off, "same_event"]})
    d = second()
    assert "sub_title" not in d and not any(x["r"] == "same_event" for x in d["_steps"])
