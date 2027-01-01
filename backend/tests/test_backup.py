"""Exporting and importing the setup, and the backups folder."""

import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import backup, config, db, scheduler, settings_store
from app.models import ChannelMapping, OutputChannel, Source, TmdbTitle


set_the_jobs = scheduler.reschedule  # the real one: app_client puts a stand-in in its place


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    config.ensure_dirs()
    calls = []
    monkeypatch.setattr(scheduler, "reschedule", lambda: calls.append("reschedule"))
    monkeypatch.setattr(scheduler, "run_now", lambda fn, *a, job_id=None: calls.append(job_id))
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: calls.append("build"))
    from app.api import backup as backup_api
    from app.main import app
    monkeypatch.setattr(backup_api, "sync_channels", lambda values: calls.append(("sync", values["dispatcharr_api_key"])) or {})
    return TestClient(app), calls


def fresh_db(path):
    db.init_engine(f"sqlite:///{path}")


def a_setup(path):
    """Two sources, three channels (one by hand), a TMDB fix and some settings, with secrets."""
    fresh_db(path)
    with db.session_scope() as s:
        settings_store.set_many(s, {"guide_days": 5, "rank_style": "no", "dispatcharr_url": "http://d:9191",
                                    "dispatcharr_api_key": "KEY-1", "tmdb_api_key": "TMDB-1", "setup_complete": True,
                                    "sponsor_changes": {"removed": [], "added": ["American Conference = American"]}})
        s.add_all([Source(id=1, name="Guru", kind="url", location="http://g", priority=10, user_agent="UA"),
                   Source(id=2, name="Ganja", kind="url", location="http://j", priority=20, enabled=False)])
        s.add_all([OutputChannel(id=1, dispatcharr_id=101, uuid="u1", name="ESPN", selected=True,
                                 epg_hint={"tvg_id": "ESPN.us", "name": "ESPN", "source_url": "http://g", "source_name": "Guru"}),
                   OutputChannel(id=2, dispatcharr_id=102, uuid="u2", name="Fox Sports 2", selected=True, mapping_edited=True),
                   OutputChannel(id=3, dispatcharr_id=103, uuid="u3", name="QVC", selected=False),
                   OutputChannel(id=4, dispatcharr_id=104, name="NHL | DAL @ SEA", selected=True, present=False),
                   OutputChannel(id=5, dispatcharr_id=105, name="NHL | BOS @ NYR", selected=True, ignored="Created by Teamarr")])
        s.flush()
        s.add_all([ChannelMapping(channel_id=1, source_id=1, xmltv_id="ESPN.us", rank=0, auto=True),
                   ChannelMapping(channel_id=1, source_id=2, xmltv_id="espn", rank=1, auto=True),
                   ChannelMapping(channel_id=2, source_id=2, xmltv_id="fs2", rank=0),
                   ChannelMapping(channel_id=2, source_id=1, xmltv_id="FS2.us", rank=1),
                   ChannelMapping(channel_id=5, source_id=1, xmltv_id="NHL.BOS.NYR", rank=0)])
        s.add(TmdbTitle(key="tv|the office", title="The Office", media="tv", pin={"id": 2316, "media": "tv"}))


def state():
    with db.session_scope() as s:
        values = settings_store.get_all(s)
        sources = {x.name: (x.location, x.enabled, x.priority, x.user_agent) for x in s.scalars(select(Source))}
        names = {x.id: x.name for x in s.scalars(select(Source))}
        channels = {c.name: (c.selected, c.mapping_edited, [(names[m.source_id], m.xmltv_id) for m in c.mappings])
                    for c in s.scalars(select(OutputChannel))}
        pins = {t.key: t.pin for t in s.scalars(select(TmdbTitle)) if t.pin}
    return values, sources, channels, pins


def with_secrets(client):
    """The export with passwords and keys, which needs a login."""
    from app import auth
    from app.main import app
    with db.session_scope() as s:
        before = {k: settings_store.get(s, k) for k in ("auth_enabled",)}
        settings_store.set_many(s, {"auth_enabled": True})
    app.dependency_overrides[auth.require_user] = lambda: None
    try:
        return client.get("/api/backup/export", params={"secrets": True})
    finally:
        app.dependency_overrides.clear()
        with db.session_scope() as s:
            settings_store.set_many(s, before)


