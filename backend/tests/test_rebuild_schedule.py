"""The guide's rebuild schedule: a cron expression, read the way cron reads it, in the guide's
time zone; old "every N minutes" settings become one; a build just made can skip the next."""

import time
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app import backup, cron, db, pipeline, scheduler, settings_store
from app.api.system import check_settings, cron_preview
from app.models import BuildRun, Setting

NOW = datetime(2026, 12, 6, 17, 0, tzinfo=timezone.utc)  # a Sunday, noon in New York


def runs(expr, tz="America/New_York", count=3):
    return [t.strftime("%a %H:%M") for t in cron.next_runs(cron.check(expr, tz), tz, count, after=NOW)]


def test_read_as_cron_reads_it():
    assert runs("15 * * * *") == ["Sun 12:15", "Sun 13:15", "Sun 14:15"]
    assert runs("0 6 * * 0") == ["Sun 06:00"] * 3  # Sunday, not Monday as APScheduler counts
    assert runs("0 6 * * 7", count=1) == ["Sun 06:00"]
    assert runs("0 6 * * 1-5") == ["Mon 06:00", "Tue 06:00", "Wed 06:00"]
    assert runs("0 6 * * 5-7") == ["Fri 06:00", "Sat 06:00", "Sun 06:00"]
    assert runs("0 6 * * */2") == ["Tue 06:00", "Thu 06:00", "Sat 06:00"]  # 0, 2, 4, 6
    assert runs("0 6 * * MON,wednesday", count=2) == ["Mon 06:00", "Wed 06:00"]
    assert runs("0  */2 * *  *") == ["Sun 12:00", "Sun 14:00", "Sun 16:00"]  # spacing doesn't matter


def test_in_the_guides_time_zone():
    (first,) = cron.next_runs("0 6 * * *", "America/New_York", 1, after=NOW)
    assert first.astimezone(timezone.utc).hour == 11  # 6 AM in New York in December


@pytest.mark.parametrize("expr, why", [
    ("", "five parts"),
    ("0 * * *", "five parts"),
    ("*/2 * * * *", "more often than every 5 minutes"),
    ("0,3 * * * *", "more often than every 5 minutes"),
    ("0 0 1 * 1", "not both"),
    ("0 6 * * 8", "0–7"),
    ("0 6 * * funday", "day of the week"),
    ("61 * * * *", "can run"),
    ("0 0 31 2 *", "never runs"),
])
def test_unusable_schedules_say_why(expr, why):
    with pytest.raises(cron.CronError, match=why):
        cron.check(expr, "UTC")


def test_a_rare_schedule_is_fine():
    assert cron.check("0 0 29 2 *", "UTC") == "0 0 29 2 *"  # leap days: runs only every four years


def test_old_minutes_become_a_schedule():
    assert [cron.from_minutes(m) for m in (5, 30, 60, 120, 180, 360, 1440, 45, 2000, None)] == [
        "*/5 * * * *", "*/30 * * * *", "0 * * * *", "0 */2 * * *", "0 */3 * * *", "0 */6 * * *",
        "0 0 * * *", "0 * * * *", "0 0 * * *", "0 * * * *"]


def test_saved_minutes_are_converted_once(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'a.db'}")
    with db.session_scope() as s:
        s.add(Setting(key="build_interval_minutes", value=120))
    db.init_engine(f"sqlite:///{tmp_path / 'a.db'}")  # the next start converts it
    with db.session_scope() as s:
        assert s.get(Setting, "build_interval_minutes") is None
        assert settings_store.get(s, "build_cron") == "0 */2 * * *"


def test_a_backup_from_before_brings_its_schedule(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'b.db'}")
    data = {"app": backup.APP, "format": 1, "settings": {"build_interval_minutes": 360}}
    with db.session_scope() as s:
        out = backup.apply(s, data, "merge", check_settings)
        assert settings_store.get(s, "build_cron") == "0 */6 * * *"
        assert not out["warnings"]  # not "a setting this version doesn't know"


def test_saving_checks_the_schedule():
    assert check_settings({"build_cron": " 15  * * * * ", "timezone": "UTC"})["build_cron"] == "15 * * * *"
    with pytest.raises(HTTPException) as exc:
        check_settings({"build_cron": "*/1 * * * *", "timezone": "UTC"})
    assert "Rebuild schedule" in exc.value.detail


def test_the_settings_page_preview(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'c.db'}")
    good = cron_preview("0 * * * *", "UTC")
    assert good["ok"] and len(good["next"]) == 3 and good["next"][1] - good["next"][0] == 3600
    bad = cron_preview("nope", "UTC")
    assert not bad["ok"] and "five parts" in bad["error"] and bad["next"] == []


@pytest.fixture
def timer(tmp_path, monkeypatch):
    db.init_engine(f"sqlite:///{tmp_path / 'd.db'}")
    asked = []
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: asked.append(kw))
    return asked


def test_a_scheduled_build_right_after_another_is_skipped(timer):
    with db.session_scope() as s:
        s.add(BuildRun(started_at=int(time.time()) - 400, finished_at=int(time.time()) - 300, status="ok", warnings=[]))
    scheduler._job_build_on_timer()
    assert timer == []  # built 5 minutes ago
    with db.session_scope() as s:
        settings_store.set_many(s, {"skip_build_if_recent": False})
    scheduler._job_build_on_timer()
    assert len(timer) == 1  # always on schedule


def test_an_older_build_doesnt_skip_it(timer):
    with db.session_scope() as s:
        s.add(BuildRun(started_at=int(time.time()) - 2000, finished_at=int(time.time()) - 1800, status="ok", warnings=[]))
    scheduler._job_build_on_timer()
    assert len(timer) == 1


def test_a_running_build_skips_it(timer, monkeypatch):
    monkeypatch.setattr(pipeline, "is_running", lambda: True)
    scheduler._job_build_on_timer()
    assert timer == []


def test_the_schedule_is_what_the_scheduler_runs(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'e.db'}")
    with db.session_scope() as s:
        settings_store.set_many(s, {"setup_complete": True, "build_cron": "30 */4 * * *", "timezone": "America/New_York"})
    scheduler.reschedule()
    try:
        job = scheduler.scheduler.get_job("build-interval")
        nxt = job.trigger.get_next_fire_time(None, NOW)
        assert (nxt.hour, nxt.minute, str(nxt.tzinfo)) == (12, 30, "America/New_York")
    finally:
        for j in scheduler.scheduler.get_jobs():
            j.remove()
