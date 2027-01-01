"""Updating a database an older release made (tests/old_setups), and the copy kept from before."""

import gzip
import logging
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import auth, backup, config, db, logos, pipeline, settings_store, updates
from app.models import BuildRun, OutputChannel

OLD = sorted((Path(__file__).parent / "old_setups").glob("*.db.gz"))
VERSIONS = [p.name.removesuffix(".db.gz") for p in OLD]


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "epg-alligator.db")
    monkeypatch.setattr(config, "APP_VERSION", "99.0.0")
    monkeypatch.setattr(updates, "problem", None)
    yield tmp_path
    db.engine and db.engine.dispose()


def put(version, path):
    path.write_bytes(gzip.decompress((Path(__file__).parent / "old_setups" / f"{version}.db.gz").read_bytes()))


def contents(path, tables=None):
    """Every table's rows, and how the tables were made."""
    with closing(sqlite3.connect(path)) as conn:
        made = dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'"))
        return {t: (sql, sorted(map(repr, conn.execute(f'SELECT * FROM "{t}"')))) for t, sql in made.items()
                if tables is None or t in tables}


def copies(folder):
    return sorted(p.name for p in (folder / "backups").glob("before-*"))


# ------------------------------------------------------------------ what an update keeps


def test_there_are_old_setups_to_try():
    assert len(VERSIONS) >= 6 and "0.1.0" in VERSIONS


@pytest.mark.parametrize("version", VERSIONS)
def test_everything_carries_over(data, version):
    put(version, config.DB_PATH)
    db.init_engine()
    with db.session_scope() as s:
        out = backup.export(s, include_secrets=True)
        password = settings_store.get(s, "auth_password_hash")
    got = out["settings"]
    assert {k: got[k] for k in ("dispatcharr_url", "dispatcharr_api_key", "guide_days", "merge_mode", "tmdb_language", "timezone",
                                "public_base_url", "build_cron", "own_team_names", "auth_enabled", "auth_username")} == {
        "dispatcharr_url": "http://mock-dispatcharr:9191", "dispatcharr_api_key": "test-key", "guide_days": 5,
        "merge_mode": "majority", "tmdb_language": "en-GB", "timezone": "America/New_York",
        "public_base_url": "http://epg-alligator:8080", "build_cron": "0 */2 * * *",
        "own_team_names": "Bama = Alabama Crimson Tide", "auth_enabled": True, "auth_username": "tester"}
    assert got["rules_off"] == ["espn_encore", "espn_teams"]
    assert auth.verify_password("made-up-for-tests", password)
    assert next(t for t in got["formats"]["types"] if t["id"] == "news")["templates"]["title"] == "My news: {title}"
    assert [(x["name"], x["time_offset_minutes"], x["enabled"]) for x in out["sources"]] == [
        ("Source a", 0, True), ("Source b", 0, True), ("Source c", 60, True)]
    channels = {c["name"]: c for c in out["channels"]}
    assert {n for n, c in channels.items() if c["selected"]} == {"ESPN", "US: CNN HD", "HBO East"}
    assert channels["ESPN"]["manual"] and [m["xmltv_id"] for m in channels["ESPN"]["mappings"]] == ["I206.espn", "ESPN.us"]
    assert {m["source"] for m in channels["US: CNN HD"]["mappings"]} == {"Source a", "Source b", "Source c"}
    assert [(f["key"], f["pin"]) for f in out["tmdb_fixes"]] == [("tv|hannity", {"id": 1399, "media": "tv"})]
    if version != "0.1.0":  # logos came later
        assert channels["US: CNN HD"]["logo"] == {"kind": "url", "url": "http://logos.test/cnn.png"}


@pytest.mark.parametrize("version", VERSIONS)
def test_the_guide_is_still_made(data, version):
    put(version, config.DB_PATH)
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        window = conn.execute("SELECT min(start), max(stop) FROM source_programmes").fetchone()
    db.init_engine()
    with db.session_scope() as s:
        values = settings_store.get_all(s)
    made = pipeline.make(values, window, [])
    assert len({r["channel_id"] for r in made.rows}) == 3 and len(made.rows) > 100
    assert any("My news: " in str(r) for r in made.rows)  # the user's own format


# ------------------------------------------------------------------ the copy