def test_passwords_are_exported_only_behind_a_login(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "j.db")
    refused = client.get("/api/backup/export", params={"secrets": True})
    assert refused.status_code == 403 and "KEY-1" not in refused.text
    assert client.get("/api/backup/export").status_code == 200
    assert "KEY-1" in with_secrets(client).text


def test_a_setup_moves_to_a_fresh_install(tmp_path, app_client):
    client, calls = app_client
    a_setup(tmp_path / "old.db")
    plain = client.get("/api/backup/export").json()
    full = with_secrets(client)
    assert "attachment" in full.headers["content-disposition"]
    full = full.json()
    assert "dispatcharr_api_key" not in plain["settings"] and "auth_password_hash" not in plain["settings"]
    assert full["settings"]["dispatcharr_api_key"] == "KEY-1" and full["secrets_included"]
    assert "setup_complete" not in full["settings"] and "session_secret" not in full["settings"]
    # QVC has nothing to keep; the old game channel is gone from Dispatcharr; Teamarr's is ignored.
    assert [c["name"] for c in full["channels"]] == ["ESPN", "Fox Sports 2"]
    assert full["channels"][0]["dispatcharr_pick"]["tvg_id"] == "ESPN.us" and "dispatcharr_pick" not in full["channels"][1]
    old = state()

    # A fresh install whose Dispatcharr sync already listed the channels (other local ids).
    fresh_db(tmp_path / "new.db")
    with db.session_scope() as s:
        s.add_all([OutputChannel(id=7, dispatcharr_id=101, name="ESPN"),
                   OutputChannel(id=8, dispatcharr_id=555, uuid="u2", name="FS2", epg_hint={"tvg_id": "fs2.us"}),
                   OutputChannel(id=9, dispatcharr_id=103, name="QVC")])
    preview = client.post("/api/backup/preview", json={"data": full, "mode": "replace"}).json()
    assert preview["sources"]["added"] == ["Guru", "Ganja"] and preview["channels"]["matched"] == 2
    assert preview["channels"]["mappings"] == 4 and preview["tmdb"]["changed"] == 1 and preview["secrets_included"]
    assert state()[1] == {}  # the preview changed nothing

    result = client.post("/api/backup/import", json={"data": full, "mode": "replace", "finish_setup": True}).json()
    assert result["safety_copy"].startswith("before-import-")
    values, sources, channels, pins = state()
    assert sources == old[1] and pins == old[3]
    with db.session_scope() as s:  # Dispatcharr's old pick comes back, but never over one Dispatcharr gave here
        hints = {c.name: (c.epg_hint or {}).get("tvg_id") for c in s.scalars(select(OutputChannel))}
    assert hints["ESPN"] == "ESPN.us" and hints["FS2"] == "fs2.us" and hints["QVC"] is None
    assert channels["ESPN"] == old[2]["ESPN"] and channels["FS2"] == old[2]["Fox Sports 2"]  # matched by uuid
    assert values["guide_days"] == 5 and values["rank_style"] == "no" and values["dispatcharr_api_key"] == "KEY-1"
    assert values["sponsor_changes"] == old[0]["sponsor_changes"] and values["setup_complete"] is True
    assert "refresh-all" in calls and "build" in calls
    assert ("sync", "KEY-1") in calls  # with the connection the file brought, before matching channels


