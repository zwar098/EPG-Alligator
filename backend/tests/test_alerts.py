"""Alerts when a source stays down, early retries, and the settings around them."""

import time

import pytest
from fastapi.testclient import TestClient

from app import alerts, config, db, scheduler, settings_store
from app.models import ChannelMapping, OutputChannel, Source
from app.sources import ingest

NOW = 1_800_000_000
H = 3600


@pytest.fixture
def env(monkeypatch, tmp_path):
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'alerts.db'}")
    with db.session_scope() as s:
        settings_store.set_many(s, {"notify_urls": "ntfy://ntfy.sh/test-topic", "timezone": "UTC"})
        down = Source(name="Teamarr", kind="url", location="http://a/epg.xml", priority=10, last_success_at=NOW - 7 * H,
                      status="error", last_error="Could not connect", failing_since=NOW - 7 * H, fail_count=3,
                      data_end=NOW + 30 * H)
        ok = Source(name="EPG Guru", kind="url", location="http://b/epg.xml", priority=20, last_success_at=NOW - H,
                    status="ok", data_end=NOW + 72 * H)
        s.add_all([down, ok])
        s.flush()
        alone = OutputChannel(dispatcharr_id=1, name="NHL Network", selected=True)
        covered = OutputChannel(dispatcharr_id=2, name="ESPN", selected=True)
        s.add_all([alone, covered])
        s.flush()
        alone.mappings.append(ChannelMapping(source_id=down.id, xmltv_id="nhl"))
        covered.mappings.append(ChannelMapping(source_id=down.id, xmltv_id="espn"))
        covered.mappings.append(ChannelMapping(source_id=ok.id, xmltv_id="espn.us", rank=1))
        ids = {"down": down.id, "ok": ok.id}
    sent = []
    monkeypatch.setattr(alerts, "send", lambda values, title, body: sent.append((title, body)))
    monkeypatch.setattr(ingest, "is_stale", lambda src, now=None: False)
    monkeypatch.setattr(alerts, "is_stale", lambda src, now=None: False)
    return {"sent": sent, "ids": ids}


def update(source_id, **values):
    with db.session_scope() as s:
        src = s.get(Source, source_id)
        for k, v in values.items():
            setattr(src, k, v)


def state(source_id):
    with db.session_scope() as s:
        return s.get(Source, source_id).alert


def test_down_alert_after_the_threshold_once(env):
    sid = env["ids"]["down"]
    update(sid, failing_since=NOW - 5 * H)
    assert alerts.check(now=NOW) == []  # 5 h < 6 h
    update(sid, failing_since=NOW - 7 * H)
    assert alerts.check(now=NOW) == ["EPG source down: Teamarr"]
    body = env["sent"][0][1]
    assert "failed to download for 7 h" in body and "Could not connect" in body
    assert "1 channel relies on it alone: NHL Network." in body  # ESPN has another working source
    assert "runs out Sat Jan 16 at 2:00 PM" in body  # its last good copy, in the user's time zone
    assert alerts.check(now=NOW + 60) == []  # not twice


def test_guide_running_out(env):
    sid = env["ids"]["down"]
    update(sid, failing_since=NOW - H, data_end=NOW + 20 * H, fail_count=1)
    assert alerts.check(now=NOW) == []  # one failure could be a blip; the 15-minute retry decides
    update(sid, fail_count=2)
    assert alerts.check(now=NOW) == ["Guide running out: Teamarr"]
    assert "runs out in 20 h" in env["sent"][0][1]
    # The down alert still comes at its own time.
    assert alerts.check(now=NOW + 6 * H) == ["EPG source down: Teamarr"]
    assert alerts.check(now=NOW + 7 * H) == []


def test_no_guide_alert_when_other_sources_cover_every_channel(env):
    sid = env["ids"]["down"]
    with db.session_scope() as s:
        s.query(ChannelMapping).filter_by(xmltv_id="nhl").delete()
    update(sid, data_end=NOW + H)
    assert alerts.check(now=NOW) == ["EPG source down: Teamarr"]
    assert "No channel relies on it alone" in env["sent"][0][1]


def test_reminders_until_acknowledged_then_recovery(env):
    sid = env["ids"]["down"]
    alerts.check(now=NOW)
    assert alerts.check(now=NOW + 23 * H) == ["Guide running out: Teamarr"]  # 7 h of guide left by then
    assert alerts.check(now=NOW + 46 * H) == []  # reminders count from the last alert
    assert alerts.check(now=NOW + 47 * H) == ["Still down: Teamarr"]
    with db.session_scope() as s:
        alerts.acknowledge(s, s.get(Source, sid))
    assert alerts.check(now=NOW + 80 * H) == []
    update(sid, failing_since=None, fail_count=0, status="ok")
    assert alerts.check(now=NOW + 81 * H) == ["EPG source back: Teamarr"]
    assert "after being down for 4 days" in env["sent"][-1][1]
    assert state(sid) is None


def test_reminders_can_be_turned_off(env):
    with db.session_scope() as s:
        settings_store.set_many(s, {"alert_reminder_hours": 0, "alert_guide_left_hours": 1})
    alerts.check(now=NOW)
    assert alerts.check(now=NOW + 10 * 24 * H) == ["Guide running out: Teamarr"]  # still comes, once
    assert alerts.check(now=NOW + 20 * 24 * H) == []


def test_acknowledged_before_the_alert_and_quiet_recovery(env):
    sid = env["ids"]["down"]
    update(sid, failing_since=NOW - H, data_end=NOW + 100 * H)
    with db.session_scope() as s:
        alerts.acknowledge(s, s.get(Source, sid))
    assert alerts.check(now=NOW + 10 * H) == []  # no down alert either
    update(sid, failing_since=None, fail_count=0)
    assert alerts.check(now=NOW + 11 * H) == []  # nothing was sent, so no "back" message
    assert state(sid) is None


