"""Things going wrong partway: guides without listings, downloads that never end, restarts, a full disk."""

import errno
import http.server
import sqlite3
import threading
import time
import zlib

import httpx
import pytest
from sqlalchemy.exc import OperationalError
from .test_build_queue import queue, run_queued  # noqa: F401
from .test_cut_off import HOUR, guide, source, state  # noqa: F401

from app import db, errors, scheduler
from app.models import Source, SourceChannel
from app.sources import ingest
from app.sources.ingest import NO_LISTINGS, Outcome, refresh_source

DAY = 24 * HOUR


def channels(sid):
    with db.session_scope() as s:
        return sorted(c.xmltv_id for c in s.query(SourceChannel).filter(SourceChannel.source_id == sid))


def names_only(*ids):
    return "<tv>" + "".join(f'<channel id="{c}"><display-name>{c}</display-name></channel>' for c in ids) + "</tv>"


@pytest.mark.parametrize("bad", ["names", "old"])
def test_a_guide_without_current_listings_doesnt_replace_a_good_one(source, bad):  # noqa: F811
    sid, path, base = source
    path.write_text(guide({"a": "News", "b": "Film"}, base))
    refresh_source(sid)
    path.write_text(names_only("x") if bad == "names" else guide({"x": "Last year"}, base - 365 * DAY))
    assert refresh_source(sid, map_channels=lambda: 0) is Outcome.FAILED
    status, error, failing, complete, titles = state(sid)
    assert status == "error" and failing and error.startswith(NO_LISTINGS) and "Still using" in error
    assert titles == ["Film", "News"] and complete and channels(sid) == ["a", "b"]  # its channel list too
    assert refresh_source(sid, map_channels=lambda: 0, force=True) is Outcome.FAILED  # forced: the same

    path.write_text(guide({"a": "News 2", "b": "Film 2"}, base))
    assert refresh_source(sid) is Outcome.LOADED
    assert state(sid) == ("ok", None, None, True, ["Film 2", "News 2"])


def test_once_the_good_copy_runs_out_it_stays_failing(source):  # noqa: F811
    sid, path, base = source
    path.write_text(guide({"a": "News"}, base))
    refresh_source(sid)
    path.write_text(names_only("a"))
    refresh_source(sid)
    with db.session_scope() as s:
        s.get(Source, sid).data_end = int(time.time()) - 60
    for _ in range(2):  # the same file again isn't "unchanged, all fine"
        assert refresh_source(sid) is Outcome.LOADED
        status, error, failing, _, _ = state(sid)
        assert status == "error" and failing and "run out" in error


def test_a_guide_that_has_nothing_on_isnt_failing(source):  # noqa: F811
    sid, path, _ = source
    path.write_text(names_only("a"))
    assert refresh_source(sid) is Outcome.LOADED and state(sid)[0] == "ok"


def test_a_new_address_without_listings_is_used(source, tmp_path):  # noqa: F811
    sid, path, base = source
    path.write_text(guide({"a": "News"}, base))
    refresh_source(sid)
    other = tmp_path / "other.xml"
    other.write_text(names_only("z"))
    with db.session_scope() as s:
        s.get(Source, sid).location = str(other)
    assert refresh_source(sid) is Outcome.LOADED and channels(sid) == ["z"]


def test_a_trickling_download_is_stopped(tmp_path, monkeypatch):
    class Trickle(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"<tv>")
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Trickle)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(ingest, "DOWNLOAD_LIMIT_SECONDS", 0.3)
    began = time.monotonic()
    try:
        with pytest.raises(ingest.TooSlow, match="stopped after"):
            ingest._download(f"http://127.0.0.1:{server.server_port}/x", tmp_path / "x", None, {})
    finally:
        server.shutdown()
        server.server_close()
    assert time.monotonic() - began < 3


def test_a_restart_during_a_download(source):  # noqa: F811
    sid, path, base = source
    with db.session_scope() as s:
        s.get(Source, sid).status = "fetching"
        s.add(Source(name="Off", kind="file", location="x", enabled=False, status="fetching", last_success_at=5))
        s.add(Source(name="Fine", kind="file", location="y", status="ok", last_success_at=5))
    assert ingest.recover_interrupted() == [sid]  # not the disabled one
    assert state(sid)[:2] == ("error", "The download was interrupted by a restart")  # it never worked
    path.write_text(guide({"a": "News"}, base))
    refresh_source(sid)
    with db.session_scope() as s:
        assert {x.name: x.status for x in s.query(Source)}["Off"] == "ok"
        s.get(Source, sid).status = "fetching"
    assert ingest.recover_interrupted() == [sid] and state(sid)[:2] == ("ok", None)
    assert ingest.recover_interrupted() == []


def test_a_build_stops_waiting_for_a_slow_source(queue):  # noqa: F811
    with scheduler.source_work():
        scheduler.request_build(delay=0, changed=False)
        run_queued(queue)
        assert queue.builds == [] and scheduler.pending()
        queue.jobs.pop("build-waited")()  # 2 minutes later
        assert queue.builds == [1] and scheduler.pending() == []
    assert queue.jobs == {}  # that build has it all: none follows when the source ends


def test_a_build_whose_sources_finish_doesnt_run_twice(queue):  # noqa: F811
    with scheduler.source_work():
        scheduler.request_build(delay=0, changed=False)
        run_queued(queue)
        late = queue.jobs["build-waited"]
    assert "build-waited" not in queue.jobs
    late()  # it was just starting
    assert queue.builds == []
    run_queued(queue)
    assert queue.builds == [1]


def test_errors_in_plain_words():
    say = errors.describe
    assert say(OSError(errno.ENOSPC, "No space left on device")) == errors.DISK_FULL
    full = OperationalError("INSERT", {}, sqlite3.OperationalError("database or disk is full"))
    assert say(full) == errors.DISK_FULL
    assert "cut off" in say(httpx.RemoteProtocolError("peer closed connection without sending complete message body"))
    assert "damaged" in say(zlib.error("Error -3 while decompressing data"))
    assert "find the server" in say(httpx.ConnectError("[Errno -2] Name or service not known"))
    assert "refused" in say(httpx.ConnectError("[Errno 111] Connection refused"))