@pytest.mark.parametrize("version", ["0.1.0", "0.9.0"])
def test_the_copy_is_the_database_from_before(data, version):
    put(version, config.DB_PATH)
    before = contents(config.DB_PATH)
    db.init_engine()
    (name,) = copies(data)
    assert re.fullmatch(r"before-99\.0\.0-\d{4}-\d\d-\d\d\.db", name)
    after = contents(data / "backups" / name)
    assert after.keys() == before.keys()
    for table, (sql, rows) in before.items():
        assert after[table][0] == sql  # the older version's tables, not this one's
        assert after[table][1] == ([] if table == "output_programmes" else rows), table
    with closing(sqlite3.connect(data / "backups" / name)) as conn:
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL").fetchone()[0] > 0


def test_going_back_and_updating_again(data):
    put("0.9.0", config.DB_PATH)
    db.init_engine()
    db.engine.dispose()
    (name,) = copies(data)
    for f in data.glob("epg-alligator.db*"):
        f.unlink()
    (data / "backups" / name).rename(config.DB_PATH)
    db.init_engine()
    with db.session_scope() as s:
        assert settings_store.get(s, "own_team_names") == "Bama = Alabama Crimson Tide"
        assert s.scalar(select(OutputChannel).where(OutputChannel.name == "ESPN")).mapping_edited


def test_a_copy_only_when_the_version_changes(data, monkeypatch):
    db.init_engine()
    assert copies(data) == []  # a new install has nothing to copy
    db.engine.dispose()
    db.init_engine()
    assert copies(data) == []
    for version in ("99.1.0", "dev · abc1234", "99.1.0", "99.2.0"):
        db.engine.dispose()
        monkeypatch.setattr(config, "APP_VERSION", version)
        db.init_engine()
        db.engine.dispose()
        db.init_engine()  # a restart
    assert len(copies(data)) == updates.KEEP
    listed = {f["updated_to"]: f["version"] for f in backup.files() if f["kind"] == "before-update"}
    assert listed["99.2.0"] == "99.1.0" and listed["dev-abc1234"] == "99.1.0"


def test_a_copy_when_the_same_version_adds_a_column(data):
    put("0.1.0", config.DB_PATH)
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        conn.execute("INSERT INTO settings VALUES ('app_version', '\"99.0.0\"')")
        conn.commit()
    db.init_engine()
    assert len(copies(data)) == 1


def test_changes_not_yet_moved_into_the_database_file_are_copied(data):
    put("0.9.0", config.DB_PATH)
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("UPDATE settings SET value = '6' WHERE key = 'guide_days'")
        conn.commit()
        updates.copy_before({})  # as after a crash: the change is only in the -wal file
    with closing(sqlite3.connect(data / "backups" / copies(data)[0])) as conn:
        assert conn.execute("SELECT value FROM settings WHERE key = 'guide_days'").fetchone()[0] in (6, "6")


# ------------------------------------------------------------------ when something fails


def test_without_a_copy_the_app_starts_and_says_so(data, monkeypatch):
    put("0.9.0", config.DB_PATH)

    def full(conn):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(updates, "_copy", full)
    db.init_engine()
    from app.main import app
    with db.session_scope() as s:
        settings_store.set_many(s, {"auth_enabled": False})
    client = TestClient(app)
    monkeypatch.setattr(updates, "problem", None)  # after a restart it's still known
    assert client.get("/api/dashboard").json()["update_problem"] == {"version": "99.0.0", "error": "the disk is nearly full"}
    assert client.post("/api/update-problem/dismiss").status_code == 200
    assert client.get("/api/dashboard").json()["update_problem"] is None
    assert not {"app_version", "update_problem"} & client.get("/api/settings").json().keys()


def test_a_failed_copy_leaves_nothing_behind(data, monkeypatch):
    put("0.9.0", config.DB_PATH)
    with closing(sqlite3.connect(config.DB_PATH)) as conn:  # damaged partway through
        size = conn.execute("PRAGMA page_size").fetchone()[0]
        page = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'source_channels'").fetchone()[0]
    raw = bytearray(config.DB_PATH.read_bytes())
    raw[(page - 1) * size:page * size] = b"\xff" * size
    config.DB_PATH.write_bytes(raw)
    assert updates.copy_before({}) is None and updates.problem["version"] == "99.0.0"
    assert list((data / "backups").iterdir()) == []


@pytest.mark.parametrize("version", ["0.1.0", "0.9.0"])
def test_an_update_that_fails_changes_nothing(data, monkeypatch, caplog, version):
    put(version, config.DB_PATH)
    before = contents(config.DB_PATH)
    real = settings_store.rename_old_defaults

    def fails(s):
        real(s)
        raise RuntimeError("stopped partway")

    monkeypatch.setattr(settings_store, "rename_old_defaults", fails)
    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
        db.init_engine()
    db.engine.dispose()
    assert contents(config.DB_PATH) == before
    assert "It's unchanged" in caplog.text
    monkeypatch.setattr(settings_store, "rename_old_defaults", real)
    db.init_engine()  # and the next try works
    with db.session_scope() as s:
        assert settings_store.get(s, "app_version") == "99.0.0"


