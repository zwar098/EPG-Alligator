"""End to end: two file sources -> ingest -> merge -> XMLTV output, plus the HTTP API."""

import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from app import config, db, pipeline
from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source
from app.sources.ingest import refresh_source

HOUR = 3600


def ts(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def xmltv(channel_id: str, programmes: list[tuple[int, int, str, str]]) -> str:
    body = "".join(
        f'<programme start="{ts(s)}" stop="{ts(e)}" channel="{channel_id}"><title>{t}</title>{extra}</programme>'
        for s, e, t, extra in programmes
    )
    return f'<?xml version="1.0"?><tv><channel id="{channel_id}"><display-name>ESPN</display-name></channel>{body}</tv>'


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{config.DATA_DIR / 'test.db'}")
    base = int(time.time()) // HOUR * HOUR
    d = tmp_path_factory.mktemp("src")
    a = d / "a.xml"
    b = d / "b.xml"
    a.write_text(xmltv("espn.a", [
        (base, base + HOUR, "SportsCenter", ""),
        (base + 2 * HOUR, base + 3 * HOUR, "Around the Horn", ""),  # gap 1h-2h
    ]))
    b.write_text(xmltv("ESPN.b", [
        (base, base + HOUR, "SportsCenter", "<sub-title>Morning edition</sub-title>"),
        (base + HOUR, base + 2 * HOUR, "First Take", ""),
        (base + 2 * HOUR, base + 3 * HOUR, "Around the Horn", '<episode-num system="onscreen">S05E10</episode-num>'),
    ]))
    with db.session_scope() as s:
        sa = Source(name="A", kind="file", location=str(a), priority=10)
        sb = Source(name="B", kind="file", location=str(b), priority=20)
        s.add_all([sa, sb])
        s.flush()
        ch = OutputChannel(dispatcharr_id=42, name="ESPN", number=206, selected=True)
        s.add(ch)
        s.flush()
        s.add_all([
            ChannelMapping(channel_id=ch.id, source_id=sa.id, xmltv_id="espn.a", rank=0),
            ChannelMapping(channel_id=ch.id, source_id=sb.id, xmltv_id="ESPN.b", rank=1),
        ])
        ids = (sa.id, sb.id)
    return {"base": base, "ids": ids, "b_path": b}


def test_build_merges_sources(env):
    sa, sb = env["ids"]
    assert refresh_source(sa) and refresh_source(sb)
    run_id = pipeline.build()
    assert run_id

    tree = etree.parse(str(config.OUTPUT_DIR / "epg.xml"))
    assert tree.xpath("/tv/channel/@id") == ["epgagg.42"]
    progs = tree.xpath("/tv/programme")
    assert [p.findtext("title") for p in progs] == ["SportsCenter", "First Take", "Around the Horn"]
    assert progs[0].findtext("sub-title") == "Morning edition"  # enriched from B
    assert progs[2].xpath("episode-num[@system='onscreen']/text()") == ["S05E10"]
    assert (config.OUTPUT_DIR / "epg.xml.gz").exists()


def test_failed_source_keeps_last_good_copy(env):
    sa, sb = env["ids"]
    env["b_path"].write_text("<html>502 Bad Gateway</html>")
    assert not refresh_source(sb)
    with db.session_scope() as s:
        src = s.get(Source, sb)
        assert src.status == "error" and "Not an XMLTV" in src.last_error
    pipeline.build()
    with db.session_scope() as s:
        titles = [p.data["title"] for p in s.query(OutputProgramme).order_by(OutputProgramme.start)]
    assert titles == ["SportsCenter", "First Take", "Around the Horn"]  # B's gap fill still there


def test_formats_api_and_formatted_output(env):
    from app.main import app

    client = TestClient(app)
    data = client.get("/api/formats").json()
    formats = data["formats"]
    assert formats["types"][-1]["id"] == "other" and "matchup" in data["variables"]

    bad = {"types": [{**formats["types"][0], "templates": {**formats["types"][0]["templates"], "title": "{nope}"}}]}
    r = client.put("/api/formats", json={"formats": bad})
    assert r.status_code == 400 and "Unknown variable {nope}" in r.json()["detail"]

    # Our test listings have no categories, so they land in "Other". Shout their titles.
    other = next(t for t in formats["types"] if t["id"] == "other")
    other["templates"]["title"] = "{title|upper}"
    other["extra_category"] = "Misc"
    assert client.put("/api/formats", json={"formats": formats}).status_code == 200

    preview = client.post("/api/formats/preview", json={"formats": formats, "type_id": "other"}).json()
    assert preview["counts"]["other"] >= 1
    assert preview["samples"][0]["after"]["title"] == preview["samples"][0]["before"]["title"].upper()

    # A channel ignored since the last build no longer gives samples.
    def set_ignored(reason):
        with db.session_scope() as s:
            for ch in s.query(OutputChannel):
                ch.ignored = reason

    set_ignored("Created by Teamarr")
    assert client.post("/api/formats/preview", json={"formats": formats, "type_id": "other"}).json()["scanned"] == 0
    set_ignored(None)

    pipeline.build()
    tree = etree.parse(str(config.OUTPUT_DIR / "epg.xml"))
    # SportsCenter has a subtitle so it is a Series; First Take is the "Other" one.
    assert tree.xpath("/tv/programme/title/text()") == ["SportsCenter", "FIRST TAKE", "Around the Horn"]
    assert tree.xpath("/tv/programme[2]/category/text()") == ["Misc"]
    guide = client.get("/api/guide", params={"start": env["base"], "hours": 4}).json()
    assert guide["channels"][0]["programmes"][1]["title"] == "FIRST TAKE"

    # Put the defaults back for the rest of the tests.
    assert client.put("/api/formats", json={"formats": data["defaults"]}).status_code == 200
    pipeline.build()


def test_names_and_matchups_are_saved_with_the_formats(env):
    from app.main import app

    client = TestClient(app)
    data = client.get("/api/formats").json()
    formats, before = data["formats"], data["styles"]
    assert before["rank_style"] == "hash"
    try:
        ask = {"formats": formats, "type_id": "other"}
        # Previewed without being saved.
        assert client.post("/api/formats/preview", json={**ask, "styles": {"rank_style": "no"}}).status_code == 200
        assert client.get("/api/formats").json()["styles"] == before
        # A bad one saves nothing, and only these settings can be saved here.
        bad = client.put("/api/formats", json={"formats": formats, "styles": {"rank_style": "no", "gamethumbs_base_url": "art"}})
        assert bad.status_code == 400 and client.get("/api/formats").json()["styles"] == before
        r = client.put("/api/formats", json={"formats": formats, "styles": {"rank_style": "no", "guide_days": 3}}).json()
        assert r["styles"] == {**before, "rank_style": "no"}
        assert client.get("/api/settings").json()["guide_days"] != 3
        # Left out: kept.
        assert client.put("/api/formats", json={"formats": formats}).json()["styles"]["rank_style"] == "no"
    finally:
        client.put("/api/formats", json={"formats": formats, "styles": before})


def test_api_flow(env):
    from app.main import app

    client = TestClient(app)
    assert client.get("/api/status").json()["setup_complete"] is False
    r = client.put("/api/settings", json={"merge_mode": "majority", "guide_days": 3})
    assert r.status_code == 200 and r.json()["merge_mode"] == "majority"
    assert client.put("/api/settings", json={"setup_complete": True}).status_code == 400
    # Sponsors to drop: the built-in list as lines; only the changes are saved.
    built_in = client.get("/api/rules").json()["settings"]["sponsors_to_drop"]
    assert not {"sponsors_to_drop", "sponsor_changes", "rules_off"} & set(client.get("/api/settings").json())
    text = built_in.replace("Allstate\n", "") + "\nAcme Insurance"
    got = client.put("/api/rules", json={"sponsors_to_drop": text}).json()["sponsors_to_drop"]
    assert "Allstate" not in got.split("\n") and got.endswith("Acme Insurance")
    r = client.put("/api/rules", json={"sponsors_to_drop": "Foo = "})
    assert r.status_code == 400 and "Foo =" in r.json()["detail"]
    client.put("/api/rules", json={"sponsors_to_drop": built_in})
    assert len(client.get("/api/sources").json()) == 2
    chans = client.get("/api/channels").json()
    assert chans[0]["mappings"][0]["source_name"] == "A"
    guide = client.get("/api/guide", params={"start": env["base"], "hours": 4}).json()
    assert len(guide["channels"][0]["programmes"]) == 3
    detail = client.get(f"/api/guide/programme/{guide['channels'][0]['programmes'][0]['id']}").json()
    assert detail["provenance"]["sub_title"] == "B"
    assert detail["history"][0]["label"] == "Source"
    assert detail["history"][0]["text"] == "A" and detail["history"][0]["note"] == "B added the subtitle."
    assert [(v["source"], v["used"]) for v in detail["versions"]["rows"]] == [("A", True), ("B", True)]
    assert client.get("/epg.xml").status_code == 200

    # Turning on login locks the API for other clients.
    r = client.post("/api/auth/configure", json={"enabled": True, "username": "admin", "password": "password123"})
    assert r.status_code == 200
    other = TestClient(app)
    assert other.get("/api/settings").status_code == 401
    assert other.get("/epg.xml").status_code == 200  # output stays public for Dispatcharr
    assert other.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert other.post("/api/auth/login", json={"username": "admin", "password": "password123"}).status_code == 200
    assert other.get("/api/settings").status_code == 200
    assert "auth_password_hash" not in other.get("/api/settings").json()


def test_activity_endpoint(env):
    from app import progress
    from app.main import app

    progress.reset()
    client = TestClient(app)
    client.post("/api/auth/login", json={"username": "admin", "password": "password123"})  # test_api_flow turned login on
    with progress.track("build", "Building the guide"):
        progress.update(stage="Merging channels", done=1, total=3, unit="channels")
        data = client.get("/api/activity").json()
    assert data["running"][0]["label"] == "Building the guide" and data["running"][0]["total"] == 3
    assert data["last_build"]["status"] == "ok"
    assert client.post("/api/activity/run-now", json={"id": "nope"}).status_code == 404


def test_refresh_all_downloads_together_but_loads_one_at_a_time(env, monkeypatch):
    import threading

    from app import progress, scheduler
    from app.sources import ingest

    active = 0
    most = 0
    fetching = threading.Barrier(2, timeout=5)  # both sources must be fetching at the same time
    count = threading.Lock()
    real_copy, real_load = ingest.shutil.copyfile, ingest._load

    def copy(src, dst):
        fetching.wait()
        return real_copy(src, dst)

    def load(*args):
        nonlocal active, most
        with count:
            active += 1
            most = max(most, active)
        try:
            time.sleep(0.05)
            return real_load(*args)
        finally:
            with count:
                active -= 1

    monkeypatch.setattr(ingest.shutil, "copyfile", copy)
    monkeypatch.setattr(ingest, "_load", load)
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: None)
    progress.reset()
    scheduler.job_refresh_all()

    assert most == 1
    top = next(t for t in progress.snapshot()["recent"] if t["key"] == "refresh-all")
    assert top["done"] == 2 and top["total"] == 2


