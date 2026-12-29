"""Try it: a trial says what saving would do, and leaves everything as it was."""

import threading
import time

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from app import config, db, pipeline, scheduler, settings_store, trial
from app.api import rules as api
from app.formatting import sports
from app.formatting.formats import normalize_formats
from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source
from app.sources.ingest import refresh_source
from app.sportsdata import espn, teamindex, thumbs

from .test_pipeline import HOUR, xmltv


@pytest.fixture
def guide(tmp_path, monkeypatch):
    """A built guide: a newscast, two games and a show nobody knows."""
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'trial.db'}")
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: None)
    teamindex.set_index({})
    base = int(time.time()) // HOUR * HOUR
    sport = "<category>Sports</category><category>Soccer</category>"
    listings = [("Eyewitness News", "<category>News</category><new/>"),
                ("Premier League", f"<sub-title>Arsenal v Chelsea</sub-title>{sport}"),
                ("Premier League", f"<sub-title>Everton v Fulham</sub-title>{sport}"),
                ("Betfred Super League", f"<sub-title>Leeds v Hull</sub-title>{sport}"),
                ("Some Quiz", "")]
    (tmp_path / "a.xml").write_text(xmltv("a", [
        (base + 2 * i * HOUR, base + 2 * (i + 1) * HOUR, *x) for i, x in enumerate(listings)]))
    with db.session_scope() as s:
        # No lookups online: every rule that asks ESPN is off.
        from app import rulebook
        formats = normalize_formats(None)
        next(t for t in formats["types"] if t["id"] == "sports")["templates"]["title"] = "{league_title}"
        settings_store.set_many(s, {"rules_off": sorted(rulebook.ESPN), "formats": formats})
        src = Source(name="A", kind="file", location=str(tmp_path / "a.xml"), priority=1)
        ch = OutputChannel(dispatcharr_id=1, name="One", number=1, selected=True)
        s.add_all([src, ch])
        s.flush()
        s.add(ChannelMapping(channel_id=ch.id, source_id=src.id, xmltv_id="a", rank=0))
        sid = src.id
    monkeypatch.setattr(pipeline, "NoteFinder", lambda: None)
    assert refresh_source(sid) and pipeline.build()
    yield
    sports.set_added_leagues(())
    espn.set_own_names({})


def everything() -> dict:
    """All that's saved: every table, and the files in the data folder."""
    with db.session_scope() as s:
        tables = {t: [tuple(r) for r in s.execute(text(f"select * from {t}"))]
                  for (t,) in s.execute(text("select name from sqlite_master where type='table'")).all()}
    files = {p: p.read_bytes() for p in config.DATA_DIR.rglob("*") if p.is_file() and p.suffix in (".xml", ".json", ".gz")}
    return {"tables": tables, "files": files}


def shown() -> list[dict]:
    with db.session_scope() as s:
        return [p.data["_out"] for p in s.scalars(select(OutputProgramme).order_by(OutputProgramme.start))]


def test_a_trial_says_what_saving_does_and_saves_nothing(guide):
    before, was = everything(), shown()
    in_use = (sports.show_leagues(), sports._added, espn._own_names, pipeline.inputs())
    with db.session_scope() as s:
        off = settings_store.get(s, "rules_off")
        edits = api.RulesBody(rules_off=[*off, "live_news"], league_names=[{"league": "English Premier League", "name": "Premier League", "sport": False}],
                              added_leagues="Super League = Super League", own_team_names="Leeds = Leeds Rhinos",
                              known_shows="Some Quiz = Series, Game Show")
        got = api.try_out(edits, s)
    assert everything() == before
    assert (sports.show_leagues(), sports._added, espn._own_names, pipeline.inputs()) == in_use
    assert not pipeline.making.locked() and not pipeline.is_running()

    fields = {f["field"]: f for f in got["fields"]}
    assert got["listings"] == 5 and fields["is_live"]["values"][0]["before"] is True
    leagues = fields["title"]["values"][0]
    assert leagues["after"] == "Premier League" and leagues["count"] == 2  # one line for both games
    assert [got["changes"][i]["sub_title"] for i in leagues["at"]] == ["Arsenal v Chelsea", "Everton v Fulham"]
    assert got["changes"][leagues["at"][0]]["channel"] == "One"
    assert "Series" in [v["after"] for v in fields["type"]["values"]]

    # Saving the same and building gives exactly what the trial said.
    with db.session_scope() as s:
        api.save(edits, s)
    pipeline.build()
    now = shown()
    differ = [i for i, (a, b) in enumerate(zip(was, now)) if a != b]
    told = {x["start"]: {c["field"]: c["after"] for c in x["changes"]} for x in got["changes"]}
    assert len(differ) == got["changed"] == len(told)
    for out, changes in zip([now[i] for i in differ], [told[k] for k in sorted(told)]):
        assert all(out.get(f) == v for f, v in changes.items() if f != "type")


def test_nothing_changed_and_bad_edits(guide):
    with db.session_scope() as s:
        got = api.try_out(api.RulesBody(), s)
        assert got["changed"] == 0 and got["fields"] == [] and got["listings"] == 5
        with pytest.raises(HTTPException, match="both parts"):
            api.try_out(api.RulesBody(added_leagues="NFL ="), s)


def test_a_failed_trial_puts_things_back(guide, monkeypatch):
    real, calls = pipeline.make, []

    def make(values, *a, **kw):
        calls.append(1)
        if len(calls) == 2:
            pipeline.make_formatter(values)
            raise RuntimeError("no")
        return real(values, *a, **kw)

    monkeypatch.setattr(pipeline, "make", make)
    with db.session_scope() as s:
        values = settings_store.get_all(s)
    with pytest.raises(RuntimeError):
        trial.run(values, {**values, "added_leagues": "X League = X League"})
    assert sports._added == [] and not pipeline.making.locked()


def test_builds_and_trials_take_turns(guide, monkeypatch):
    with db.session_scope() as s:
        values = settings_store.get_all(s)
    done = []
    with pipeline.making:  # a trial is running
        t = threading.Thread(target=lambda: done.append(pipeline.build()))
        t.start()
        time.sleep(0.2)
        assert not done and pipeline.is_running()  # it waits rather than being dropped
        monkeypatch.setattr(trial, "WAIT", 0.05)
        with pytest.raises(trial.Busy):
            trial.run(values, values)
    t.join(20)
    assert done and done[0]


def test_pictures_not_asked_about(guide, monkeypatch):
    asked = []
    monkeypatch.setattr(thumbs, "prefetch", lambda *a: asked.append(a))
    thumbs.set_answers({"epl|": ["ok", time.time()], **{f"epl|{t}": ["ok", time.time()] for t in
                                                        ("Arsenal", "Chelsea", "Everton", "Fulham")}}, "http://art")
    try:
        with db.session_scope() as s:
            values = {**settings_store.get_all(s), "gamethumbs_base_url": "http://art"}
        got = trial.run(values, {**values, "own_team_names": "Arsenal = Gunners"})
        assert not asked and not any(f["field"] == trial.PICTURE for f in got["fields"])
        calls = []
        monkeypatch.setattr(thumbs, "unknown", lambda keys: calls.append(keys) or set())
        trial.run(values, values)
        first = len(calls) // 2  # the calls of a run
        assert first >= 2
        calls.clear()
        monkeypatch.setattr(thumbs, "unknown", lambda keys: calls.append(keys) or ({"epl|new"} if len(calls) > first else set()))
        got = trial.run(values, values)
        assert got["changed"] == 0 and got["fields"][-1]["field"] == trial.PICTURE
    finally:
        thumbs.set_answers({})
