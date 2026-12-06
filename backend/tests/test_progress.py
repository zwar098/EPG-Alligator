"""The progress registry behind the activity indicator."""

import pytest

from app import progress


def setup_function():
    progress.reset()


def test_nested_tasks_report_to_the_right_place():
    with progress.track("reload-sources", "Reloading sources"):
        progress.update(stage="Reloading sources", done=0, total=2, unit="sources")
        with progress.track("reload-source-1", "Reloading A", parent="reload-sources"):
            progress.update(stage="Reading", done=50, total=100, unit="bytes")
            running = {t["key"]: t for t in progress.snapshot()["running"]}
            assert running["reload-source-1"]["done"] == 50 and running["reload-source-1"]["parent"] == "reload-sources"
            assert running["reload-sources"]["total"] == 2
            progress.set_result(message="3 channels")
        progress.update(done=1, key="reload-sources")
    snap = progress.snapshot()
    assert snap["running"] == []
    assert [t["key"] for t in snap["recent"]] == ["reload-sources", "reload-source-1"]
    assert snap["recent"][1]["message"] == "3 channels" and snap["recent"][1]["ok"] is True


def test_a_new_stage_resets_the_counts():
    with progress.track("build", "Building"):
        progress.update(stage="Merging channels", done=10, total=20, unit="channels")
        progress.update(stage="Writing the guide file")
        task = progress.snapshot()["running"][0]
        assert (task["stage"], task["done"], task["total"]) == ("Writing the guide file", None, None)


def test_failures_are_recorded():
    with pytest.raises(RuntimeError):
        with progress.track("build", "Building"):
            raise RuntimeError("disk full")
    with progress.track("refresh-source-2", "Updating B"):
        progress.set_result(ok=False, message="HTTP 503")
    recent = progress.snapshot()["recent"]
    assert (recent[0]["ok"], recent[0]["message"]) == (False, "HTTP 503")
    assert (recent[1]["ok"], recent[1]["message"]) == (False, "disk full")


def test_updates_outside_a_task_are_ignored():
    progress.update(stage="Downloading", done=1)  # e.g. a refresh run directly by a test
    assert progress.snapshot()["running"] == []
