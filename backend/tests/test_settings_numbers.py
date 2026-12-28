"""Numbers on the Settings page, uploaded guide files, and what the Dashboard counts."""

import time

import pytest
from fastapi.testclient import TestClient

from app import db, scheduler, settings_store
from app.models import OutputChannel, Source
from app.sources.ingest import guide_window


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app.main import app

    db.init_engine(f"sqlite:///{tmp_path / 'numbers.db'}")
    for name in ("reschedule", "request_build", "run_now"):
        monkeypatch.setattr(scheduler, name, lambda *a, **k: None)
    return TestClient(app)


def test_no_past_hours_means_none(client):
    assert client.put("/api/settings", json={"guide_past_hours": 0}).json()["guide_past_hours"] == 0
    assert abs(guide_window()[0] - time.time()) < 5
    with db.session_scope() as s:
        settings_store.set_many(s, {"guide_past_hours": None})
    assert abs(guide_window()[0] - (time.time() - 6 * 3600)) < 5


def test_numbers_outside_their_limits_get_the_nearest(client):
    sent = {"guide_past_hours": 900, "dispatcharr_sync_minutes": 1, "title_similarity": 300, "min_overlap": 0,
            "min_gap_fill_minutes": 0}
    now = client.put("/api/settings", json=sent).json()
    assert {k: now[k] for k in sent} == {"guide_past_hours": 48, "dispatcharr_sync_minutes": 5, "title_similarity": 100,
                                         "min_overlap": 0.01, "min_gap_fill_minutes": 1}


@pytest.mark.parametrize("bad", [None, "lots", "nan", True])
@pytest.mark.parametrize("key", ["guide_days", "guide_past_hours", "min_overlap"])
def test_a_number_that_isnt_one_is_refused(client, key, bad):
    assert client.put("/api/settings", json={key: bad}).status_code == 400


def test_an_upload_never_replaces_a_file_a_source_reads(client):
    def upload(text):
        return client.post("/api/sources/upload", files={"file": ("guide.xml.gz", text)}).json()["path"]

    first = upload(b"one")
    assert upload(b"one again") == first  # nothing reads it yet
    with db.session_scope() as s:
        s.add(Source(name="A", kind="file", location=first))
    second = upload(b"two")
    assert second != first and second.endswith("guide-2.xml.gz")
    assert open(first, "rb").read() == b"one again" and open(second, "rb").read() == b"two"


def test_the_dashboard_doesnt_count_channels_dispatcharr_lost(client):
    with db.session_scope() as s:
        s.add_all([OutputChannel(dispatcharr_id=1, name="A", selected=True),
                   OutputChannel(dispatcharr_id=2, name="Gone", selected=True, present=False)])
    assert client.get("/api/dashboard").json()["selected_channels"] == 1