def test_replace_and_merge(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "a.db")
    data = client.get("/api/backup/export").json()  # no secrets
    data["sources"] = [x for x in data["sources"] if x["name"] == "Guru"]
    data["channels"] = [c for c in data["channels"] if c["name"] == "ESPN"]
    data["settings"].pop("rank_style")
    data["tmdb_fixes"] = []
    with db.session_scope() as s:
        settings_store.set_many(s, {"dispatcharr_api_key": "KEY-2"})

    merged = client.post("/api/backup/import", json={"data": data, "mode": "merge"}).json()
    assert merged["sources"]["removed"] == [] and merged["channels"]["cleared"] == 0
    values, sources, channels, pins = state()
    assert set(sources) == {"Guru", "Ganja"} and values["rank_style"] == "no" and pins
    assert channels["Fox Sports 2"][0] and values["dispatcharr_api_key"] == "KEY-2"  # kept: not in the file

    replaced = client.post("/api/backup/import", json={"data": data, "mode": "replace"}).json()
    assert replaced["sources"]["removed"] == ["Ganja"] and replaced["channels"]["cleared"] == 1
    values, sources, channels, pins = state()
    assert set(sources) == {"Guru"} and values["rank_style"] == "hash" and not pins  # back to defaults
    assert channels["ESPN"] == (True, False, [("Guru", "ESPN.us")])  # Ganja's mapping went with it
    assert channels["Fox Sports 2"] == (False, False, [])
    assert channels["NHL | BOS @ NYR"] == (True, False, [("Guru", "NHL.BOS.NYR")])  # ignored: left alone
    assert values["dispatcharr_api_key"] == "KEY-2"  # secrets the file lacks are never wiped


def test_the_first_run_form_gets_the_files_dispatcharr_address(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "d.db")
    with db.session_scope() as s:
        settings_store.set_many(s, {"dispatcharr_auth_mode": "password", "dispatcharr_username": "admin"})
    data = client.get("/api/backup/export").json()
    fresh_db(tmp_path / "e.db")
    p = client.post("/api/backup/preview", json={"data": data, "mode": "replace"}).json()
    assert p["dispatcharr"] == {"reachable": False, "url": "http://d:9191", "auth_mode": "password", "username": "admin"}


def test_bad_files_and_the_login(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "b.db")
    data = with_secrets(client).json()
    for bad, says in (({"app": "other"}, "isn't an EPG Alligator"), ({**data, "format": 99}, "newer version"),
                      ({**data, "settings": {"guide_days": 50}}, "Days ahead"),
                      ({**data, "sources": [{"name": "A"}, {"name": "A"}]}, "twice")):
        r = client.post("/api/backup/preview", json={"data": bad, "mode": "replace"})
        assert r.status_code == 400 and says in r.json()["detail"], bad
    # A login without its password is never imported: it would lock everyone out.
    data["settings"].update({"auth_enabled": True, "auth_username": "me", "auth_password_hash": ""})
    client.post("/api/backup/import", json={"data": data, "mode": "merge"})
    assert state()[0]["auth_enabled"] is False


def test_backups_folder(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "c.db")
    folder = backup.folder()
    for day in range(1, 10):
        p = folder / f"auto-2026-11-{day:02d}.json"
        p.write_text("{}")
        os.utime(p, (time.time() - 86400 * (10 - day),) * 2)
    with db.session_scope() as s:
        backup.save(s, "auto")
    assert len(autos()) == 7 and "auto-2026-11-01.json" not in autos()
    listed = client.get("/api/backup/files").json()
    assert listed[0]["kind"] == "auto" and len(listed) == 7
    saved = client.get(f"/api/backup/files/{listed[0]['name']}").json()
    assert saved["app"] == "epg-alligator" and "dispatcharr_api_key" not in saved["settings"]
    assert client.get("/api/backup/files/..%2Fepg-alligator.db").status_code == 404
    assert client.get("/api/backup/files/notes.json").status_code == 404


def autos():
    return sorted(p.name for p in backup.folder().glob("auto-*.json"))


def test_automatic_backups_can_be_turned_off(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "g.db")
    assert client.get("/api/settings").json()["auto_backup"] is True
    old = backup.folder() / "auto-2026-11-01.json"  # as 0.10.0 named them
    old.write_text("{}")
    os.utime(old, (1_790_000_000,) * 2)
    assert client.put("/api/settings", json={"auto_backup": False}).status_code == 200
    scheduler.job_backup()
    assert autos() == [old.name]  # none made, and the ones there stay
    with db.session_scope() as s:
        backup.save(s, "before-import")  # these don't go by it
    assert client.get("/api/backup/export").json()["settings"]["auto_backup"] is False
    client.put("/api/settings", json={"auto_backup": True})  # on again: the missed one right away
    assert len(autos()) == 2
    scheduler.job_backup()
    assert len(autos()) == 2


NY = ZoneInfo("America/New_York")


