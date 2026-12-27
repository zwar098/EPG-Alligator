"""Local stations' own logos ("ABC 7" for WABC), in place of their network's.

A station is known by the call sign in its channel's name: "ABC - New York, NY (WABC)". Its logos
come from tv-logos (https://github.com/tv-logo/tv-logos), whose files for US stations are named by
call sign ("abc-7-wabc-us.png"). Only the list of files is downloaded, once a day (refresh), and
kept in DATA_DIR; the guide links the images where they are. After those come the channel's sources'
logos whose address names the station: sources often give a network's logo, or another city's.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Iterable
from urllib.parse import quote, unquote

import httpx

from . import config

log = logging.getLogger(__name__)

FILES = "https://api.github.com/repos/tv-logo/tv-logos/git/trees/main?recursive=1"
IMAGES = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/"
FOLDER = "countries/united-states/us-local/"
LIST_FILE = "station-logos.json"  # in DATA_DIR: {"fetched_at", "stations": {"WABC": [files]}}
MAX_AGE = 20 * 3600  # downloaded again after this

_BRACKETED = re.compile(r"\(([KW][A-Z]{2,3})(?:-?(?:TV|DT|CD|LD|LP|CA)\d?)?\)")  # "(WBTS-CD)"
_BARE = re.compile(r"\b([KW][A-Z]{3})(?:-?(?:TV|DT|CD|LD))?\b")  # "WABC New York": only a station listed
_NOT_STATIONS = {"WEST"}
_FILE_SIGN = re.compile(r"^([kw][a-z]{2,3})(?:tv|cd|ld|dt)?$")
_NETWORKS = {"abc", "cbs", "nbc", "fox", "cw", "pbs", "my", "telemundo", "univision", "unimas", "azteca"}
# What else a station carries: a channel of one of these isn't the station's main one.
_SUBCHANNELS = {"metv", "ion", "grit", "bounce", "cozi", "laff", "antenna", "court", "comet", "charge", "movies",
                "heroes", "getv", "dabl", "create", "world", "kids", "start", "catchy", "quest", "rewind", "defy",
                "buzzr", "story", "nest", "roar", "localish", "circle", "decades", "hsn", "qvc", "estrella"}


def refresh(force: bool = False) -> bool:
    """Download the list of files if the copy here is older than a day. True if it changed."""
    path = config.DATA_DIR / LIST_FILE
    if not force and path.exists() and time.time() - path.stat().st_mtime < MAX_AGE:
        return False
    headers = {"User-Agent": "epg-alligator/" + config.UA_VERSION, "Accept": "application/vnd.github+json"}
    try:
        with httpx.Client(timeout=60, follow_redirects=True, headers=headers) as http:
            r = http.get(FILES)
            r.raise_for_status()
            stations = build([f.get("path") or "" for f in r.json()["tree"]])
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("Couldn't download tv-logos' list of station logos: %s", exc)
        return False
    if not stations:  # moved or renamed: the list here is better than none
        log.warning("tv-logos' list has no station logos any more")
        return False
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"fetched_at": int(time.time()), "stations": stations}, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    log.info("tv-logos list: %d stations with logos", len(stations))
    return True


def build(files: Iterable[str]) -> dict[str, list[str]]:
    """Call sign -> its files, from tv-logos' list of all its files."""
    out: dict[str, list[str]] = {}
    for path in files:
        if path.startswith(FOLDER) and path.endswith(".png"):
            for word in _words(path):
                if m := _FILE_SIGN.match(word):
                    out.setdefault(m[1].upper(), []).append(path.removeprefix(FOLDER))
    return out


def _words(path: str) -> list[str]:
    return path.rsplit("/", 1)[-1].removesuffix(".png").lower().split("-")


def _list() -> dict[str, list[str]]:
    from .logos import _read

    return _read(LIST_FILE).get("stations") or {}


def status() -> dict:
    from .logos import _read

    return {"stations": len(_list()), "fetched_at": _read(LIST_FILE).get("fetched_at")}


def signs(name: str | None) -> list[str]:
    """The call signs in a channel's name."""
    name = name or ""
    found = [c for c in _BRACKETED.findall(name) if c not in _NOT_STATIONS]
    return list(dict.fromkeys(found or [c for c in _BARE.findall(name) if c in _list()]))


def listed(name: str | None) -> list[dict]:
    """tv-logos' logos for the station a channel's name gives, best first: [{"url", "name"}]. One of
    the channel's network comes first ("cw-wham" and "abc-13-wham" are both WHAM's), then the plain
    version of a logo. None for one of the station's other channels ("MeTV (WCVB)")."""
    words = set(re.findall(r"[a-z0-9]+", (name or "").lower()))
    words |= {"my"} if words & {"mytv", "mynetworktv"} else set()
    networks = words & _NETWORKS
    out = []
    for sign in signs(name):
        rows = []
        for path in _list().get(sign, []):
            parts = _words(path)
            its = set(parts) & _NETWORKS
            if its and not its & networks and (networks or words & _SUBCHANNELS):
                continue  # another network's
            extra = [w for w in parts if w not in _NETWORKS and w not in ("us", "tv", "cd", "ld")
                     and not w.isdigit() and not _FILE_SIGN.match(w)]
            rows.append((not its & networks, len(extra), len(path), path))
        out += [{"url": IMAGES + quote(FOLDER + p), "name": sign} for *_, p in sorted(rows)]
    return out


def names_station(url: str | None, sign: str) -> bool:
    """Whether a logo's address says the station: ".../ABC 7 - KGO.png", ".../abc7wabcnewyorkny.png"."""
    text = unquote(unquote(url or "")).lower()
    sign = sign.lower()
    # Three letters turn up inside other words, so they must stand alone.
    return sign in text if len(sign) == 4 else bool(re.search(rf"(?<![a-z]){sign}(?![a-z])", text))


def own_logos(name: str | None, source_urls: Iterable[str]) -> list[str]:
    """The station's own logos for a channel, best first: tv-logos', then its sources' that name it."""
    found = signs(name)
    if not found:
        return []
    return list(dict.fromkeys([m["url"] for m in listed(name)]
                              + [u for u in source_urls if any(names_station(u, c) for c in found)]))
