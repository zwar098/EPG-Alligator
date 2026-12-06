"""Force full refresh: the whole file is downloaded (no "not modified" check) and read, even
when it hasn't changed. A plain refresh still skips an unchanged source."""

import time
from datetime import datetime, timezone

import pytest

from app import config, db, scheduler
from app.models import Source
from app.sources import ingest
from app.sources.ingest import Outcome, refresh_source

HOUR = 3600


def guide(base: int) -> str:
    def ts(t):
        return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")

    return (f'<tv><channel id="a"><display-name>A</display-name></channel><programme start="{ts(base)}" '
            f'stop="{ts(base + HOUR)}" channel="a"><title>News</title></programme></tv>\n')


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SOURCES_DIR", tmp_path / "sources")
    config.SOURCES_DIR.mkdir()
    db.init_engine(f"sqlite:///{tmp_path / 'force.db'}")
    reads = []
    real = ingest.parse_file
    monkeypatch.setattr(ingest, "parse_file", lambda *a, **kw: (reads.append(a[0]), real(*a, **kw))[1])
    return tmp_path, reads, int(time.time()) // HOUR * HOUR


def add_source(**kw) -> int:
    with db.session_scope() as s:
        src = Source(name=kw.pop("name", "Guru"), **kw)
        s.add(src)
        s.flush()
        return src.id


def test_an_unchanged_file_is_read_when_forced(env):
    tmp_path, reads, base = env
    path = tmp_path / "guide.xml"
    path.write_text(guide(base))
    sid = add_source(kind="file", location=str(path))
    assert refresh_source(sid) is Outcome.LOADED and len(reads) == 1
    assert refresh_source(sid) is Outcome.UNCHANGED and len(reads) == 1
    assert refresh_source(sid, force=True) is Outcome.LOADED and len(reads) == 2


def test_forcing_skips_the_not_modified_check(env, monkeypatch):
    tmp_path, reads, base = env
    asked = []

    def download(url, dest, ua, validators):
        asked.append(dict(validators))
        if validators.get("etag"):
            return None  # the server says "not modified"
        dest.write_text(guide(base))
        return {"etag": '"v1"', "last_modified": None, "hash": "same"}

    monkeypatch.setattr(ingest, "_download", download)
    sid = add_source(kind="url", location="https://guru.example/guide.xml")
    assert refresh_source(sid) is Outcome.LOADED
    assert refresh_source(sid) is Outcome.UNCHANGED and asked[-1].get("etag") == '"v1"'
    assert refresh_source(sid, force=True) is Outcome.LOADED
    assert asked[-1] == {} and len(reads) == 2  # downloaded whole, and read


def test_force_reaches_every_source_in_refresh_all(env, monkeypatch):
    seen = []
    monkeypatch.setattr(scheduler, "_enabled_source_ids", lambda: [1, 2])
    monkeypatch.setattr(scheduler, "_refresh_and_map",
                        lambda sid, parent=None, force=False: seen.append((sid, force)) or Outcome.LOADED)
    monkeypatch.setattr(scheduler, "request_build", lambda *a, **kw: None)
    scheduler.job_refresh_all(force=True)
    assert sorted(seen) == [(1, True), (2, True)]
    seen.clear()
    scheduler.job_refresh_all()
    assert sorted(seen) == [(1, False), (2, False)]


def test_the_api_passes_force_on(env, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    jobs = []
    monkeypatch.setattr(scheduler, "run_now", lambda fn, *args, job_id=None: jobs.append((fn.__name__, args)))
    sid = add_source(kind="file", location="x")
    client = TestClient(main.app)
    client.post(f"/api/sources/{sid}/refresh?force=true")
    client.post("/api/actions/refresh-all?force=true")
    client.post(f"/api/sources/{sid}/refresh")
    assert jobs == [("job_refresh_source", (sid, True, True)), ("job_refresh_all", (True,)),
                    ("job_refresh_source", (sid, True, False))]
