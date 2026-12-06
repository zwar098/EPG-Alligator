"""auto_map against the database: retries, priority order and hand-made mappings."""

import sqlite3

from sqlalchemy import select

from app import db
from app.automap import auto_map
from app.models import ChannelMapping, OutputChannel, Source, SourceChannel


def test_missing_columns_are_added(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE output_channels (id INTEGER PRIMARY KEY, dispatcharr_id INTEGER UNIQUE, uuid VARCHAR, "
                "name VARCHAR, number FLOAT, group_name VARCHAR, tvg_id VARCHAR, epg_data_id INTEGER, "
                "selected BOOLEAN, present BOOLEAN)")
    con.execute("INSERT INTO output_channels (dispatcharr_id, name, selected, present) VALUES (1, 'ESPN', 1, 1)")
    con.commit()
    con.close()
    db.init_engine(f"sqlite:///{path}")
    with db.session_scope() as s:
        ch = s.scalar(select(OutputChannel))
        assert ch.mapping_edited is False and ch.epg_hint is None


def test_retry_fills_gaps_in_priority_order(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'a.db'}")
    with db.session_scope() as s:
        s.add_all([Source(id=1, name="Teamarr", kind="url", location="t", priority=10),
                   Source(id=2, name="Big", kind="url", location="b", priority=20)])
        s.add(SourceChannel(source_id=2, xmltv_id="BostonBruins.nhl", names=["Boston Bruins"]))
        s.add(OutputChannel(id=1, dispatcharr_id=1, name="Boston Bruins", tvg_id="BostonBruins.nhl", selected=True))
        s.add(OutputChannel(id=2, dispatcharr_id=2, name="Bruins (mine)", selected=True, mapping_edited=True))
    with db.session_scope() as s:
        assert auto_map(s, 88)["created"] == 1
    # Game day: Teamarr now lists the team.
    with db.session_scope() as s:
        s.add(SourceChannel(source_id=1, xmltv_id="BostonBruins.nhl", names=["Boston Bruins"]))
    with db.session_scope() as s:
        assert auto_map(s, 88, source_ids=[1], include_edited=False)["created"] == 1
    with db.session_scope() as s:
        maps = s.scalars(select(ChannelMapping).where(ChannelMapping.channel_id == 1).order_by(ChannelMapping.rank)).all()
        assert [m.source_id for m in maps] == [1, 2]
        assert not s.scalars(select(ChannelMapping).where(ChannelMapping.channel_id == 2)).all()


def _order(s, channel_id):
    return [m.source_id for m in s.scalars(select(ChannelMapping).where(ChannelMapping.channel_id == channel_id)
                                           .order_by(ChannelMapping.rank))]


def _two_sources_two_channels(tmp_path):
    """UK (id 1) and Ganja (id 2), mapped while Ganja ranked first; channel 2 was ordered by hand."""
    db.init_engine(f"sqlite:///{tmp_path / 'order.db'}")
    with db.session_scope() as s:
        s.add_all([Source(id=1, name="UK", kind="url", location="u", priority=20),
                   Source(id=2, name="Ganja", kind="url", location="g", priority=10)])
        for cid, edited in ((1, False), (2, True)):
            s.add(OutputChannel(id=cid, dispatcharr_id=cid, name=f"TNT Sports {cid}", selected=True, mapping_edited=edited))
            s.add(ChannelMapping(channel_id=cid, source_id=2, xmltv_id=f"g{cid}", rank=0))
            s.add(ChannelMapping(channel_id=cid, source_id=1, xmltv_id=f"u{cid}", rank=1))


def test_reordering_sources_reorders_untouched_channels(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config, scheduler
    from app.main import app

    config.ensure_dirs()
    _two_sources_two_channels(tmp_path)
    builds = []
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: builds.append(kw))
    r = TestClient(app).post("/api/sources/reorder", json={"ids": [1, 2]})
    assert r.json() == {"ok": True, "reordered": 1} and len(builds) == 1
    with db.session_scope() as s:
        assert _order(s, 1) == [1, 2]  # UK now first
        assert _order(s, 2) == [2, 1]  # ordered by hand: kept


def test_auto_map_puts_untouched_channels_back_in_order(tmp_path):
    _two_sources_two_channels(tmp_path)
    with db.session_scope() as s:  # UK moved up, but the mappings weren't re-sorted (as before this fix)
        s.get(Source, 1).priority = 5
    with db.session_scope() as s:
        assert auto_map(s, 88, only_unmapped=True) == {"created": 0, "reordered": 1}
    with db.session_scope() as s:
        assert _order(s, 1) == [1, 2] and _order(s, 2) == [2, 1]
    with db.session_scope() as s:  # nothing left to do
        assert auto_map(s, 88, only_unmapped=True) == {"created": 0, "reordered": 0}


def test_back_to_automatic(tmp_path, monkeypatch):
    """A channel mapped by hand shows as manual, can be listed alone, and can be handed back."""
    from fastapi.testclient import TestClient

    from app import config, scheduler
    from app.main import app

    config.ensure_dirs()
    _two_sources_two_channels(tmp_path)
    with db.session_scope() as s:  # UK now ranks first; Ganja has a third channel to find
        s.get(Source, 1).priority, s.get(Source, 2).priority = 5, 10
        s.add(Source(id=3, name="Other", kind="url", location="o", priority=30))
        s.add(SourceChannel(source_id=3, xmltv_id="tnt2.uk", names=["TNT Sports 2"]))
    monkeypatch.setattr(scheduler, "request_reload", lambda: None)
    client = TestClient(app)
    listing = {c["id"]: c for c in client.get("/api/channels").json()}
    assert not listing[1]["manual"] and listing[2]["manual"]
    assert [c["id"] for c in client.get("/api/channels", params={"manual": True}).json()] == [2]
    assert [c["id"] for c in client.get("/api/channels", params={"manual": False}).json()] == [1]

    assert client.post("/api/channels/2/automatic").json() == {"ok": True, "created": 1}
    with db.session_scope() as s:
        assert s.get(OutputChannel, 2).mapping_edited is False
        assert _order(s, 2) == [1, 2, 3]  # kept, gap filled, in source order
    assert client.post("/api/channels/99/automatic").status_code == 404
    # Saving the editor marks it as manual again.
    client.put("/api/channels/2/mappings", json={"mappings": [{"source_id": 2, "xmltv_id": "g2"}]})
    assert client.get("/api/channels", params={"manual": True}).json()[0]["id"] == 2
