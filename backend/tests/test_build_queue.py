"""The build queue: builds wait for source updates, and follow a running build only for changes it
didn't see."""

import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from apscheduler.jobstores.base import JobLookupError

from app import pipeline, scheduler
from app.sources import ingest
from app.sources.ingest import Outcome


class FakeScheduler:
    def __init__(self):
        self.jobs = {}

    def add_job(self, fn, *args, id=None, next_run_time=None, replace_existing=False, **kw):
        self.jobs[id] = fn

    def remove_job(self, job_id):
        if job_id not in self.jobs:
            raise JobLookupError(job_id)
        del self.jobs[job_id]

    def get_job(self, job_id):
        return None


@pytest.fixture
def queue(monkeypatch):
    fake = FakeScheduler()
    monkeypatch.setattr(scheduler, "scheduler", fake)
    monkeypatch.setattr(scheduler, "_busy", 0)
    monkeypatch.setattr(scheduler, "_waiting", False)
    monkeypatch.setattr(scheduler, "_changed_at", None)
    monkeypatch.setattr(scheduler, "session_scope", nullcontext)
    monkeypatch.setattr(scheduler, "settings_store", SimpleNamespace(get=lambda s, k: False))
    builds = []
    during = []  # things to do while the fake build runs

    def build():
        pipeline._inputs.clear()
        pipeline._inputs.update({"settings_at": time.time(), "saves": ingest.saves()})
        builds.append(1)
        for step in during:
            step()
        return 1

    monkeypatch.setattr(pipeline, "build", build)
    return SimpleNamespace(jobs=fake.jobs, builds=builds, during=during)


def run_queued(q):
    """Run the queued build job, as the scheduler would when it's due."""
    q.jobs.pop("build-soon")()


def test_a_build_waits_for_source_updates(queue):
    with scheduler.source_work():
        scheduler.request_build(delay=0, changed=False)
        run_queued(queue)
        assert queue.builds == []  # an update is going on
        assert scheduler.pending() == [{"id": "build-soon", "label": "Rebuild the guide after the source updates", "at": None}]
        with scheduler.source_work():  # another one starts before the first ends
            pass
        assert "build-soon" not in queue.jobs
    assert "build-soon" in queue.jobs  # all done: the build is queued
    run_queued(queue)
    assert queue.builds == [1] and scheduler.pending() == []


def test_requests_during_a_build_dont_build_again(queue):
    queue.during.append(lambda: scheduler.request_build(delay=0, changed=False))  # Build now, the timer
    scheduler.request_build(delay=0)
    run_queued(queue)
    assert queue.builds == [1] and "build-soon" not in queue.jobs


def test_a_change_the_build_didnt_see_builds_again(queue, monkeypatch):
    def save():
        monkeypatch.setattr(ingest, "_saves", ingest._saves + 1)  # a source saved after the build read sources

    queue.during.append(save)
    scheduler.request_build(delay=0, changed=False)
    run_queued(queue)
    assert "build-soon" in queue.jobs  # one more build follows
    queue.during.clear()
    run_queued(queue)
    assert queue.builds == [1, 1] and "build-soon" not in queue.jobs

    queue.during.append(lambda: scheduler.request_build(delay=2))  # formats saved during the build
    scheduler.request_build(delay=0, changed=False)
    run_queued(queue)
    assert "build-soon" in queue.jobs


def test_a_change_made_before_the_build_is_in_it(queue):
    scheduler.request_build(delay=30)  # a format saved; then the build starts sooner (Build now)
    scheduler.request_build(delay=0, changed=False)
    run_queued(queue)
    assert queue.builds == [1] and "build-soon" not in queue.jobs


def test_a_running_build_drops_queued_requests(queue, monkeypatch):
    monkeypatch.setattr(pipeline, "is_running", lambda: True)
    scheduler.request_build(delay=0, changed=False)
    run_queued(queue)
    assert queue.builds == []


def test_update_while_already_updating_is_skipped(monkeypatch):
    lock = ingest._locks[999]
    lock.acquire()
    after = []
    monkeypatch.setattr(scheduler, "_source_names", lambda ids=None: {999: "Test"})
    monkeypatch.setattr(scheduler, "_after_download", lambda sid, outcome: after.append(outcome))
    try:
        assert scheduler._load(999, True) is Outcome.BUSY
    finally:
        lock.release()
    assert after == []  # no retry, no alert check
    assert Outcome.BUSY  # not a failure

