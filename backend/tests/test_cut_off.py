"""Downloads cut off partway: the last complete copy is kept while it's current; else the partial one
is used. Either way the source counts as failing, so it's retried and can alert."""

import gzip
import time
from datetime import datetime, timezone

import pytest

from app import config, db
from app.models import ChannelMapping, OutputChannel, Source, SourceProgramme
from app.sources import ingest
from app.sources.ingest import Outcome, refresh_source
from app.sources.xmltv_parser import parse_file

HOUR = 3600


def ts(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def guide(titles: dict[str, str], base: int, cut: bool = False) -> str:
    """Channels with one programme each; `cut` stops it partway through the last channel."""
    chans = "".join(f'<channel id="{c}"><display-name>{c}</display-name></channel>' for c in titles)
    progs = "".join(f'<programme start="{ts(base)}" stop="{ts(base + HOUR)}" channel="{c}"><title>{t}</title></programme>'
                    for c, t in titles.items())
    text = f'<?xml version="1.0"?><tv>{chans}{progs}</tv>\n'
    return text[: text.rindex("<programme") + 60] if cut else text


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SOURCES_DIR", tmp_path / "sources")
    config.SOURCES_DIR.mkdir()
    db.init_engine(f"sqlite:///{tmp_path / 'cut.db'}")
    path = tmp_path / "guide.xml"
    with db.session_scope() as s:
        src = Source(name="Guru", kind="file", location=str(path), stale_after_hours=48)
        s.add(src)
        s.flush()
        for i, cid in enumerate(("a", "b")):
            ch = OutputChannel(dispatcharr_id=i + 1, name=cid, selected=True)
            s.add(ch)
            s.flush()
            s.add(ChannelMapping(channel_id=ch.id, source_id=src.id, xmltv_id=cid))
        sid = src.id
    return sid, path, int(time.time()) // HOUR * HOUR


def state(sid):
    with db.session_scope() as s:
        src = s.get(Source, sid)
        titles = sorted(p.data["title"] for p in s.query(SourceProgramme).filter(SourceProgramme.source_id == sid))
        return src.status, src.last_error, src.failing_since, (src.fetch_state or {}).get("complete"), titles


def test_the_parser_sees_a_cut_off_file(tmp_path):
    base = int(time.time())
    whole, cut = tmp_path / "whole.xml", tmp_path / "cut.xml"
    whole.write_text(guide({"a": "News", "b": "Film"}, base))
    cut.write_text(guide({"a": "News", "b": "Film"}, base, cut=True))
    assert parse_file(whole, None, lambda *a: None).complete
    r = parse_file(cut, None, lambda *a: None)
    assert not r.complete and len(r.channels) == 2 and r.scheduled == {"a"}


def test_a_current_complete_copy_is_kept(source):
    sid, path, base = source
    path.write_text(guide({"a": "News", "b": "Film"}, base))
    assert refresh_source(sid) is Outcome.LOADED
    assert state(sid) == ("ok", None, None, True, ["Film", "News"])

    path.write_text(guide({"a": "Later news", "b": "Later film"}, base, cut=True))
    assert refresh_source(sid) is Outcome.FAILED
    status, error, failing, complete, titles = state(sid)
    assert status == "error" and failing and complete
    assert "cut off" in error and "1 of 2 channels" in error and "last complete copy" in error
    assert titles == ["Film", "News"]  # still the complete copy
    assert "Film" in ingest.cached_path(sid).read_text()


def test_an_outdated_complete_copy_gives_way(source):
    sid, path, base = source
    path.write_text(guide({"a": "News", "b": "Film"}, base))
    refresh_source(sid)
    with db.session_scope() as s:  # the complete copy is 3 days old: past its 48 hours
        src = s.get(Source, sid)
        src.fetch_state = {**src.fetch_state, "complete_at": int(time.time()) - 72 * HOUR}

    path.write_text(guide({"a": "Later news", "b": "Later film"}, base, cut=True))
    assert refresh_source(sid) is Outcome.LOADED
    status, error, failing, complete, titles = state(sid)
    assert status == "error" and failing and complete is False and "Using what arrived" in error
    assert titles == ["Later news"]

    # The same cut-off copy again isn't "unchanged": it's read again and still says so.
    assert refresh_source(sid) is Outcome.LOADED and state(sid)[0] == "error"

    path.write_text(guide({"a": "News 3", "b": "Film 3"}, base))  # a complete download clears it
    assert refresh_source(sid) is Outcome.LOADED
    assert state(sid) == ("ok", None, None, True, ["Film 3", "News 3"])


def test_with_no_complete_copy_the_partial_one_is_used(source):
    sid, path, base = source
    path.write_text(guide({"a": "News", "b": "Film"}, base, cut=True))
    assert refresh_source(sid) is Outcome.LOADED
    status, error, failing, complete, titles = state(sid)
    assert (status, complete, titles) == ("error", False, ["News"]) and failing


def test_a_cut_off_gzip_file_keeps_the_last_copy(source):
    sid, path, base = source
    path.write_text(guide({"a": "News", "b": "Film"}, base))
    refresh_source(sid)
    data = gzip.compress(guide({"a": "Later news", "b": "Later film"}, base).encode())
    path.write_bytes(data[: len(data) // 2])
    assert refresh_source(sid) is Outcome.FAILED
    status, error, _, _, titles = state(sid)
    assert status == "error" and "cut off" in error and titles == ["Film", "News"]


def test_a_used_cut_off_copy_is_tried_again(source, monkeypatch):
    from app import alerts, scheduler

    sid, path, base = source
    jobs = {}
    fake = type("Fake", (), {"get_job": lambda self, j: jobs.get(j), "remove_job": lambda self, j: jobs.pop(j, None),
                             "add_job": lambda self, fn, args=None, id=None, **kw: jobs.__setitem__(id, args)})()
    monkeypatch.setattr(scheduler, "scheduler", fake)
    monkeypatch.setattr(alerts, "check", lambda ids: [])
    path.write_text(guide({"a": "News", "b": "Film"}, base, cut=True))
    scheduler._after_download(sid, refresh_source(sid))  # loaded, but cut off
    assert jobs == {f"retry-source-{sid}": [sid]}
    path.write_text(guide({"a": "News", "b": "Film"}, base))
    scheduler._after_download(sid, refresh_source(sid))
    assert jobs == {}
