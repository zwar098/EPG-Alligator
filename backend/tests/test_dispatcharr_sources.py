"""Importing EPG sources from Dispatcharr, and the light link that follows them."""

import pytest
from fastapi.testclient import TestClient

from app import config, db, scheduler, settings_store
from app.dispatcharr import sources as dsources
from app.dispatcharr.client import DispatcharrClient
from app.models import Source

OWN = 37


def dsrc(id, name, url, source_type="xmltv", is_active=True, refresh=24, file=True, entries=100):
    return {"id": id, "name": name, "url": url, "source_type": source_type, "is_active": is_active,
            "refresh_interval": refresh, "status": "success", "epg_data_count": entries,
            "file_path": f"/data/epgs/{id}.xml" if file else None}


DISPATCHARR = [
    dsrc(18, "Teamarr", "http://10.0.0.2:9195/epg.xml", refresh=4),
    dsrc(26, "Ganja - EPGenius", "https://github.com/x/epg/raw/main/guide.xml.gz"),
    dsrc(29, "EPG Guru - US", "https://cdn.epg.guru/us.xml.gz", refresh=0),
    dsrc(30, "Old Guide", "https://old.example/guide.xml", is_active=False),
    dsrc(OWN, "EPG Alligator", "http://10.0.0.60:8080/epg.xml"),
    dsrc(36, "Twitch (managed by Twitcharr)", ""),
    dsrc(40, "Schedules Direct", "", source_type="schedules_direct", file=False),
]


class FakeClient:
    def __init__(self, sources):
        self.sources = sources

    def list_epg_sources(self):
        return self.sources

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


@pytest.fixture
def env(monkeypatch, tmp_path):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'dsources.db'}")
    values = {"dispatcharr_url": "http://dispatcharr:9191", "dispatcharr_api_key": "k", "dispatcharr_epg_source_id": OWN}
    with db.session_scope() as s:
        settings_store.set_many(s, values)
        # Added by hand earlier, with the same URL as Dispatcharr's (but a trailing slash and capitals).
        s.add(Source(name="Teamarr", kind="url", location="HTTP://10.0.0.2:9195/epg.xml/", priority=10))
    fake = FakeClient([dict(d) for d in DISPATCHARR])
    monkeypatch.setattr(DispatcharrClient, "from_settings", classmethod(lambda cls, v: fake))
    jobs = []
    monkeypatch.setattr(scheduler, "run_now", lambda fn, *args, job_id=None: jobs.append((fn.__name__, args)))
    monkeypatch.setattr(scheduler, "reschedule", lambda: None)
    from app.main import app
    return {"client": TestClient(app), "fake": fake, "jobs": jobs, "values": {**settings_store.DEFAULTS, **values}}


def by_id(listing):
    return {x["id"]: x for x in listing}


def test_listing_says_what_can_be_imported(env):
    found = by_id(env["client"].get("/api/sources/dispatcharr").json()["sources"])
    assert found[26]["importable"] and found[29]["importable"] and found[30]["importable"]
    assert found[18]["reason"] == "Already added as Teamarr" and found[18]["source_id"]
    assert found[OWN]["reason"] == "This app's own guide"
    assert found[36]["reason"] == "An uploaded file inside Dispatcharr, which this app can't read"
    assert found[40]["reason"] == "Schedules Direct sources can't be imported, only XMLTV"
    names = [x["name"] for x in env["client"].get("/api/sources/dispatcharr").json()["sources"]]
    assert names[:3] == ["EPG Guru - US", "Ganja - EPGenius", "Old Guide"]  # importable ones first
    # The hand-added Teamarr is now linked, so later URL changes in Dispatcharr are noticed.
    teamarr = next(x for x in env["client"].get("/api/sources").json() if x["name"] == "Teamarr")
    assert teamarr["dispatcharr"] == {"linked": True, "notice": None, "dispatcharr_name": "Teamarr"}


def test_the_apps_own_guide_is_known_by_its_address(env):
    # As a new install finds it: the one auto-assign made before isn't remembered.
    values = {**env["values"], "dispatcharr_epg_source_id": None, "public_base_url": "http://10.0.0.60:8080/"}
    briefs = [dsources._brief(d) for d in DISPATCHARR]
    with db.session_scope() as s:
        found = by_id(dsources.classify(s, briefs, values))
    assert found[OWN]["reason"] == "This app's own guide" and found[26]["importable"]


