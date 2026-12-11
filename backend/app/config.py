"""Filesystem locations. Everything the app keeps lives under DATA_DIR (a Docker volume)."""

import os
import re
from pathlib import Path

DATA_DIR = Path(os.environ.get("EPGAGG_DATA_DIR", "/config")).resolve()
SOURCES_DIR = DATA_DIR / "sources"  # last good copy of every source
OUTPUT_DIR = DATA_DIR / "output"  # generated XMLTV
LOGOS_DIR = DATA_DIR / "logos"  # channel logos uploaded in the app, served at /logos/
IPTV_DIR = DATA_DIR / "iptv-org"  # the iptv-org logo list, for filling in missing logos
DB_PATH = DATA_DIR / "epg-alligator.db"

# Built frontend (copied into the image by the Dockerfile).
STATIC_DIR = Path(os.environ.get("EPGAGG_STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))

APP_VERSION = os.environ.get("EPGAGG_VERSION", "0.3.0")


def header_version(version: str) -> str:
    """The version as HTTP headers allow it (ASCII only): "dev · 28b0b51" -> "dev-28b0b51"."""
    return re.sub(r"[^A-Za-z0-9.+_-]+", "-", version).strip("-") or "unknown"


# For User-Agent headers: a branch image's version has a "·", which headers can't carry.
UA_VERSION = header_version(APP_VERSION)


def ensure_dirs() -> None:
    for d in (DATA_DIR, SOURCES_DIR, OUTPUT_DIR, LOGOS_DIR, IPTV_DIR):
        d.mkdir(parents=True, exist_ok=True)