def test_parallel_downloads_setting(env, monkeypatch):
    import threading

    from app import scheduler, settings_store
    from app.main import app
    from app.sources import ingest

    client = TestClient(app)
    client.post("/api/auth/login", json={"username": "admin", "password": "password123"})
    assert client.get("/api/settings").json()["max_parallel_downloads"] == 3
    for bad in (0, 11, "lots"):
        assert client.put("/api/settings", json={"max_parallel_downloads": bad}).status_code == 400
    assert client.put("/api/settings", json={"max_parallel_downloads": 1}).json()["max_parallel_downloads"] == 1

    # With a limit of 1, two sources never fetch at the same time.
    active = most = 0
    count = threading.Lock()
    real_copy = ingest.shutil.copyfile

    def copy(src, dst):
        nonlocal active, most
        with count:
            active += 1
            most = max(most, active)
        time.sleep(0.05)
        with count:
            active -= 1
        return real_copy(src, dst)

    monkeypatch.setattr(ingest.shutil, "copyfile", copy)
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: None)
    scheduler.job_refresh_all()
    assert most == 1

    with db.session_scope() as s:  # out-of-range values stored some other way are clamped
        settings_store.set_many(s, {"max_parallel_downloads": 50})
    assert scheduler.parallel_downloads() == scheduler.PARALLEL_DOWNLOADS_LIMIT
    with db.session_scope() as s:
        settings_store.set_many(s, {"max_parallel_downloads": 3})


