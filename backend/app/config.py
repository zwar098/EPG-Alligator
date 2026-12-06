"""Filesystem locations. Everything the app keeps lives under DATA_DIR (a Docker volume)."""

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("EPGAGG_DATA_DIR", "/config")).resolve()
SOURCES_DIR = DATA_DIR / "sources"  # last good copy of every source
OUTPUT_DIR = DATA_DIR / "output"  # generated XMLTV
DB_PATH = DATA_DIR / "epg-alligator.db"

# Built frontend (copied into the image by the Dockerfile).
STATIC_DIR = Path(os.environ.get("EPGAGG_STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))

APP_VERSION = os.environ.get("EPGAGG_VERSION", "0.1.0")


def ensure_dirs() -> None:
    for d in (DATA_DIR, SOURCES_DIR, OUTPUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
