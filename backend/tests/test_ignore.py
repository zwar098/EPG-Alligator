"""Leaving Teamarr's channels out."""

from sqlalchemy import select

from app import db, settings_store
from app.automap import auto_map
from app.ignore import CREATED_BY_TEAMARR, GUIDE_FROM_TEAMARR, apply_ignore_rules, ignore_reason
from app.models import ChannelMapping, OutputChannel, Source, SourceChannel

EVENT = dict(name="NHL | FLA @ TOR", tvg_id="teamarr-event-401892843",
             epg_hint={"tvg_id": "teamarr-event-401892843", "source_name": "Teamarr"})
TEAM = dict(name="Boston Bruins", tvg_id=None, epg_hint={"tvg_id": "BostonBruins.nhl", "source_name": "Teamarr"})
PLAIN = dict(name="ESPN", tvg_id="espn.us", epg_hint={"tvg_id": "espn.us", "source_name": "EPGenius"})


def test_reasons_follow_the_settings():
    on, both, off = ({"ignore_teamarr_created": True}, {"ignore_teamarr_created": True, "ignore_teamarr_guides": True}, {})
    assert ignore_reason(OutputChannel(**EVENT), on) == CREATED_BY_TEAMARR
    assert ignore_reason(OutputChannel(**TEAM), on) is None
    assert ignore_reason(OutputChannel(**TEAM), both) == GUIDE_FROM_TEAMARR
    assert ignore_reason(OutputChannel(**PLAIN), both) is None
    assert ignore_reason(OutputChannel(**EVENT), off) is None


def test_ignored_channels_are_not_mapped(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'i.db'}")
    with db.session_scope() as s:
        s.add(Source(id=1, name="Teamarr", kind="url", location="t", priority=10))
        s.add(SourceChannel(source_id=1, xmltv_id="teamarr-event-401892843", names=["NHL | FLA @ TOR"]))
        s.add(OutputChannel(id=1, dispatcharr_id=1, selected=True, **EVENT))
    with db.session_scope() as s:
        assert apply_ignore_rules(s) == 1  # on by default
        assert auto_map(s, 88)["created"] == 0
    with db.session_scope() as s:
        settings_store.set_many(s, {"ignore_teamarr_created": False})
        apply_ignore_rules(s)
        assert s.scalar(select(OutputChannel)).ignored is None
        assert auto_map(s, 88)["created"] == 1
        assert s.scalar(select(ChannelMapping)).xmltv_id == "teamarr-event-401892843"