def test_unchanged_file_source_skips_reading(env, monkeypatch):
    from app.sources import ingest
    from app.sources.ingest import Outcome

    sa, _ = env["ids"]
    assert refresh_source(sa)  # whatever came before, this leaves a known state on file
    reads = []
    real_load = ingest._load
    monkeypatch.setattr(ingest, "_load", lambda *a: (reads.append(a[0]), real_load(*a))[1])

    assert refresh_source(sa) is Outcome.UNCHANGED and reads == []
    with db.session_scope() as s:
        src = s.get(Source, sa)
        assert src.status == "ok" and src.programme_count == 2
        changed_at = src.fetch_state["changed_at"]
        src.time_offset_minutes = 60  # same file, different offset: must be read again

    assert refresh_source(sa) is Outcome.LOADED and reads == [sa]
    with db.session_scope() as s:
        src = s.get(Source, sa)
        assert src.fetch_state["offset"] == 60 and src.fetch_state["changed_at"] == changed_at
        src.time_offset_minutes = 0
    assert refresh_source(sa) is Outcome.LOADED


def test_url_source_conditional_download(env, monkeypatch):
    from app.sources import ingest
    from app.sources.ingest import Outcome

    body = xmltv("espn.u", [(env["base"], env["base"] + HOUR, "SportsCenter", "")])
    calls: list[dict] = []
    answer = {"modified": True}

    def fake_download(url, dest, ua, validators):
        calls.append(dict(validators))
        if not answer["modified"]:
            return None
        dest.write_text(body)
        return {"etag": '"v1"', "last_modified": None, "hash": ingest._file_hash(dest)}

    monkeypatch.setattr(ingest, "_download", fake_download)
    with db.session_scope() as s:
        src = Source(name="U", kind="url", location="http://example.test/u.xml", priority=30)
        s.add(src)
        s.flush()
        sid = src.id

    try:
        assert refresh_source(sid) is Outcome.LOADED
        assert calls[-1] == {}  # nothing to compare against yet
        answer["modified"] = False
        assert refresh_source(sid) is Outcome.UNCHANGED
        assert calls[-1].get("etag") == '"v1"'

        # Not modified, but the guide window has moved past where the last read stopped: read the cache.
        with db.session_scope() as s:
            src = s.get(Source, sid)
            src.data_end = env["base"] + 30 * 86400
            src.fetch_state = {**src.fetch_state, "loaded_until": env["base"]}
            changed_at = src.fetch_state["changed_at"]
        assert refresh_source(sid) is Outcome.LOADED
        with db.session_scope() as s:
            state = s.get(Source, sid).fetch_state
            assert state["changed_at"] == changed_at and state["etag"] == '"v1"' and state["loaded_until"] > env["base"]

        # A new address starts over, without the old validators.
        with db.session_scope() as s:
            s.get(Source, sid).location = "http://example.test/other.xml"
        answer["modified"] = True
        assert refresh_source(sid) is Outcome.LOADED and calls[-1] == {}
    finally:
        with db.session_scope() as s:
            s.delete(s.get(Source, sid))


