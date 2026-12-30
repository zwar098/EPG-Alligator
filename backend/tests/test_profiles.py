"""Dispatcharr channel profiles: read at the channel sync, and the Guide page's filter."""

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.dispatcharr import sync
from app.dispatcharr.client import DispatcharrError
from app.models import OutputChannel


class FakeClient:
    profiles = [{"id": 2, "name": "Testing", "channels": [1]}, {"id": 4, "name": "Default", "channels": [1, 2]}]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def list_channels(self):
        return [{"id": 1, "name": "TSN 1", "channel_number": 1, "channel_group_id": 10, "logo_id": 55, "effective_logo_id": 56},
                {"id": 2, "name": "TSN 2", "channel_number": 2, "channel_group_id": 10},
                {"id": 3, "name": "TSN 3", "channel_number": 3, "channel_group_id": 20}]

    def list_groups(self):
        return {10: "CA Sports", 20: "Local Channels"}

    def list_profiles(self):
        if self.profiles is None:
            raise DispatcharrError("404")
        return self.profiles


@pytest.fixture
def synced(monkeypatch, tmp_path):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'profiles.db'}")
    fake = FakeClient()
    monkeypatch.setattr(sync.DispatcharrClient, "from_settings", classmethod(lambda cls, values: fake))
    monkeypatch.setattr(sync.dispatcharr_sources, "refresh", lambda *a: None)
    sync.sync_channels()
    with db.session_scope() as s:
        for c in s.query(OutputChannel):
            c.selected = True
    return fake


def profiles_of():
    with db.session_scope() as s:
        return {c.name: c.profiles for c in s.query(OutputChannel)}


def test_profiles_are_read_at_the_sync(synced):
    assert profiles_of() == {"TSN 1": ["Testing", "Default"], "TSN 2": ["Default"], "TSN 3": []}
    synced.profiles = None  # an older Dispatcharr without profiles: what was read stays
    sync.sync_channels()
    assert profiles_of()["TSN 1"] == ["Testing", "Default"]


def test_dispatcharrs_own_logo_is_noted(synced):
    with db.session_scope() as s:  # its effective one (a profile's override wins), to show beside ours
        assert {c.name: c.dispatcharr_logo_id for c in s.query(OutputChannel)} == {"TSN 1": 56, "TSN 2": None, "TSN 3": None}


def test_the_guide_filters_by_profile(synced):
    from app.main import app

    client = TestClient(app)
    assert client.get("/api/channels/profiles").json() == ["Default", "Testing"]
    names = lambda **p: [c["name"] for c in client.get("/api/guide", params=p).json()["channels"]]  # noqa: E731
    assert names() == ["TSN 1", "TSN 2", "TSN 3"]
    assert names(profile="Testing") == ["TSN 1"]
    assert names(profile="Default") == ["TSN 1", "TSN 2"]


def test_groups_follow_the_profile(synced):
    from app.main import app

    client = TestClient(app)
    groups = lambda **p: client.get("/api/channels/groups", params=p).json()  # noqa: E731
    assert groups() == ["CA Sports", "Local Channels"]
    assert groups(profile="Default") == ["CA Sports"]  # TSN 3, the only local channel, isn't in it


def test_the_channel_list_filters_by_profile_and_source(synced):
    from app.main import app
    from app.models import ChannelMapping, Source

    with db.session_scope() as s:
        guru, ganja = Source(name="Guru", kind="file", location="/g"), Source(name="Ganja", kind="file", location="/j")
        s.add_all([guru, ganja])
        s.flush()
        by_name = {c.name: c for c in s.query(OutputChannel)}
        s.add(ChannelMapping(channel_id=by_name["TSN 1"].id, source_id=ganja.id, xmltv_id="tsn1", rank=0))
        s.add(ChannelMapping(channel_id=by_name["TSN 1"].id, source_id=guru.id, xmltv_id="TSN1", rank=1))
        s.add(ChannelMapping(channel_id=by_name["TSN 2"].id, source_id=ganja.id, xmltv_id="tsn2", rank=0))
        guru_id, ganja_id = guru.id, ganja.id

    client = TestClient(app)
    names = lambda **p: [c["name"] for c in client.get("/api/channels", params=p).json()]  # noqa: E731
    assert names() == ["TSN 1", "TSN 2", "TSN 3"]  # all sources: with a source or not
    assert names(source=guru_id) == ["TSN 1"]  # a backup source counts too
    assert names(source=ganja_id) == ["TSN 1", "TSN 2"]
    assert names(source="none") == ["TSN 3"]
    assert names(profile="Default") == ["TSN 1", "TSN 2"]
    assert names(profile="Default", source="none") == []
    assert names(profile="Testing", source=ganja_id) == ["TSN 1"]
    assert client.get("/api/channels", params={"source": "guru"}).status_code == 400


def test_a_channel_made_again_keeps_its_setup(synced, monkeypatch):
    """Deleted in Dispatcharr and made again there: a new id, the same name."""
    with db.session_scope() as s:
        was = {c.name: c.id for c in s.query(OutputChannel)}
    now = [{"id": 1, "name": "TSN 1", "channel_number": 1}, {"id": 9, "name": "tsn  2", "channel_number": 7},
           {"id": 10, "name": "TSN 5", "channel_number": 5}]
    monkeypatch.setattr(synced, "list_channels", lambda: now)
    assert sync.sync_channels() == {"added": 1, "updated": 2, "removed": 1, "total": 3}
    with db.session_scope() as s:
        got = {c.dispatcharr_id: (c.id, c.selected, c.present) for c in s.query(OutputChannel)}
    assert got[9] == (was["TSN 2"], True, True) and 2 not in got
    assert got[10][1] is False and got[3] == (was["TSN 3"], True, False)
    now.append({"id": 11, "name": "TSN 3", "channel_number": 3})  # one gone since an earlier sync
    now.append({"id": 12, "name": "TSN 3", "channel_number": 30})  # and a second of that name: the number tells
    sync.sync_channels()
    with db.session_scope() as s:
        got = {c.dispatcharr_id: (c.id, c.selected) for c in s.query(OutputChannel)}
    assert got[11] == (was["TSN 3"], True) and got[12][1] is False
