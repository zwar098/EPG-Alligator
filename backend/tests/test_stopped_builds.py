"""A build a restart cut short is marked stopped at startup, not left "running" forever."""

from app import db, pipeline
from app.api.activity import activity
from app.models import BuildRun


def test_a_restart_marks_unfinished_builds_stopped(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'builds.db'}")
    with db.session_scope() as s:
        s.add(BuildRun(started_at=100, finished_at=110, status="ok", programmes=10, warnings=[]))
        s.add(BuildRun(started_at=200, status="running", warnings=[]))  # the app restarted during it
    assert pipeline.mark_stopped() == 1
    assert pipeline.mark_stopped() == 0  # once
    with db.session_scope() as s:
        runs = s.query(BuildRun).order_by(BuildRun.id).all()
        assert [r.status for r in runs] == ["ok", "stopped"]
        assert runs[1].message == pipeline.STOPPED_MESSAGE and runs[1].finished_at is None
        # The guide is still the last finished build's: that's what the activity panel shows.
        assert activity(s)["last_build"]["id"] == runs[0].id