def test_refresh_all_skips_build_when_nothing_changed(env, monkeypatch):
    from app import progress, scheduler

    sa, sb = env["ids"]
    with db.session_scope() as s:
        s.get(Source, sb).enabled = False  # B's file is broken by an earlier test
    built = []
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: built.append(1))
    try:
        refresh_source(sa)
        progress.reset()
        scheduler.job_refresh_all()
        assert built == []
        top = next(t for t in progress.snapshot()["recent"] if t["key"] == "refresh-all")
        assert top["message"] == "0 updated, 1 unchanged; the guide is already up to date"
    finally:
        with db.session_scope() as s:
            s.get(Source, sb).enabled = True


def test_needs_reading_rules():
    from app.sources.ingest import LOOK_BACK_SECONDS, WINDOW_SLACK_SECONDS, _needs_reading

    state = {"offset": 0, "loaded_until": 1_000_000, "look_back": LOOK_BACK_SECONDS}
    assert _needs_reading({"offset": 0, "loaded_until": 1_000_000}, 0, None, 1_000_000)  # read before it looked back
    assert _needs_reading({}, 0, None, 1_000_000)  # never read
    assert _needs_reading({**state, "offset": 30}, 0, None, 1_000_000)  # offset changed
    assert not _needs_reading(state, 0, 900_000, 2_000_000)  # nothing was cut off
    assert not _needs_reading(state, 0, 1_500_000, 1_000_000 + 60)  # window barely moved
    assert _needs_reading(state, 0, 1_500_000, 1_000_000 + WINDOW_SLACK_SECONDS)


