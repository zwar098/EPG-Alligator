"""Filesystem locations. Everything the app keeps lives under DATA_DIR (a Docker volume)."""

import os
import re
from pathlib import Path

OLD_NAMES_USED: list[str] = []  # for the log, once it's set up (main.py)


def env(name: str, default: str = "") -> str:
    """The environment setting EPGALLIGATOR_<name>, or by its name from before 0.10.0, EPGAGG_<name>."""
    new, old = f"EPGALLIGATOR_{name}", f"EPGAGG_{name}"
    if new in os.environ:
        return os.environ[new]
    if old in os.environ:
        if name not in OLD_NAMES_USED:
            OLD_NAMES_USED.append(name)
        return os.environ[old]
    return default


DATA_DIR = Path(env("DATA_DIR", "/config")).resolve()
SOURCES_DIR = DATA_DIR / "sources"  # last good copy of every source
OUTPUT_DIR = DATA_DIR / "output"  # generated XMLTV
LOGOS_DIR = DATA_DIR / "logos"  # channel logos uploaded in the app, served at /logos/
IPTV_DIR = DATA_DIR / "iptv-org"  # the iptv-org logo list, for filling in missing logos
DB_PATH = DATA_DIR / "epg-alligator.db"

# Built frontend (copied into the image by the Dockerfile).
STATIC_DIR = Path(env("STATIC_DIR", str(Path(__file__).resolve().parent.parent / "static")))

APP_VERSION = env("VERSION", "0.10.0")


def header_version(version: str) -> str:
    """The version as HTTP headers allow it (ASCII only): "dev · 28b0b51" -> "dev-28b0b51"."""
    return re.sub(r"[^A-Za-z0-9.+_-]+", "-", version).strip("-") or "unknown"


# For User-Agent headers: a branch image's version has a "·", which headers can't carry.
UA_VERSION = header_version(APP_VERSION)


def private(path: Path) -> None:
    """Keep a file or folder that holds passwords to the user the app runs as. Some drives (Windows
    folders, network drives) can't: it stays as it is there."""
    try:
        mode = 0o700 if path.is_dir() else 0o600
        if path.exists() and path.stat().st_mode & 0o777 != mode:
            path.chmod(mode)
    except OSError:
        pass


def backups_dir() -> Path:
    path = DATA_DIR / "backups"
    path.mkdir(parents=True, exist_ok=True)
    private(path)
    return path


def ensure_dirs() -> None:
    for d in (DATA_DIR, SOURCES_DIR, OUTPUT_DIR, LOGOS_DIR, IPTV_DIR):
        d.mkdir(parents=True, exist_ok=True)