@pytest.mark.parametrize("day, at, now, due", [
    ("daily", "03:00", (2027, 1, 1, 12, 0), (2027, 1, 1, 3, 0)),
    ("daily", "03:00", (2027, 1, 1, 3, 0), (2027, 1, 1, 3, 0)),
    ("daily", "03:00", (2027, 1, 1, 2, 59), (2026, 12, 31, 3, 0)),
    ("fri", "21:30", (2027, 1, 1, 21, 29), (2026, 12, 25, 21, 30)),  # a Friday
    ("fri", "21:30", (2027, 1, 1, 21, 30), (2027, 1, 1, 21, 30)),
    ("sun", "03:00", (2027, 1, 1, 12, 0), (2026, 12, 27, 3, 0)),
    ("daily", "01:30", (2027, 11, 7, 1, 45), (2027, 11, 7, 1, 30)),  # the clocks go back at 2:00
])
def test_when_a_backup_was_last_due(day, at, now, due):
    assert backup.last_due(day, at, "America/New_York", datetime(*now, tzinfo=NY)) == datetime(*due, tzinfo=NY)


def test_backups_follow_the_schedule(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "h.db")
    client.put("/api/settings", json={"timezone": "America/New_York", "backup_day": "mon", "backup_time": "03:00", "backup_keep": 2})
    made = []
    at = datetime(2027, 1, 1, 12, 0, tzinfo=NY)
    for _ in range(24 * 30):  # looked at every hour for 30 days
        with db.session_scope() as s:
            if name := backup.automatic(s, at):
                os.utime(backup.folder() / name, (at.timestamp(),) * 2)  # as if saved then
                made.append(f"{at:%a %d %H:%M}")
        at += timedelta(hours=1)
    assert made == ["Fri 01 12:00", "Mon 04 03:00", "Mon 11 03:00", "Mon 18 03:00", "Mon 25 03:00"]  # first the missed one
    assert autos() == ["auto-2027-01-18-030000.json", "auto-2027-01-25-030000.json"]


def test_the_schedule_is_checked_and_set(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "i.db")
    for bad in ({"backup_time": "3:00"}, {"backup_time": "24:00"}, {"backup_time": ""}, {"backup_day": "someday"}, {"update_copy_days": 3}):
        assert client.put("/api/settings", json=bad).status_code == 400, bad
    assert client.put("/api/settings", json={"backup_keep": 99}).json()["backup_keep"] == 30
    with db.session_scope() as s:
        settings_store.set_many(s, {"setup_complete": True})
    client.put("/api/settings", json={"timezone": "America/New_York", "backup_day": "sun", "backup_time": "21:05"})
    set_the_jobs()
    fires = scheduler.scheduler.get_job("backup").trigger.get_next_fire_time(None, datetime(2027, 1, 1, tzinfo=NY))
    assert fires == datetime(2027, 1, 3, 21, 5, tzinfo=NY)
    client.put("/api/settings", json={"auto_backup": False})
    set_the_jobs()
    assert scheduler.scheduler.get_job("backup") is None and scheduler.scheduler.get_job("backup-missed") is None
    scheduler.scheduler.remove_all_jobs()


SECRET_ADDRESS = "http://g/get.php?username=me&password=s3cret"


def test_backups_with_passwords_and_keys(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "k.db")
    with db.session_scope() as s:
        s.get(Source, 1).location = SECRET_ADDRESS
        s.get(OutputChannel, 1).epg_hint = {"tvg_id": "ESPN.us", "name": "ESPN", "source_url": SECRET_ADDRESS, "source_name": "Guru"}
        plain = backup.save(s, "auto", datetime(2027, 1, 1, tzinfo=NY))
    assert client.put("/api/settings", json={"backup_secrets": True}).status_code == 200
    with db.session_scope() as s:
        full = backup.save(s, "auto", datetime(2027, 1, 2, tzinfo=NY))
    assert {f["name"]: f["secrets"] for f in client.get("/api/backup/files").json() if f["name"] in (plain, full)} == {plain: False, full: True}

    def without_time(r):
        return {k: v for k, v in r.json().items() if k != "exported_at"}

    # Without a login neither gives out a password: both are what an export without them is.
    export = client.get("/api/backup/export")
    assert "s3cret" not in export.text and "ESPN.us" in export.text
    for name in (plain, full):
        r = client.get(f"/api/backup/files/{name}")
        assert "s3cret" not in r.text and "KEY-1" not in r.text and r.json()["secrets_included"] is False
    assert without_time(client.get(f"/api/backup/files/{full}")) == without_time(export)

    # With one, the one saved with them has them, as an export does.
    from app import auth
    from app.main import app
    app.dependency_overrides[auth.require_user] = lambda: None
    with db.session_scope() as s:
        settings_store.set_many(s, {"auth_enabled": True})
    r = client.get(f"/api/backup/files/{full}")
    assert "s3cret" in r.text and "KEY-1" in r.text
    assert "s3cret" not in client.get(f"/api/backup/files/{plain}").text
    app.dependency_overrides.clear()
    with db.session_scope() as s:
        settings_store.set_many(s, {"auth_enabled": False})