def test_changed_at_uses_last_modified():
    from app.sources.ingest import _changed_at

    assert _changed_at("Wed, 02 Dec 2026 19:56:34 GMT") == int(datetime(2026, 12, 2, 19, 56, 34, tzinfo=timezone.utc).timestamp())
    now = int(time.time())
    assert now <= _changed_at(None) <= now + 1
    assert now <= _changed_at("not a date") <= now + 1
    assert _changed_at("Wed, 01 Jan 2200 00:00:00 GMT") <= now + 1  # never in the future


class FakeDispatcharr:
    """Just enough of Dispatcharr for auto-assign: one other guide source and our own."""

    def __init__(self):
        self.sources = [{"id": 9, "name": "Other", "url": "http://other/epg.xml"}]
        self.entries = [{"id": 500, "tvg_id": "espn.other", "epg_source": 9}]
        self.channels = {42: 500}  # Dispatcharr channel id -> guide entry id
        self.batches: list[list[dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def list_epg_sources(self):
        return self.sources

    def create_epg_source(self, name, url):
        src = {"id": 10, "name": name, "url": url, "updated_at": None}
        self.sources.append(src)
        self.entries.append({"id": 900, "tvg_id": "epgagg.42", "epg_source": 10})
        return src

    def update_epg_source(self, sid, fields):
        return next(s for s in self.sources if s["id"] == sid) | fields

    def get_epg_source(self, sid):
        return next(s for s in self.sources if s["id"] == sid)

    def refresh_epg_source(self, sid):
        pass

    def wait_for_epg_source(self, sid, before):
        return {}

    def list_epg_data(self):
        return self.entries

    def list_channels(self):
        return [{"id": did, "epg_data_id": epg} for did, epg in self.channels.items()]

    def batch_set_epg(self, associations):
        self.batches.append(associations)
        for a in associations:
            self.channels[a["channel_id"]] = a["epg_data_id"]


def test_auto_assign_remembers_and_restores_previous_guides(env, monkeypatch):
    from app import settings_store
    from app.dispatcharr import sync

    fake = FakeDispatcharr()
    monkeypatch.setattr(sync.DispatcharrClient, "from_settings", classmethod(lambda cls, values: fake))
    pipeline.build()
    with db.session_scope() as s:
        settings_store.set_many(s, {"public_base_url": "http://app:8080", "auto_assign_enabled": True,
                                    "auto_assign_overwrite": True, "auto_assign_previous": {}})
    try:
        assert sync.auto_assign()["assigned"] == 1 and fake.channels[42] == 900
        second = sync.auto_assign()
        assert second["assigned"] == 0 and second["already_linked"] == 1  # already linked; the remembered guide stays the original
        with db.session_scope() as s:
            assert settings_store.get(s, "auto_assign_previous") == {"42": 500}

        assert sync.restore_previous() == {"restored": 1, "changed_since": 0, "gone": 0}
        with db.session_scope() as s:  # what Settings then says, not the last run's outcome
            assert settings_store.get(s, "auto_assign_last")["restored"] == 1
        assert fake.channels[42] == 500
        with db.session_scope() as s:
            assert settings_store.get(s, "auto_assign_enabled") is False
            assert settings_store.get(s, "auto_assign_previous") == {}

        # A channel someone pointed elsewhere after auto-assign is left alone.
        sync.auto_assign()
        fake.channels[42] = 777
        batches = len(fake.batches)
        assert sync.restore_previous() == {"restored": 0, "changed_since": 1, "gone": 0}
        assert fake.channels[42] == 777 and len(fake.batches) == batches
    finally:
        with db.session_scope() as s:
            settings_store.set_many(s, {"auto_assign_enabled": False, "auto_assign_overwrite": False,
                                        "auto_assign_previous": {}, "dispatcharr_epg_source_id": None})


def test_previews_format_what_the_build_formatted():
    from app.preview import raw as _raw
    from app.formatting import sportsort

    stored = {"title": "College Basketball", "sub_title": "Arizona vs. St. John's", "original_air_date": "2026-12-05",
              "_espn_dated": True, "_espn_note": "Hall of Fame Series", "_league": "ncaam", "_played": "",
              "_tmdb": {"id": 1}, "_out": {"title": "x"}, "_prov": {}, "_sources": [1], "_method": "primary"}
    raw = _raw(stored)
    assert set(raw) == set(stored) - {"_out", "_prov", "_sources", "_method"}
    # An ESPN-dated replay that evening keeps its date in the preview, as in the guide.
    evening = int(datetime(2026, 12, 6, 2, 30, tzinfo=timezone.utc).timestamp())
    from zoneinfo import ZoneInfo
    raw.pop("_played")
    assert sportsort.played_text(raw, evening, ZoneInfo("America/New_York")) == "Dec 5, 2026"


def test_auto_assign_renames_the_guide_it_made(env, monkeypatch):
    from app import settings_store
    from app.dispatcharr import sync

    fake = FakeDispatcharr()
    fake.sources = [{"id": 37, "name": "EPG Aggregator", "url": "http://app:8080/epg.xml", "updated_at": None}]
    fake.entries = [{"id": 900, "tvg_id": "epgagg.42", "epg_source": 37}]
    updates = []
    fake.update_epg_source = lambda sid, fields: updates.append((sid, fields)) or {**fake.sources[0], **fields}
    monkeypatch.setattr(sync.DispatcharrClient, "from_settings", classmethod(lambda cls, values: fake))
    pipeline.build()
    with db.session_scope() as s:
        settings_store.set_many(s, {"public_base_url": "http://app:8080", "dispatcharr_epg_source_id": 37,
                                    "dispatcharr_epg_source_name": "EPG Aggregator", "auto_assign_previous": {}})
        settings_store.rename_old_defaults(s)  # what starting up does
    try:
        sync.auto_assign()
        assert updates == [(37, {"name": "EPG Alligator"})] and len(fake.sources) == 1  # renamed by its id, no new guide
    finally:
        with db.session_scope() as s:
            settings_store.set_many(s, {"auto_assign_enabled": False, "auto_assign_previous": {}, "dispatcharr_epg_source_id": None})