def test_a_new_outage_starts_over(env):
    sid = env["ids"]["down"]
    alerts.check(now=NOW)
    update(sid, failing_since=NOW + H, data_end=NOW + 100 * H)  # it recovered unseen and failed again
    assert alerts.check(now=NOW + 2 * H) == []
    assert alerts.check(now=NOW + 8 * H) == ["EPG source down: Teamarr"]


def test_failed_sends_are_tried_again(env, monkeypatch):
    def broken(values, title, body):
        raise RuntimeError("no route")
    monkeypatch.setattr(alerts, "send", broken)
    assert alerts.check(now=NOW) == []
    with db.session_scope() as s:
        last = settings_store.get(s, alerts.LAST_KEY)
    assert not last["ok"] and "no route" in last["message"]
    monkeypatch.setattr(alerts, "send", lambda values, title, body: env["sent"].append((title, body)))
    assert alerts.check(now=NOW + 900) == ["EPG source down: Teamarr"]


def test_nothing_without_urls_or_for_turned_off_sources(env):
    with db.session_scope() as s:
        settings_store.set_many(s, {"notify_urls": ""})
    assert alerts.check(now=NOW) == []
    with db.session_scope() as s:
        settings_store.set_many(s, {"notify_urls": "ntfy://ntfy.sh/test-topic"})
    alerts.check(now=NOW)
    update(env["ids"]["down"], enabled=False)
    assert alerts.check(now=NOW + 48 * H) == []  # turned off: no reminder, no "back"
    assert state(env["ids"]["down"]) is None


def test_downloads_record_the_outage(env):
    sid = env["ids"]["ok"]
    ingest._failed(sid, True, ValueError("broken"))
    ingest._failed(sid, True, ValueError("broken"))
    with db.session_scope() as s:
        src = s.get(Source, sid)
        assert src.fail_count == 2 and abs(src.failing_since - time.time()) < 60
        first = src.failing_since
    ingest._failed(sid, False, ValueError("a reload"))  # reloads say nothing about health
    with db.session_scope() as s:
        assert s.get(Source, sid).fail_count == 2 and s.get(Source, sid).failing_since == first
    ingest._unchanged(sid, None)
    with db.session_scope() as s:
        assert s.get(Source, sid).fail_count == 0 and s.get(Source, sid).failing_since is None


class FakeScheduler:
    def __init__(self, regular_in=None):
        self.added, self.removed = [], []
        self.regular_in = regular_in

    def get_job(self, job_id):
        from datetime import datetime, timedelta

        if job_id.startswith("source-") and self.regular_in is not None:
            return type("Job", (), {"next_run_time": datetime.now() + timedelta(seconds=self.regular_in)})()
        return None

    def add_job(self, fn, **kw):
        self.added.append((kw["id"], round((kw["next_run_time"].timestamp() - time.time()) / 60)))

    def remove_job(self, job_id):
        self.removed.append(job_id)


@pytest.mark.parametrize("failures, refresh_hours, minutes", [(1, 24, 15), (2, 24, 30), (4, 24, 120), (9, 24, 1440), (5, 1, 60)])
def test_retries_back_off_up_to_the_refresh_interval(env, monkeypatch, failures, refresh_hours, minutes):
    fake = FakeScheduler()
    monkeypatch.setattr(scheduler, "scheduler", fake)
    sid = env["ids"]["down"]
    update(sid, fail_count=failures, refresh_hours=refresh_hours)
    scheduler._schedule_retry(sid)
    assert fake.added == [(f"retry-source-{sid}", minutes)]


def test_no_retry_when_the_regular_refresh_comes_first(env, monkeypatch):
    fake = FakeScheduler(regular_in=600)
    monkeypatch.setattr(scheduler, "scheduler", fake)
    scheduler._schedule_retry(env["ids"]["down"])
    assert fake.added == []


def test_settings_and_endpoints(env, monkeypatch):
    monkeypatch.setattr(scheduler, "reschedule", lambda: None)
    from app.main import app
    client = TestClient(app)
    got = client.get("/api/settings").json()
    assert "notify_urls" not in got and got["has_notify_urls"] and got["alert_down_hours"] == 6
    info = client.get("/api/alerts").json()
    assert info["urls"] == 1 and info["services"] == ["ntfy"]
    assert client.put("/api/settings", json={"alert_down_hours": 0}).status_code == 400
    assert client.put("/api/settings", json={"alert_reminder_hours": -1}).status_code == 400
    assert client.put("/api/settings", json={"rank_style": "roman"}).status_code == 400
    r = client.put("/api/settings", json={"alert_reminder_hours": 0, "notify_urls": "  ntfy://a/b \n\n json://localhost  "})
    assert r.status_code == 200 and r.json()["alert_reminder_hours"] == 0
    assert client.get("/api/alerts").json()["urls"] == 2
    assert client.put("/api/settings", json={"notify_urls": ""}).status_code == 200  # blank keeps them
    assert client.get("/api/alerts").json()["urls"] == 2
    assert client.post("/api/alerts/test", json={}).json()["ok"]
    assert env["sent"][-1][0] == "EPG Alligator test"
    client.delete("/api/alerts/urls")
    assert client.get("/api/alerts").json()["urls"] == 0
    # Acknowledging an outage from the Sources page.
    sid, ok = env["ids"]["down"], env["ids"]["ok"]
    out = client.post(f"/api/sources/{sid}/alert/acknowledge").json()
    assert out["acknowledged"] and out["failing_since"] == NOW - 7 * H
    assert client.post(f"/api/sources/{ok}/alert/acknowledge").status_code == 400
    assert client.get("/api/sources/problems").json() == {"down": 1}
