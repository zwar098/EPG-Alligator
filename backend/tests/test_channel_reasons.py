"""The Channels page's reasons: why a source was matched or not, and why a logo was picked."""

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import automap, db, logos, scheduler, settings_store
from app.api import channels as api
from app.api.system import check_settings
from app.automap import explain, match_channel
from app.logos import Resolved, why_not
from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source, SourceChannel

from .test_automap import _sources, sc


def told(ch, *chans, threshold=88):
    srcs, idx = _sources((1, "u", list(chans)))
    x = explain(ch, srcs, idx, threshold)[1]
    found = match_channel(ch, srcs, idx, threshold).get(1)
    assert x["hit"] is found  # what it says is what auto-mapping does
    return x["text"], [c.xmltv_id for c in x["candidates"]]


def test_why_it_matched():
    hint = {"tvg_id": "MLBNetwork.us", "name": "MLB Network", "source_url": "u"}
    assert told(OutputChannel(name="MLB", epg_hint=hint), sc("mlbnetwork.us", "MLB"))[0] == \
        "The guide entry Dispatcharr had for this channel, from this same source"
    assert told(OutputChannel(name="MLB", epg_hint={**hint, "source_url": "x"}), sc("mlbnetwork.us", "MLB"))[0] == \
        "Same id as the guide entry Dispatcharr had"
    assert told(OutputChannel(name="x", tvg_id="ESPN.us"), sc("espn.us", "ESPN"))[0] == "Same id as the channel's tvg-id in Dispatcharr"
    assert told(OutputChannel(name="ABC - San Francisco, CA (KGO)"), sc("KGO(ABC)(KGO).us", "a"))[0] == "Its id names the station, “KGO”"
    assert told(OutputChannel(name="x", tvg_id="mlbnetwork.us"), sc("MLBNetwork(MLBN).us", "a"))[0] == \
        "Its id starts with the channel's name, “MLBNetwork”"
    assert told(OutputChannel(name="FOX - Boston, MA (WFXT)"), sc("11456", "Fox 25 WFXT Boston"))[0] == "Its name has the call sign WFXT"
    assert told(OutputChannel(name="TNT Sports 4"), sc("tnt4", "TNT Sports 4"))[0] == "Matched by name, 100% alike"


def test_why_it_didnt():
    assert told(OutputChannel(name="ESPN")) == ("This source has no channels yet", [])
    assert told(OutputChannel(name="ESPN"), sc("cooking", "Cooking")) == ("Nothing like it in this source", [])
    text, near = told(OutputChannel(name="USA Network", tvg_id="usa.us"), sc("USANetwork(USA).ca", "USA Network"))
    assert text == "Another country's channel: its id ends in .ca, and this channel's are .us" and near == ["USANetwork(USA).ca"]
    text, near = told(OutputChannel(name="Fox Sports 1"), sc("fs2", "Fox Sports 2"))
    assert text == "The closest, “Fox Sports 2”, has a different number" and near == ["fs2"]
    text, near = told(OutputChannel(name="Discovery Science"), sc("d", "Discovery Life"))
    assert "% alike, and 88% is needed" in text and near == ["d"]
    text, near = told(OutputChannel(name="ABC"), sc("1", "ABC"), sc("2", "ABC"))
    assert text == "Couldn't choose between these, so it left them" and near == ["1", "2"]


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    db.init_engine(f"sqlite:///{tmp_path / 'why.db'}")
    monkeypatch.setattr(scheduler, "request_reload", lambda *a, **k: None)
    with db.session_scope() as s:
        s.add_all([Source(id=n, name=f"S{n}", kind="url", location=f"u{n}", priority=n, enabled=n != 4) for n in range(1, 5)])
        s.add_all([
            SourceChannel(source_id=1, xmltv_id="golf", names=["Golf Channel"]),
            SourceChannel(source_id=2, xmltv_id="golfe", names=["Golfe Channel"]),
            SourceChannel(source_id=3, xmltv_id="other", names=["Cooking"])])
        s.add(OutputChannel(id=1, dispatcharr_id=1, name="Golf Channel", selected=True))
        s.flush()
        s.add_all([ChannelMapping(channel_id=1, source_id=1, xmltv_id="golf", rank=0, auto=True),
                   ChannelMapping(channel_id=1, source_id=3, xmltv_id="other", rank=1, auto=False),
                   ChannelMapping(channel_id=1, source_id=4, xmltv_id="off", rank=2, auto=True)])
        s.add(OutputProgramme(channel_id=1, start=1, stop=2, data={"title": "x", "_steps": [
            {"r": "left_out", "x": {"source": 3, "agree": 12}}]}))
    yield


