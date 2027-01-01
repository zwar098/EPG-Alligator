"""How often sources are checked: set on the Sources page, without rebuilding the guide."""

import pytest
from fastapi.testclient import TestClient

from app import config, db, scheduler
from app.models import Source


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
    assert client.put("/api/sources/schedules", json={"hours": {a: 4, 999: 1}}).status_code == 200  # 999 was deleted meanwhile
    assert hours(client) == {"A": 4, "B": 12}
    assert calls == ["reschedule"]


@pytest.mark.parametrize("bad", [0, 0.1, 337])
def test_impossible_schedules_are_refused(env, bad):
    client, calls = env
    a = client.get("/api/sources").json()[0]["id"]
    assert client.put("/api/sources/schedules", json={"hours": {a: bad}}).status_code == 422
    assert hours(client) == {"A": 12, "B": 12} and calls == []


def test_the_edit_window_builds_only_if_the_guide_could_change(env):
    client, calls = env
    a = client.get("/api/sources").json()[0]
    body = {k: a[k] for k in ("name", "kind", "location", "enabled", "refresh_hours", "stale_after_hours", "time_offset_minutes", "user_agent")}
    client.put(f"/api/sources/{a['id']}", json={**body, "refresh_hours": 6})
    assert calls == ["reschedule"]
    client.put(f"/api/sources/{a['id']}", json={**body, "refresh_hours": 8, "enabled": False})
    assert calls == ["reschedule", "reschedule", "build"]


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