def test_restoring_a_backup_brings_everything_back(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "l.db")
    with db.session_scope() as s:
        s.get(Source, 1).location = SECRET_ADDRESS
        settings_store.set_many(s, {"backup_secrets": True})
        name = backup.save(s, "auto")
    with db.session_scope() as s:
        settings_store.set_many(s, {"dispatcharr_api_key": "KEY-9"})
        s.delete(s.get(Source, 1))
    body = {"file": name, "mode": "replace"}
    assert client.post("/api/backup/preview", json=body).json()["secrets_included"] is True
    assert client.post("/api/backup/import", json=body).status_code == 200
    with db.session_scope() as s:
        assert settings_store.get(s, "dispatcharr_api_key") == "KEY-1"
        assert s.scalar(select(Source.location).where(Source.name == "Guru")) == SECRET_ADDRESS
    (backup.folder() / "auto-2026-01-01.json").write_text("{half")
    for bad in ("auto-2020-01-01.json", "../k.db", "before-0.10.0-2026-12-30.db", "auto-2026-01-01.json"):
        assert client.post("/api/backup/import", json={"file": bad}).status_code == 400, bad
    assert client.post("/api/backup/import", json={}).status_code == 400
    assert client.get("/api/backup/files/auto-2026-01-01.json").status_code == 400


def test_a_pick_without_its_password_gets_it_back(tmp_path, app_client):
    client, _ = app_client
    a_setup(tmp_path / "m.db")
    hint = {"tvg_id": "ESPN.us", "name": "ESPN", "source_url": SECRET_ADDRESS, "source_name": "Guru"}
    with db.session_scope() as s:
        s.get(Source, 1).location = SECRET_ADDRESS
        s.get(OutputChannel, 1).epg_hint = hint
    data = client.get("/api/backup/export").json()
    with db.session_scope() as s:
        s.get(OutputChannel, 1).epg_hint = None
    assert client.post("/api/backup/import", json={"data": data}).status_code == 200
    with db.session_scope() as s:
        assert s.get(OutputChannel, 1).epg_hint == hint


def test_files_and_names_from_before_the_rename(tmp_path, app_client, monkeypatch):
    client, _ = app_client
    a_setup(tmp_path / "f.db")
    with db.session_scope() as s:
        settings_store.set_many(s, {"dispatcharr_epg_source_name": "EPG Aggregator"})
    data = client.get("/api/backup/export").json()
    data["app"] = "epg-aggregator"  # a file saved under the old name
    assert client.post("/api/backup/import", json={"data": data, "mode": "merge"}).status_code == 200
    assert state()[0]["dispatcharr_epg_source_name"] == "EPG Alligator"  # the old default follows the new name
    with db.session_scope() as s:
        settings_store.set_many(s, {"dispatcharr_epg_source_name": "My Guide"})
        settings_store.rename_old_defaults(s)
    assert state()[0]["dispatcharr_epg_source_name"] == "My Guide"  # a chosen name stays


def test_the_old_database_is_renamed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "epg-alligator.db")
    db.init_engine(f"sqlite:///{tmp_path / 'epg-aggregator.db'}")
    with db.session_scope() as s:
        settings_store.set_many(s, {"guide_days": 4})
    db.engine.dispose()
    db.init_engine()
    assert not (tmp_path / "epg-aggregator.db").exists() and (tmp_path / "epg-alligator.db").exists()
    with db.session_scope() as s:
        assert settings_store.get(s, "guide_days") == 4