def test_the_page_says_it_for_a_channel(app_db):
    with db.session_scope() as s:
        got = {x["source_id"]: x for x in api.why(1, s)}
        assert got[1]["text"] == "Matched by name, 100% alike" and got[1]["xmltv_id"] == "golf" and got[1]["build"] is None
        # "golf" and "golfe": 89% alike, enough for it to be added next time.
        assert got[2]["xmltv_id"] is None and got[2]["text"].endswith("Auto-mapping would add it")
        assert [c["xmltv_id"] for c in got[2]["candidates"]] == ["golfe"]
        assert got[3]["text"] == "Your choice. Auto-mapping wouldn't match this source" and "only 12%" in got[3]["build"]
        assert got[4]["text"] == "This source is switched off"
        s.scalars(select(ChannelMapping).where(ChannelMapping.source_id == 1)).one().xmltv_id = "old"
        s.flush()
        s.expire_all()
        assert api.why(1, s)[0]["text"] == "Matched earlier. Auto-mapping would pick golf today"
        with pytest.raises(HTTPException):
            api.why(99, s)


def test_preview_says_what_auto_mapping_does(app_db):
    with db.session_scope() as s:
        s.add(SourceChannel(source_id=3, xmltv_id="x", names=["x"]))
        same = automap.preview(s, 88, 88)
        assert (same["names"], same["lowest"], len(same["added"]), same["lost"]) == (1, 100, 1, [])
        assert same["added"][0]["xmltv_id"] == "golfe" and same["added"][0]["source"] == "S2"
        assert automap.preview(s, 95, 88)["added"] == []
        assert s.scalars(select(ChannelMapping)).all().__len__() == 3  # nothing was mapped
        assert automap.auto_map(s, 88)["created"] == 1  # as it said
        after = automap.preview(s, 95, 88)
        assert after["names"] == 2 and [x["xmltv_id"] for x in after["lost"]] == ["golfe"]


@pytest.mark.parametrize("bad", [49, 101, 88.5, "88", True, None])
def test_the_threshold_is_checked(bad):
    with pytest.raises(HTTPException):
        check_settings({"auto_map_threshold": bad})
    assert check_settings({"auto_map_threshold": 90})["auto_map_threshold"] == 90


def test_why_a_logo(monkeypatch):
    checks = {"dark": {"ok": True, "dark": True}, "gone": {"ok": False, "dark": None}}
    monkeypatch.setattr(logos, "check_info", checks.get)
    auto = Resolved("b", "auto", ranked=("dark", "b", "c"))
    assert why_not("b", auto) == "Automatic uses this: the best-ranked logo that's easy to see"
    assert why_not("c", auto) == "Not used: ranked lower"
    assert why_not("dark", auto) is None and why_not("gone", auto) is None  # its check says so on the tile
    assert why_not("b", Resolved("b", "auto", ranked=("b", "c"))) == "Automatic uses this: the best-ranked logo"
    assert why_not("dark", Resolved("dark", "auto", ranked=("dark",))) == "Automatic uses this: no other is easier to see"
    assert why_not("z", auto, on=False) == "Not used: its source is off"
    assert why_not("z", auto, iptv=True) == "Not used: its sources have a logo"
    assert why_not("own", Resolved("own", "auto", via="station")) == "Automatic uses this: the station's own"
    assert why_not("z", Resolved(None, "missing"), iptv=True, fill=False) == "Not used: “Use iptv-org for missing logos” is off"
    assert why_not("z", auto) == "Not used: a newer version is"
