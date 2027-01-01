"""SQLite engine and session helpers."""

import logging
from contextlib import contextmanager
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from . import config

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


engine = None
SessionLocal: sessionmaker[Session] | None = None


def init_engine(url: str | None = None):
    """Create the engine. Tests pass an in-memory or temp-file URL."""
    global engine, SessionLocal
    from . import models  # noqa: F401  (register tables)
    from . import updates

    if url is None:
        _move_old_database()
        updates.copy_before({t.name: {c.name for c in t.columns} for t in Base.metadata.sorted_tables})
        config.DB_PATH.touch()  # made here to be private from the start; SQLite gives its -wal and -shm the same mode
        for name in ("", "-wal", "-shm"):
            config.private(config.DB_PATH.with_name(config.DB_PATH.name + name))
        for path in config.backups_dir().iterdir():
            config.private(path)
    url = url or f"sqlite:///{config.DB_PATH}"
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    from . import preview

    preview.forget()  # another database: nothing remembered from the last one applies
    _bring_up_to_date()
    return engine


def _bring_up_to_date() -> None:
    """Create or change the tables and settings an older version left, all or nothing: if a step
    fails, the database stays as that version had it."""
    from . import settings_store, updates

    with engine.connect() as conn:
        raw = conn.connection.driver_connection
        level = raw.isolation_level
        raw.isolation_level = None  # or Python's sqlite3 saves each table change at once
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(conn)
            _add_missing_columns(conn)
            with SessionLocal(bind=conn) as s:
                settings_store.session_secret(s)  # create once up front so requests only read it
                settings_store.rename_old_defaults(s)
                s.commit()
            conn.commit()
        except Exception:
            conn.rollback()
            log.exception("Couldn't bring the database up to date for %s. It's unchanged, so the version "
                          "before still works with it", config.APP_VERSION)
            raise
        finally:
            raw.isolation_level = level
    try:
        with session_scope() as s:
            if settings_store.get(s, updates.VERSION_KEY) != config.APP_VERSION:
                settings_store.set_many(s, {updates.VERSION_KEY: config.APP_VERSION, updates.PROBLEM_KEY: updates.problem})
    except Exception as exc:  # noqa: BLE001 - a full disk: the guide is still served
        log.error("Couldn't save which version runs with this database: %s", exc)


def _move_old_database() -> None:
    """The database under the app's old name (epg-aggregator.db, with its WAL files) becomes
    epg-alligator.db, unless that already exists."""
    old = config.DATA_DIR / "epg-aggregator.db"
    if config.DB_PATH.exists() or not old.exists():
        return
    for suffix in ("", "-wal", "-shm"):
        src = old.with_name(old.name + suffix)
        if src.exists():
            src.rename(config.DB_PATH.with_name(config.DB_PATH.name + suffix))
    log.info("Renamed %s to %s", old.name, config.DB_PATH.name)


def _add_missing_columns(conn) -> None:
    """create_all() never alters existing tables, so add columns introduced since the database was made."""
    from sqlalchemy import inspect, text

    insp = inspect(conn)
    for table in Base.metadata.sorted_tables:
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col.type.compile(dialect=engine.dialect)}'
            default = col.default.arg if col.default is not None and col.default.is_scalar else None
            if isinstance(default, bool):
                ddl += f" DEFAULT {int(default)}"
            elif isinstance(default, (int, float)):
                ddl += f" DEFAULT {default}"
            elif isinstance(default, str):
                ddl += " DEFAULT '" + default.replace("'", "''") + "'"
            conn.execute(text(ddl))


@contextmanager
def session_scope() -> Iterator[Session]:
    assert SessionLocal is not None, "init_engine() not called"
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with session_scope() as s:
        yield s
