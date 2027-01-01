"""What's in the Sources page's rows: how often each is checked, whether it's on, and what uses it."""

import pytest
from fastapi.testclient import TestClient

from app import config, db, scheduler
from app.models import ChannelMapping, OutputChannel, Source


@pytest.fixture
def env(monkeypatch, tmp_path):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'schedules.db'}")
    with db.session_scope() as s:
        for name in ("A", "B"):
            s.add(Source(name=name, kind="url", location=f"http://10.0.0.2/{name}.xml"))
    calls = []
    monkeypatch.setattr(scheduler, "run_now", lambda fn, *args, job_id=None: calls.append("check"))
    monkeypatch.setattr(scheduler, "reschedule", lambda: calls.append("reschedule"))
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: calls.append("build"))
    from app.main import app
    return TestClient(app), calls


def hours(client):
    return {x["name"]: x["refresh_hours"] for x in client.get("/api/sources").json()}


def test_schedules_are_saved_without_a_build(env):
    client, calls = env
    a = next(x["id"] for x in client.get("/api/sources").json() if x["name"] == "A")
    assert client.put("/api/sources/rows", json={"hours": {a: 4, 999: 1}}).status_code == 200  # 999 was deleted meanwhile
    assert hours(client) == {"A": 4, "B": 12}
    assert calls == ["reschedule"]


@pytest.mark.parametrize("bad", [0, 0.1, 337])
def test_impossible_schedules_are_refused(env, bad):
    client, calls = env
    a = client.get("/api/sources").json()[0]["id"]
    assert client.put("/api/sources/rows", json={"hours": {a: bad}}).status_code == 422
    assert hours(client) == {"A": 12, "B": 12} and calls == []


def test_the_next_check_is_the_schedules_or_an_earlier_retry(env, monkeypatch):
    client, _ = env
    a, b = (x["id"] for x in client.get("/api/sources").json())
    with db.session_scope() as s:
        s.get(Source, b).enabled = False
    at = {f"source-{a}": 5000.0, f"retry-source-{a}": 900.0, f"source-{b}": 5000.0}
    monkeypatch.setattr(scheduler, "next_run_at", at.get)
    assert [x["next_check_at"] for x in client.get("/api/sources").json()] == [900.0, None]
    del at[f"retry-source-{a}"]
    assert client.get("/api/sources").json()[0]["next_check_at"] == 5000.0


def test_switching_a_source_rebuilds_the_guide(env):
    client, calls = env
    a = client.get("/api/sources").json()[0]["id"]
    assert client.put("/api/sources/rows", json={"enabled": {a: True}}).json() == {"rebuilding": False}  # it was on
    assert client.put("/api/sources/rows", json={"enabled": {a: False}, "hours": {a: 6}}).json() == {"rebuilding": True}
    assert calls == ["reschedule", "reschedule", "build"]
    got = client.get("/api/sources").json()[0]
    assert (got["enabled"], got["refresh_hours"]) == (False, 6)


def test_channels_using_each_source(env):
    client, _ = env
    a, b = (x["id"] for x in client.get("/api/sources").json())
    used = lambda: [x["used_by"] for x in client.get("/api/sources").json()]  # noqa: E731
    assert used() == [{"first": 0, "backup": 0}] * 2
    with db.session_scope() as s:
        for n, (lists, more) in enumerate([([a, b], {}), ([a, a, b], {}), ([b], {}), ([a], {"selected": False}),
                                           ([a], {"present": False}), ([a], {"ignored": "teamarr"})]):
            ch = OutputChannel(dispatcharr_id=n, name=f"Ch {n}", **{"selected": True, **more})
            ch.mappings = [ChannelMapping(source_id=src, xmltv_id=f"x{i}", rank=i) for i, src in enumerate(lists)]
            s.add(ch)
    assert used() == [{"first": 2, "backup": 0}, {"first": 1, "backup": 2}]
    client.put("/api/sources/rows", json={"enabled": {a: False}})
    assert used() == [{"first": 2, "backup": 0}, {"first": 3, "backup": 0}]  # B takes over
