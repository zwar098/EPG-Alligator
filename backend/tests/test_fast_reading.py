"""Reading sources quickly: the byte scanner agrees with lxml on awkward files, a new source's
channels are mapped before its programmes are read (one read, not two), and reloads after
channel changes only read the sources that need it."""

import time
from datetime import datetime, timezone

import pytest

from app import config, db
from app.models import ChannelMapping, OutputChannel, Source, SourceChannel, SourceProgramme
from app.sources import ingest, xmltv_parser
from app.sources.ingest import Outcome, refresh_source, reload_needed
from app.sources.xmltv_parser import parse_file

HOUR = 3600


def ts(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def read(path, wanted, **kw):
    kept = []
    r = parse_file(path, wanted, lambda c, s, e, d: kept.append((c, s, e, d.get("title"))), **kw)
    return r, kept


def both_ways(path, wanted, monkeypatch, **kw):
    """The byte scanner's reading and lxml's, which must agree."""
    fast = read(path, wanted, **kw)
    with monkeypatch.context() as m:
        m.setattr(xmltv_parser, "_is_utf8", lambda head: False)
        slow = read(path, wanted, **kw)
    return fast, slow


AWKWARD = """<?xml version="1.0" encoding="UTF-8"?>
<!-- a comment -->
<tv generator-info-name="x">
  <channel id="A&amp;E.us"><display-name>A&amp;E</display-name></channel>
  <channel id='single.us'><display-name>Single</display-name></channel>
  <channel id="bare.us"/>
  <programme start="20261203180000 +0000" stop="20261203190000 +0000" channel="A&amp;E.us"><title>Storage Wars</title></programme>
  <programme channel='single.us'   start='20261203180000 +0000'
      stop='20261203190000 +0000'><title>Quoted</title></programme>
  <programme start="20261203190000 +0000" channel="bare.us"><title>No stop</title></programme>
  <programme start="20261203200000 +0000" stop="20261203210000 +0000" channel="other.us"><title>Other</title></programme>
  <programme start="20261203210000 +0000" stop="20261203220000 +0000" channel="single.us"/>
</tv>
"""


def test_awkward_files_read_the_same_both_ways(tmp_path, monkeypatch):
    f = tmp_path / "a.xml"
    f.write_text(AWKWARD, encoding="utf-8")
    wanted = {"A&E.us", "single.us", "bare.us"}
    (fast, fast_kept), (slow, slow_kept) = both_ways(f, wanted, monkeypatch)
    assert [c.xmltv_id for c in fast.channels] == ["A&E.us", "single.us", "bare.us"]
    assert fast.channels[0].names == ["A&E"]
    assert fast.scheduled == {"A&E.us", "single.us", "bare.us", "other.us"} and fast.programmes == 5
    titles = sorted(t for *_, t in fast_kept if t)
    assert titles == ["No stop", "Quoted", "Storage Wars"] and fast.kept == 4  # and the self-closed one
    assert (fast.channels, fast.scheduled, fast.programmes, fast.kept, fast.data_start, fast.data_end, fast.complete) == \
        (slow.channels, slow.scheduled, slow.programmes, slow.kept, slow.data_start, slow.data_end, slow.complete)
    assert sorted(fast_kept, key=str) == sorted(slow_kept, key=str)


def test_small_chunks_read_the_same(tmp_path, monkeypatch):
    """Elements cut across the scanner's chunks are put back together."""
    f = tmp_path / "a.xml"
    f.write_text(AWKWARD, encoding="utf-8")
    whole = read(f, {"A&E.us", "single.us"})
    monkeypatch.setattr(xmltv_parser, "CHUNK", 37)
    pieces = read(f, {"A&E.us", "single.us"})
    assert whole[0] == pieces[0] and whole[1] == pieces[1]


def test_other_encodings_go_through_lxml(tmp_path):
    f = tmp_path / "latin.xml"
    f.write_bytes('<?xml version="1.0" encoding="ISO-8859-1"?><tv><channel id="c"><display-name>Télé</display-name>'
                  '</channel><programme start="20261203180000 +0000" stop="20261203190000 +0000" channel="c">'
                  '<title>Café</title></programme></tv>'.encode("latin-1"))
    r, kept = read(f, {"c"})
    assert r.channels[0].names == ["Télé"] and kept[0][3] == "Café"


def test_channel_list_is_handed_over_before_programmes(tmp_path):
    f = tmp_path / "a.xml"
    f.write_text(AWKWARD, encoding="utf-8")
    seen = []

    def on_channels(channels):
        seen.append([c.xmltv_id for c in channels])
        return {"bare.us"}  # mapped just now

    r, kept = read(f, set(), on_channels=on_channels)
    assert seen == [["A&E.us", "single.us", "bare.us"]] and not r.late_channels
    assert [t for *_, t in kept] == ["No stop"]


def test_channels_after_programmes_are_late(tmp_path):
    f = tmp_path / "late.xml"
    f.write_text('<tv><channel id="a"/><programme start="20261203180000" channel="a"><title>A</title></programme>'
                 '<channel id="b"/></tv>')
    r, _ = read(f, set(), on_channels=lambda channels: None)
    assert r.late_channels and [c.xmltv_id for c in r.channels] == ["a", "b"]
    assert not read(f, set())[0].late_channels  # nobody asked for the list


# ------------------------------------------------------------------ loading


def guide(channels_first: bool, base: int) -> str:
    chans = "".join(f'<channel id="{c}"><display-name>{c}</display-name></channel>' for c in "abc")
    progs = "".join(f'<programme start="{ts(base)}" stop="{ts(base + HOUR)}" channel="{c}"><title>{c.upper()}</title>'
                    "</programme>" for c in "abc")
    return f"<tv>{chans + progs if channels_first else progs + chans}</tv>\n"


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SOURCES_DIR", tmp_path / "sources")
    config.SOURCES_DIR.mkdir()
    db.init_engine(f"sqlite:///{tmp_path / 'fast.db'}")
    path = tmp_path / "guide.xml"
    with db.session_scope() as s:
        src = Source(name="Guru", kind="file", location=str(path))
        s.add(src)
        s.flush()
        chans = {}
        for i, cid in enumerate("abc"):
            ch = OutputChannel(dispatcharr_id=i + 1, name=cid, selected=True)
            s.add(ch)
            s.flush()
            chans[cid] = ch.id
        s.add(ChannelMapping(channel_id=chans["a"], source_id=src.id, xmltv_id="a"))
        sid = src.id
    reads = []
    real = ingest.parse_file
    monkeypatch.setattr(ingest, "parse_file", lambda *a, **kw: (reads.append(a[0]), real(*a, **kw))[1])
    return sid, path, chans, reads, int(time.time()) // HOUR * HOUR


def titles(sid):
    with db.session_scope() as s:
        return sorted(p.data["title"] for p in s.query(SourceProgramme).filter(SourceProgramme.source_id == sid))


def mapper(sid, chans, cid):
    """A stand-in for auto-mapping that maps channel `cid` once, when the source has it."""
    def map_channels():
        with db.session_scope() as s:
            if not s.query(SourceChannel).filter_by(source_id=sid, xmltv_id=cid).count():
                return 0
            if s.query(ChannelMapping).filter_by(source_id=sid, xmltv_id=cid).count():
                return 0
            s.add(ChannelMapping(channel_id=chans[cid], source_id=sid, xmltv_id=cid))
            return 1
    return map_channels


def test_new_channels_are_mapped_and_kept_in_one_read(source):
    sid, path, chans, reads, base = source
    path.write_text(guide(True, base))
    assert refresh_source(sid, map_channels=mapper(sid, chans, "b")) is Outcome.LOADED
    assert titles(sid) == ["A", "B"] and len(reads) == 1


def test_channels_listed_last_are_read_again(source, monkeypatch):
    sid, path, chans, reads, base = source
    monkeypatch.setattr(xmltv_parser, "CHUNK", 64)  # channels in a later chunk than the programmes
    path.write_text(guide(False, base))
    assert refresh_source(sid, map_channels=mapper(sid, chans, "b")) is Outcome.LOADED
    assert titles(sid) == ["A", "B"] and len(reads) == 2


def test_reloads_read_only_for_gained_channels(source):
    sid, path, chans, reads, base = source
    path.write_text(guide(True, base))
    assert refresh_source(sid, map_channels=mapper(sid, chans, "b")) is Outcome.LOADED
    assert titles(sid) == ["A", "B"]

    with db.session_scope() as s:  # b is deselected: its programmes go without a read
        s.get(OutputChannel, chans["b"]).selected = False
    assert not reload_needed(sid) and titles(sid) == ["A"]
    assert not reload_needed(sid)  # nothing changed since

    mapper(sid, chans, "c")()  # c is mapped: the file has to be read for it
    assert reload_needed(sid)
    with db.session_scope() as s:  # a source read before read_for was kept is read again
        src = s.get(Source, sid)
        src.fetch_state = {k: v for k, v in src.fetch_state.items() if k != "read_for"}
    assert reload_needed(sid)


def test_an_unchanged_download_still_reads_for_a_channel_mapped_since(source):
    # The reload a new mapping asks for is skipped while the source is updating: if that update
    # finds the file unchanged, it reads it anyway for the new channel.
    sid, path, chans, reads, base = source
    path.write_text(guide(True, base))
    assert refresh_source(sid) is Outcome.LOADED and titles(sid) == ["A"]
    assert refresh_source(sid) is Outcome.UNCHANGED and len(reads) == 1
    mapper(sid, chans, "b")()
    assert refresh_source(sid) is Outcome.LOADED and titles(sid) == ["A", "B"]
    assert refresh_source(sid) is Outcome.UNCHANGED and len(reads) == 2


def test_reading_keeps_its_unit_after_mapping_channels(source, monkeypatch):
    # Mapping new channels is a stage of its own; "Reading" again must still count in bytes
    # (the activity panel showed "311723209 of 311723209" without it).
    from app import progress
    sid, path, chans, reads, base = source
    monkeypatch.setattr(xmltv_parser, "CHUNK", 64)  # progress after every few elements
    path.write_text(guide(True, base))
    seen = []
    real = progress.update

    def update(*a, **kw):
        real(*a, **kw)
        task = next((t for t in progress.snapshot()["running"] if t["key"] == "refresh"), None)
        if task and task["stage"] == "Reading" and task["done"]:
            seen.append(task["unit"])
    monkeypatch.setattr(progress, "update", update)
    progress.reset()
    with progress.track("refresh", "Updating"):
        assert refresh_source(sid, map_channels=mapper(sid, chans, "b")) is Outcome.LOADED
    assert seen and set(seen) == {"bytes"}


def test_a_cut_off_gzip_still_fails_while_reading_ahead(tmp_path):
    """Unzipping happens on another thread; its errors reach the reader as before."""
    import gzip

    f = tmp_path / "cut.xml.gz"
    whole = gzip.compress(AWKWARD.encode() * 1)
    f.write_bytes(whole[: len(whole) // 2])
    with pytest.raises(EOFError):
        read(f, {"single.us"})
    bad = tmp_path / "bad.xml"
    bad.write_text("<html/>")
    with pytest.raises(ValueError):  # stopping early leaves no thread behind
        read(bad, None)
    import threading
    assert not [t for t in threading.enumerate() if t.name == "xmltv-read-ahead"]


def test_user_agents_carry_a_branch_version():
    """A dev image's version is "dev · 28b0b51"; headers only take ASCII."""
    import httpx

    assert config.header_version("dev · 28b0b51") == "dev-28b0b51"
    assert config.header_version("0.2.0-beta.1") == "0.2.0-beta.1"
    httpx.Request("GET", "http://x", headers={"User-Agent": "epg-alligator/" + config.header_version("dev · 28b0b51")})
    assert ingest.DEFAULT_UA.isascii()