def test_a_copy_never_takes_the_last_of_the_space(data, monkeypatch):
    put("0.9.0", config.DB_PATH)
    monkeypatch.setattr(updates, "KEEP_FREE", 1 << 60)
    db.init_engine()
    assert copies(data) == [] and updates.problem["error"] == "the disk is nearly full"


# ------------------------------------------------------------------ keeping them no longer than needed

DAY = 86400


def test_old_copies_go_once_the_new_version_has_made_a_guide(data):
    put("0.9.0", config.DB_PATH)
    db.init_engine()
    now = time.time()
    for age, version in ((40, "98.0.0"), (31, "98.1.0"), (29, "99.0.0")):
        path = data / "backups" / f"before-{version}-2027-01-01.db"
        path.write_bytes(b"x")
        os.utime(path, (now - age * DAY,) * 2)
    for real in (data / "backups").glob(f"before-99.0.0-{datetime.now():%Y}-*.db"):
        if real.name != "before-99.0.0-2027-01-01.db":
            real.unlink()

    def go(**built):
        with db.session_scope() as s:
            s.execute(delete(BuildRun))
            if built:
                s.add(BuildRun(**built))
            s.flush()
            return updates.delete_old(s, now)

    after, before = int(now - 28 * DAY), int(now - 30 * DAY)
    assert go() == [] and go(started_at=after, status="error") == [] and go(started_at=before, status="ok") == []
    with db.session_scope() as s:
        settings_store.set_many(s, {"update_copy_days": 0})
    assert go(started_at=after, status="ok") == []
    with db.session_scope() as s:
        settings_store.set_many(s, {"update_copy_days": 30})
    assert go(started_at=after, status="ok") == ["before-98.0.0-2027-01-01.db", "before-98.1.0-2027-01-01.db"]
    assert copies(data) == ["before-99.0.0-2027-01-01.db"]


def test_what_a_start_cut_short_left_goes_at_the_next_copy(data):
    put("0.9.0", config.DB_PATH)
    left = config.backups_dir() / "before-99.0.0-2026-01-01.tmp"
    left.write_bytes(b"half")
    db.init_engine()
    assert not left.exists() and len(copies(data)) == 1


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_files_with_passwords_are_private(data):
    put("0.9.0", config.DB_PATH)
    config.DB_PATH.chmod(0o644)
    old = config.backups_dir() / "auto-2026-11-01.json"
    old.write_text("{}")
    old.chmod(0o644)
    db.init_engine()
    with db.session_scope() as s:
        settings_store.set_many(s, {"guide_days": 5})
        backup.save(s, "auto")
        mode = lambda p: p.stat().st_mode & 0o777  # noqa: E731
        assert mode(data / "backups") == 0o700
        assert {p.name: mode(p) for p in [*data.glob("epg-alligator.db*"), *(data / "backups").iterdir()] if mode(p) != 0o600} == {}


# ------------------------------------------------------------------ Settings › Backup


def test_copies_are_listed_and_deleted_but_not_downloaded(data):
    put("0.9.0", config.DB_PATH)
    db.init_engine()
    with db.session_scope() as s:
        settings_store.set_many(s, {"auth_enabled": False})
        backup.save(s, "auto")
    from app.main import app
    client = TestClient(app)
    files = client.get("/api/backup/files").json()
    assert {f["kind"] for f in files} == {"auto", "before-update"}
    copy = next(f for f in files if f["kind"] == "before-update")
    assert copy["version"] is None and copy["updated_to"] == "99.0.0"
    url = f"/api/backup/files/{copy['name']}"
    assert client.get(url).status_code == 404  # it holds passwords and keys
    auto = next(f["name"] for f in files if f["kind"] == "auto")
    assert client.get(f"/api/backup/files/{auto}").status_code == 200
    for name in (auto, "before-x.db", "epg-alligator.db"):
        assert client.delete(f"/api/backup/files/{name}").status_code == 404
    assert client.delete(url, headers={"origin": "http://evil.example"}).status_code == 403 and len(copies(data)) == 1
    left = client.delete(url)
    assert left.status_code == 200 and [f["name"] for f in left.json()] == [auto] and copies(data) == []
    assert client.get("/api/backup/files/before-x.db").status_code == 404
    for name in ("before-../../epg-alligator-2026-12-30.db", "before-..\\x-2026-12-30.db", "epg-alligator.db"):
        assert backup.path_of(name) is None