def test_import_creates_linked_sources_and_starts_downloading(env):
    with db.session_scope() as s:
        s.add(Source(name="Ganja - EPGenius", kind="url", location="https://elsewhere/other.xml", priority=20))
    r = env["client"].post("/api/sources/dispatcharr/import", json={"ids": [26, 29, 30, OWN, 36], "mapping": "all"})
    assert r.status_code == 200
    created = {x["name"]: x for x in r.json()["created"]}
    assert set(created) == {"Ganja - EPGenius (Dispatcharr)", "EPG Guru - US", "Old Guide"}  # name clash; not the others
    assert created["EPG Guru - US"]["refresh_hours"] == 12  # refreshed by hand in Dispatcharr
    assert created["Ganja - EPGenius (Dispatcharr)"]["refresh_hours"] == 24
    assert not created["Old Guide"]["enabled"]  # off in Dispatcharr, so off here
    assert min(x["priority"] for x in created.values()) > 20  # after the existing sources
    assert all(x["dispatcharr"]["linked"] for x in created.values())
    (job, (ids, mapping)), = env["jobs"]
    assert job == "job_import_sources" and mapping == "all" and len(ids) == 3
    # Nothing left to import; asking again is refused.
    again = env["client"].post("/api/sources/dispatcharr/import", json={"ids": [26, 29], "mapping": "unfilled"})
    assert again.status_code == 400
    assert env["client"].post("/api/sources/dispatcharr/import", json={"ids": [26], "mapping": "some"}).status_code == 400


def test_url_changes_are_offered_not_applied(env):
    client, fake = env["client"], env["fake"]
    client.get("/api/sources/dispatcharr")
    teamarr = lambda: next(x for x in client.get("/api/sources").json() if x["name"] == "Teamarr")  # noqa: E731
    fake.sources[0]["url"] = "http://10.0.0.2:9196/epg.xml"
    client.get("/api/sources/dispatcharr")  # a later look (normally the channel sync)
    t = teamarr()
    assert t["dispatcharr"]["notice"] == "url_changed" and t["dispatcharr"]["new_url"] == "http://10.0.0.2:9196/epg.xml"
    assert t["location"] == "HTTP://10.0.0.2:9195/epg.xml/"  # unchanged until the user says so
    # Keep current: quiet until Dispatcharr's URL changes again.
    assert client.post(f"/api/sources/{t['id']}/dispatcharr/keep-current").json()["dispatcharr"]["notice"] is None
    fake.sources[0]["url"] = "http://10.0.0.2:9197/epg.xml"
    client.get("/api/sources/dispatcharr")
    assert teamarr()["dispatcharr"]["notice"] == "url_changed"
    # Use new URL: switches and downloads it.
    out = client.post(f"/api/sources/{t['id']}/dispatcharr/use-new-url").json()
    assert out["location"] == "http://10.0.0.2:9197/epg.xml" and out["dispatcharr"]["notice"] is None
    assert env["jobs"][-1] == ("job_refresh_source", (t["id"],))
    assert client.post(f"/api/sources/{t['id']}/dispatcharr/use-new-url").status_code == 400  # nothing to switch to


def test_a_url_edited_here_is_left_alone(env):
    client = env["client"]
    client.get("/api/sources/dispatcharr")
    t = next(x for x in client.get("/api/sources").json() if x["name"] == "Teamarr")
    body = {k: t[k] for k in ("name", "kind", "enabled", "refresh_hours", "stale_after_hours", "time_offset_minutes", "user_agent")}
    client.put(f"/api/sources/{t['id']}", json={**body, "location": "http://my-proxy/teamarr.xml"})
    client.get("/api/sources/dispatcharr")
    t = next(x for x in client.get("/api/sources").json() if x["name"] == "Teamarr")
    assert t["dispatcharr"]["linked"] and t["dispatcharr"]["notice"] is None


