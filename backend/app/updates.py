"""A copy of the database from before each update, to go back to the version that made it.

The first time a version starts, before it touches the database, it's copied to
`/config/backups/before-<version>-<date>.db`. Only the finished guide's listings are left out: the first
build makes them again. The sources' are in it, for a source that's down when going back. So are
passwords and keys: going back needs all of it. README.md says how. So they aren't kept for ever
(`delete_old`), and the app doesn't offer them for download.

This runs before SQLAlchemy opens the database, and reads it with sqlite3 only: the tables are the
older version's, which this version's models may not fit.
"""

from __future__ import annotations

import errno
import json
import logging
import re
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, settings_store
from .models import BuildRun

log = logging.getLogger(__name__)

KEEP = 3
VERSION_KEY = "app_version"  # setting: the version that last ran with this database
PROBLEM_KEY = "update_problem"  # setting: the copy that couldn't be made, for the Dashboard
LEFT_OUT = ("output_programmes",)
KEEP_FREE = 100 * 1024 * 1024  # bytes: a copy that would leave less than this isn't kept
NAME = re.compile(r"^before-(?P<to>.+)-\d{4}-\d\d-\d\d\.db$")

# Set when the copy failed: on a full disk it can't be saved as a setting either.
problem: dict | None = None


def folder() -> Path:
    return config.backups_dir()


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)


def _version(conn: sqlite3.Connection) -> str | None:
    """The version that last ran with this database; None before 0.10.0, which didn't say."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (VERSION_KEY,)).fetchone()
    return json.loads(row[0]) if row else None


def copy_before(tables: dict[str, set[str]]) -> str | None:
    """Copy the database if another version made it, or it lacks some of `tables`' columns (a build
    of the same version can add some). Returns the copy's name. Never stops the app from starting:
    without a copy it says so on the Dashboard."""
    global problem
    problem = None
    if not config.DB_PATH.exists():
        return None  # a new install
    try:
        with closing(_open(config.DB_PATH)) as conn:
            have = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "settings" not in have:
                return None  # nothing in it yet
            before = _version(conn)
            same = before == config.APP_VERSION and all(
                name in have and columns <= {c[1] for c in conn.execute(f'PRAGMA table_info("{name}")')}
                for name, columns in tables.items())
            if same:
                return None
            name = _copy(conn)
    except Exception as exc:  # noqa: BLE001
        log.error("Couldn't copy the database before updating to %s: %s", config.APP_VERSION, exc)
        full = "full" in str(exc) or getattr(exc, "errno", None) == errno.ENOSPC
        problem = {"version": config.APP_VERSION, "error": "the disk is nearly full" if full else str(exc)}
        return None
    log.info("Updating from %s to %s. The database from before is saved as backups/%s",
             before or "an earlier version", config.APP_VERSION, name)
    return name


def _copy(conn: sqlite3.Connection) -> str:
    name = f"before-{config.header_version(config.APP_VERSION)}-{datetime.now():%Y-%m-%d}.db"
    path = folder() / name
    tmp = path.with_suffix(".tmp")
    for left in folder().glob("before-*.tmp"):  # by a start that was cut short
        left.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(tmp, isolation_level=None)) as out:
            out.execute("PRAGMA journal_mode = OFF")  # a copy that fails is thrown away
            out.execute("BEGIN")
            conn.execute("BEGIN")  # every table as it was at one moment
            made = conn.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                                "AND name NOT LIKE 'sqlite_%' ORDER BY type = 'table' DESC").fetchall()
            for kind, table, sql in made:
                out.execute(sql)
                if kind != "table" or table in LEFT_OUT:
                    continue
                rows = conn.execute(f'SELECT * FROM "{table}"')
                out.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" * len(rows.description))})', rows)
            out.execute("COMMIT")
            if (check := out.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
                raise OSError(f"the copy is damaged ({check})")
        if shutil.disk_usage(tmp.parent).free < KEEP_FREE:
            raise OSError(errno.ENOSPC, "too little free space")  # the app needs it more
        config.private(tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    for old in sorted(_files(), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
        old.unlink(missing_ok=True)
    return name


def _files() -> list[Path]:
    return [p for p in folder().glob("before-*.db") if NAME.match(p.name)]


def delete_old(s: Session, now: float | None = None) -> list[str]:
    """Delete the copies older than the `update_copy_days` setting. Not before this version has made a
    guide: until then, going back may be needed. Returns the names deleted."""
    days = settings_store.get(s, "update_copy_days")
    made = {p: p.stat().st_mtime for p in _files()}
    if not days or not made:
        return []
    updated = max(made.values())
    if s.scalar(select(BuildRun.id).where(BuildRun.status == "ok", BuildRun.started_at > updated).limit(1)) is None:
        return []
    old = [p for p, at in made.items() if at < (now or time.time()) - days * 86400]
    for path in old:
        path.unlink(missing_ok=True)
    return sorted(p.name for p in old)


def files() -> list[dict]:
    """The copies, for Settings › Backup. `version`: the one to go back to with it, None if unknown."""
    out = []
    for path in _files():
        try:
            with closing(_open(path)) as conn:
                version = _version(conn)
        except (sqlite3.Error, ValueError):
            version = None
        st = path.stat()
        out.append({"name": path.name, "kind": "before-update", "size": st.st_size, "created": int(st.st_mtime),
                    "version": version, "updated_to": NAME.match(path.name)["to"]})
    return out
