"""Builds look back two days when deciding flags, whatever the guide itself keeps."""

import time

import pytest
from sqlalchemy import select

from app import config, db, pipeline, rulebook, settings_store
from app.metadata.enrich import Enricher, Options
from app.models import BuildRun, ChannelMapping, OutputChannel, OutputProgramme, Source, SourceProgramme
from app.sources.ingest import refresh_source, reload_needed

from .test_pipeline import HOUR, xmltv

LIVE = '<sub-title>{}</sub-title><category>Sports talk</category><episode-num system="dd_progid">{}</episode-num>'


def show(name: str, progid: str, flag: str) -> str:
    return LIVE.format(name, progid) + flag


@pytest.fixture
def guide(tmp_path, monkeypatch):
    """ACC Huddle live 20 hours ago and another 60 hours ago, each called New again tonight. The
    second channel only has something 20 hours ago."""
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'back.db'}")
    base = int(time.time()) // HOUR * HOUR
    a = tmp_path / "a.xml"
    a.write_text(xmltv("a", [
        (base - 60 * HOUR, base - 59 * HOUR, "ACC Huddle", show("Too long ago", "EP000000010001", "<live/><new/>")),
        (base - 20 * HOUR, base - 19 * HOUR, "ACC Huddle", show("Bowl preview", "EP000000010002", "<live/><new/>")),
        (base, base + HOUR, "Some Quiz", ""),
        (base + 5 * HOUR, base + 6 * HOUR, "ACC Huddle", show("Bowl preview", "EP000000010002", "<new/>")),
        (base + 6 * HOUR, base + 7 * HOUR, "ACC Huddle", show("Too long ago", "EP000000010001", "<new/>")),
    ]).replace("</tv>", "") + xmltv("b", [(base - 20 * HOUR, base - 19 * HOUR, "Gone", "")]).split("?>", 1)[1]
        .replace("<tv>", ""))
    with db.session_scope() as s:
        settings_store.set_many(s, {"rules_off": sorted(rulebook.ESPN)})
        src = Source(name="A", kind="file", location=str(a), priority=1)
        chans = [OutputChannel(dispatcharr_id=i, name=n, number=i, selected=True) for i, n in ((1, "One"), (2, "Two"))]
        s.add_all([src, *chans])
        s.flush()
        s.add_all([ChannelMapping(channel_id=c.id, source_id=src.id, xmltv_id=x, rank=0) for c, x in zip(chans, "ab")])
        sid = src.id
    monkeypatch.setattr(pipeline, "NoteFinder", lambda: None)
    assert refresh_source(sid) and pipeline.build()
    return {"sid": sid, "base": base}


def test_what_aired_yesterday_counts_but_isnt_shown(guide):
    base = guide["base"]
    with db.session_scope() as s:
        rows = {p.start: p.data for p in s.scalars(select(OutputProgramme))}
        run = s.scalars(select(BuildRun)).one()
        assert run.programmes == 3
        assert any(w.startswith("Two: sources have no listings") for w in run.warnings)
        one = s.scalars(select(OutputChannel).where(OutputChannel.name == "One")).one().id
    assert sorted(rows) == [base, base + 5 * HOUR, base + 6 * HOUR]
    again = rows[base + 5 * HOUR]
    assert not again["_out"].get("is_new")
    step = next(x for x in again["_steps"] if x["r"] == "aired_live")
    assert step["x"]["from"] == [[one, base - 20 * HOUR]]
    assert rows[base + 6 * HOUR]["_out"].get("is_new")  # 60 hours is too long ago
    assert "Bowl preview" in (config.OUTPUT_DIR / "epg.xml").read_text(encoding="utf-8")
    assert (config.OUTPUT_DIR / "epg.xml").read_text(encoding="utf-8").count("<programme ") == 3


def test_a_source_read_before_this_is_read_again(guide):
    sid = guide["sid"]
    assert not reload_needed(sid)
    with db.session_scope() as s:
        assert len(s.scalars(select(SourceProgramme)).all()) == 5  # all but the one from 60 hours ago
        src = s.get(Source, sid)
        src.fetch_state = {k: v for k, v in src.fetch_state.items() if k != "look_back"}
    assert reload_needed(sid)


def test_tmdb_titles_count_only_whats_shown():
    enricher = Enricher(None, Options(types={"series"}))
    enricher.collect([{"title": "The Office"}, {"title": "The Office"}, {"title": "Gone"}],
                     lambda i, d: "series", lambda d: False, set(), shown=lambda i: i == 1)
    assert {t.name: (len(t.listings), t.shown) for t in enricher.titles.values()} == {"The Office": (2, 1), "Gone": (1, 0)}