def test_deleted_in_dispatcharr_and_unlinking(env):
    client, fake = env["client"], env["fake"]
    client.get("/api/sources/dispatcharr")
    fake.sources.pop(0)
    client.get("/api/sources/dispatcharr")
    t = next(x for x in client.get("/api/sources").json() if x["name"] == "Teamarr")
    assert t["dispatcharr"]["notice"] == "gone"  # and the source is still here
    assert client.post(f"/api/sources/{t['id']}/dispatcharr/unlink").json()["dispatcharr"] is None
    fake.sources.insert(0, dsrc(18, "Teamarr", "http://10.0.0.2:9195/epg.xml"))
    found = by_id(client.get("/api/sources/dispatcharr").json()["sources"])
    t = next(x for x in client.get("/api/sources").json() if x["name"] == "Teamarr")
    assert t["dispatcharr"] is None  # not linked again by URL
    assert found[18]["reason"] == "Already added as Teamarr"  # but not offered twice either


def test_deleted_and_added_again_in_dispatcharr_follows_the_new_id(env):
    client, fake = env["client"], env["fake"]
    client.get("/api/sources/dispatcharr")
    fake.sources[0]["id"] = 50  # same URL, new id
    found = by_id(client.get("/api/sources/dispatcharr").json()["sources"])
    assert found[50]["reason"] == "Already added as Teamarr"
    t = next(x for x in client.get("/api/sources").json() if x["name"] == "Teamarr")
    assert t["dispatcharr"]["notice"] is None
    assert "Teamarr" not in [x["name"] for x in client.get("/api/sources/dispatcharr/new").json()["sources"]]


def test_new_sources_are_suggested_until_dismissed(env):
    client = env["client"]
    assert client.get("/api/sources/dispatcharr/new").json()["sources"] == []  # no look at Dispatcharr yet
    client.get("/api/sources/dispatcharr")
    assert {x["name"] for x in client.get("/api/sources/dispatcharr/new").json()["sources"]} == {
        "Ganja - EPGenius", "EPG Guru - US", "Old Guide"}
    client.post("/api/sources/dispatcharr/new/dismiss")
    assert client.get("/api/sources/dispatcharr/new").json()["sources"] == []
    env["fake"].sources.append(dsrc(41, "New One", "https://new.example/guide.xml"))
    client.get("/api/sources/dispatcharr")
    assert [x["name"] for x in client.get("/api/sources/dispatcharr/new").json()["sources"]] == ["New One"]


def test_without_dispatcharr(env):
    with db.session_scope() as s:
        settings_store.set_many(s, {"dispatcharr_url": ""})
    r = env["client"].get("/api/sources/dispatcharr")
    assert r.status_code == 400 and "Connect Dispatcharr" in r.json()["detail"]


def test_mapping_after_import(env, monkeypatch):
    from app.models import ChannelMapping, OutputChannel
    from app.sources.ingest import Outcome

    with db.session_scope() as s:
        teamarr = s.query(Source).filter_by(name="Teamarr").one()
        s.add(Source(name="New", kind="url", location="https://new.example/g.xml", priority=20))
        hand = OutputChannel(dispatcharr_id=1, name="ESPN", selected=True, mapping_edited=True)
        auto = OutputChannel(dispatcharr_id=2, name="FS1", selected=True)
        s.add_all([hand, auto])
        s.flush()
        hand.mappings.append(ChannelMapping(source_id=teamarr.id, xmltv_id="espn.hand", auto=False))
        auto.mappings.append(ChannelMapping(source_id=teamarr.id, xmltv_id="fs1.old", auto=True))
        new_id = s.query(Source).filter_by(name="New").one().id
    calls = []
    monkeypatch.setattr(scheduler, "_load", lambda sid, download, parent=None, map_channels=None: Outcome.LOADED)
    monkeypatch.setattr(scheduler, "auto_map", lambda s, t, **kw: calls.append(kw) or {"created": 2})
    reloads = []
    monkeypatch.setattr(scheduler, "request_reload", lambda delay=10: reloads.append(delay))
    monkeypatch.setattr(scheduler, "request_build", lambda delay=30, changed=True: reloads.append("build"))
    scheduler.job_import_sources([new_id], "manual")
    assert calls == [] and reloads == ["build"]
    scheduler.job_import_sources([new_id], "unfilled")
    assert calls[-1] == {"only_unmapped": True, "include_edited": False}
    scheduler.job_import_sources([new_id], "all")
    assert calls[-1] == {"only_unmapped": False, "include_edited": True} and reloads[-1] == 0
