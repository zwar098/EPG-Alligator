"""Channel logos: what each channel can show, what the user picked, and the one the guide writes.

A channel's choice (`OutputChannel.logo`) is None for automatic, its best-ranked source that has a
logo, or one of:

- {"kind": "source", "source_id", "xmltv_id"}: that source's logo, whatever its address becomes.
  If the channel stops being mapped to it, or it no longer has a logo, the channel goes back to
  automatic and the page says so.
- {"kind": "upload", "file"}: an image uploaded here, kept in LOGOS_DIR and served at /logos/.
  The guide links it through the app's address (Settings: public_base_url).
- {"kind": "url", "url"} / {"kind": "iptv", "url"}: an address typed in, or one of iptv-org's.
- {"kind": "none"}: no logo.

With "Fill in missing logos" on, a channel left without one by its sources gets iptv-org's
(https://github.com/iptv-org/database, public domain), matched by the sources' channel ids
("ESPN.us") or, failing that, by name within the channel's country. The list is downloaded once a
day (refresh_iptv) and kept in IPTV_DIR.

The app never sets logos in Dispatcharr. Dispatcharr's own logo for a channel is only shown beside
these, for comparison.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

import httpx

from . import config

log = logging.getLogger(__name__)

KINDS = ("source", "upload", "url", "iptv", "none")
MAX_UPLOAD = 2 * 1024 * 1024
_UPLOAD_NAME = re.compile(r"^[0-9a-f]{16}\.(png|jpg|webp|svg)$")
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml"}
# Served images are only images: an SVG opened on its own can't run scripts in the app's pages.
IMAGE_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                 "X-Content-Type-Options": "nosniff"}


class LogoError(ValueError):
    """A choice or upload that can't be used, with why in words."""


# ------------------------------------------------------------------ the choice


def clean_choice(choice: Any) -> dict | None:
    """A choice as stored, checked. Raises LogoError."""
    if choice is None:
        return None
    if not isinstance(choice, dict) or choice.get("kind") not in KINDS:
        raise LogoError("Unknown kind of logo")
    kind = choice["kind"]
    if kind == "none":
        return {"kind": "none"}
    if kind == "source":
        sid, xid = choice.get("source_id"), choice.get("xmltv_id")
        if not isinstance(sid, int) or not isinstance(xid, str) or not xid:
            raise LogoError("A source logo needs the source and its channel")
        return {"kind": "source", "source_id": sid, "xmltv_id": xid}
    if kind == "upload":
        name = choice.get("file")
        if not isinstance(name, str) or not _UPLOAD_NAME.match(name) or not (config.LOGOS_DIR / name).is_file():
            raise LogoError("That uploaded logo isn't here any more; upload it again")
        return {"kind": "upload", "file": name}
    url = str(choice.get("url") or "").strip()
    if not re.match(r"^https?://\S+$", url, re.I):
        raise LogoError("A logo address starts with http:// or https://")
    return {"kind": kind, "url": url}


@dataclass
class Resolved:
    url: str | None  # what the guide writes (or, for the page, what to show); None: no logo
    how: str  # auto | source | upload | url | iptv | fill | none | missing
    note: str | None = None  # why the choice couldn't be followed, or what's needed for it


def resolve(choice: dict | None, mappings: Iterable[tuple[int, str]], icon_of: Callable[[int, str], str | None],
            *, fill: bool, iptv: Callable[[], list[dict]] | None = None, base: str | None = None) -> Resolved:
    """The channel's logo. `mappings`: its (source_id, xmltv_id), best-ranked first, enabled sources
    only. `icon_of`: a source channel's logo. `iptv`: its iptv-org matches, looked up only when
    needed. `base`: the app's address for an uploaded logo in the guide; None for the page's own
    "/logos/…" link."""
    mappings = list(mappings)
    note = None
    kind = (choice or {}).get("kind")
    if kind == "none":
        return Resolved(None, "none")
    if kind in ("url", "iptv"):
        return Resolved(choice["url"], kind)
    if kind == "upload":
        name = choice.get("file") or ""
        if _UPLOAD_NAME.match(name) and (config.LOGOS_DIR / name).is_file():
            if base is None:
                return Resolved(f"/logos/{name}", "upload")
            if base:
                return Resolved(f"{base.rstrip('/')}/logos/{name}", "upload")
            note = "Uploaded logos need the app's address (Settings › Dispatcharr) to be linked from the guide"
        else:
            note = "The uploaded logo is missing; using the automatic one"
    if kind == "source":
        key = (choice.get("source_id"), choice.get("xmltv_id"))
        if key in mappings and (url := icon_of(*key)):
            return Resolved(url, "source")
        note = ("That source no longer has a logo for this channel; using the automatic one" if key in mappings
                else "The channel isn't mapped to that source any more; using the automatic one")
    for sid, xid in mappings:
        if url := icon_of(sid, xid):
            return Resolved(url, "auto", note)
    if fill and iptv is not None:
        found = iptv()
        if found:
            return Resolved(found[0]["url"], "fill", note)
    return Resolved(None, "missing", note)


def icon_lookup(s, channels) -> dict[tuple[int, str], str]:
    """The source channels' logos for these channels' mappings: (source_id, xmltv_id) -> address."""
    from sqlalchemy import select

    from .models import SourceChannel

    keys = {(m.source_id, m.xmltv_id) for ch in channels for m in ch.mappings}
    out: dict[tuple[int, str], str] = {}
    ids = {k[1] for k in keys}
    for chunk in [list(ids)[i:i + 500] for i in range(0, len(ids), 500)]:
        rows = s.execute(select(SourceChannel.source_id, SourceChannel.xmltv_id, SourceChannel.icon)
                         .where(SourceChannel.xmltv_id.in_(chunk), SourceChannel.icon.is_not(None))).all()
        out.update({(r.source_id, r.xmltv_id): r.icon for r in rows if (r.source_id, r.xmltv_id) in keys and r.icon})
    return out


def for_channels(s, channels) -> dict[int, Resolved]:
    """Each channel's logo as the guide has it, by channel id, for the app's own pages (uploads as
    this app's /logos/ link). The channels' mappings must be loaded."""
    from sqlalchemy import select

    from . import settings_store
    from .models import Source

    icons = icon_lookup(s, channels)
    enabled = set(s.scalars(select(Source.id).where(Source.enabled.is_(True))))
    fill = bool(settings_store.get(s, "logo_fill_iptv"))
    return {ch.id: for_channel(ch, enabled, icons, fill=fill) for ch in channels}


def for_channel(ch, enabled: set[int], icons: dict[tuple[int, str], str], *, fill: bool,
                base: str | None = None) -> Resolved:
    """`resolve` for an OutputChannel (mappings loaded): `enabled` source ids, `icons` from icon_lookup."""
    maps = [(m.source_id, m.xmltv_id) for m in ch.mappings if m.source_id in enabled]
    return resolve(ch.logo, maps, lambda sid, xid: icons.get((sid, xid)), fill=fill, base=base,
                   iptv=lambda: iptv_matches([m.xmltv_id for m in ch.mappings], [ch.name]))


# ------------------------------------------------------------------ uploads


def sniff(data: bytes) -> str | None:
    """The file extension for an image upload, from its first bytes; None if it isn't one we take."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    head = data[:2048].lstrip(b"\xef\xbb\xbf").lstrip().lower()
    if (head.startswith(b"<?xml") or head.startswith(b"<svg") or head.startswith(b"<!--")) and b"<svg" in head:
        return ".svg"
    return None


def save_upload(data: bytes) -> str:
    """Keep an uploaded image; its file name (named by its contents, so the same image is kept once)."""
    if not data:
        raise LogoError("The file is empty")
    if len(data) > MAX_UPLOAD:
        raise LogoError("Logos can be up to 2 MB")
    ext = sniff(data)
    if ext is None:
        raise LogoError("Upload a PNG, JPEG, WebP or SVG image")
    name = hashlib.sha256(data).hexdigest()[:16] + ext
    path = config.LOGOS_DIR / name
    if not path.exists():
        config.LOGOS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return name


def upload_path(name: str) -> Path | None:
    path = config.LOGOS_DIR / name
    return path if _UPLOAD_NAME.match(name) and path.is_file() else None


def remove_unused(in_use: Iterable[str]) -> int:
    """Delete uploaded logos no channel uses any more."""
    keep = set(in_use)
    removed = 0
    if not config.LOGOS_DIR.is_dir():
        return 0
    for path in config.LOGOS_DIR.iterdir():
        if _UPLOAD_NAME.match(path.name) and path.name not in keep:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


# ------------------------------------------------------------------ iptv-org

IPTV_CHANNELS = "https://iptv-org.github.io/api/channels.json"
IPTV_LOGOS = "https://iptv-org.github.io/api/logos.json"
IPTV_MAX_AGE = 20 * 3600  # downloaded again after this
_INDEX = "index.json"
_lock = threading.Lock()
_cache: dict[str, Any] = {"mtime": None, "index": None}

_PREFIX = re.compile(r"^\s*[a-z]{2,3}\s*[:|]\s*")  # "US: ESPN", "UK | Sky Sports Main Event"
_BRACKETS = re.compile(r"[\(\[][^\)\]]*[\)\]]")
_QUALITY = re.compile(r"\b(hd|fhd|uhd|sd|4k|hevc)\b")


def norm(name: str | None) -> str:
    """A channel name for matching: "US: ESPN 2 HD" -> "espn2"."""
    n = (name or "").lower()
    n = _PREFIX.sub("", n)
    n = _BRACKETS.sub(" ", n).replace("&", " and ").replace("+", " plus ")
    n = _QUALITY.sub(" ", n)
    return re.sub(r"[^a-z0-9]", "", n)


def _country(xmltv_id: str) -> str | None:
    """"ESPN.us" -> "US"; "ESPN.us@East" too."""
    m = re.search(r"\.([a-z]{2})(?:@[^.]*)?$", xmltv_id, re.I)
    return m.group(1).upper() if m else None


def _logo_order(logo: dict) -> tuple:
    # The main feed's, those iptv-org uses, then vector and wide ones.
    fmt = (logo.get("format") or "").upper()
    return (bool(logo.get("feed")), not logo.get("in_use", True), {"SVG": 0, "PNG": 1, "WEBP": 2}.get(fmt, 3),
            -(logo.get("width") or 0))


def build_index(channels: list[dict], logos: list[dict]) -> dict:
    """iptv-org's channel and logo lists, cut down to what matching needs."""
    by_channel: dict[str, list[dict]] = {}
    for lg in logos:
        cid, url = lg.get("channel"), lg.get("url")
        fmt = (lg.get("format") or "").upper()
        if not cid or not url or fmt in ("GIF", "AVIF"):
            continue
        by_channel.setdefault(cid, []).append({k: lg.get(k) for k in ("url", "width", "height", "format", "feed", "in_use")})
    out: dict[str, Any] = {"channels": {}, "logos": {}}
    for ch in channels:
        cid = ch.get("id")
        if cid not in by_channel or ch.get("closed"):
            continue
        out["channels"][cid] = [ch.get("name") or "", list(ch.get("alt_names") or []), ch.get("country") or ""]
        out["logos"][cid] = sorted(by_channel[cid], key=_logo_order)[:4]
    return out


def refresh_iptv(force: bool = False) -> bool:
    """Download iptv-org's lists if the copy here is older than a day. True if it changed."""
    path = config.IPTV_DIR / _INDEX
    if not force and path.exists() and time.time() - path.stat().st_mtime < IPTV_MAX_AGE:
        return False
    headers = {"User-Agent": "epg-alligator/" + config.UA_VERSION}
    try:
        with httpx.Client(timeout=60, follow_redirects=True, headers=headers) as http:
            channels = http.get(IPTV_CHANNELS)
            channels.raise_for_status()
            logos = http.get(IPTV_LOGOS)
            logos.raise_for_status()
            index = build_index(channels.json(), logos.json())
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Couldn't download iptv-org's logo list: %s", exc)
        return False
    index["fetched_at"] = int(time.time())
    config.IPTV_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    log.info("iptv-org logo list: %d channels with logos", len(index["channels"]))
    return True


def _index() -> dict | None:
    """The downloaded list, read once per download, with lookups by lower-case id and by name."""
    path = config.IPTV_DIR / _INDEX
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    with _lock:
        if _cache["mtime"] != mtime:
            try:
                index = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log.warning("iptv-org logo list unreadable: %s", exc)
                return None
            ids = {cid.lower(): cid for cid in index["channels"]}
            names: dict[str, list[str]] = {}
            for cid, (name, alts, _country_code) in index["channels"].items():
                for n in {norm(name), *(norm(a) for a in alts)}:
                    if n:
                        names.setdefault(n, []).append(cid)
            index["_ids"], index["_names"] = ids, names
            index["_countries"] = {c for _n, _a, c in index["channels"].values() if c}
            _cache.update(mtime=mtime, index=index)
        return _cache["index"]


def iptv_status() -> dict:
    index = _index()
    return {"channels": len(index["channels"]) if index else 0, "fetched_at": index.get("fetched_at") if index else None}


def iptv_matches(xmltv_ids: Iterable[str], names: Iterable[str]) -> list[dict]:
    """iptv-org's logos for a channel, best first: by the sources' channel ids ("ESPN.us",
    "ESPN.us@East"), or else by name, kept to the country those ids name when there's one, and
    only when the name picks out a single channel."""
    index = _index()
    if not index:
        return []
    xmltv_ids = list(xmltv_ids)
    countries = {c for c in map(_country, xmltv_ids) if c in index["_countries"]}  # not "espn2.hd"
    found: list[tuple[str, str]] = []  # (iptv-org id, how)
    for xid in xmltv_ids:
        cid = index["_ids"].get(xid.split("@")[0].lower())
        if cid and (cid, "id") not in found:
            found.append((cid, "id"))
    if not found:
        for name in names:
            hits = index["_names"].get(norm(name)) or []
            if countries:
                hits = [h for h in hits if index["channels"][h][2] in countries]
            if len(hits) == 1 and (hits[0], "name") not in found:
                found.append((hits[0], "name"))
    out, seen = [], set()
    for cid, how in found:
        for lg in index["logos"].get(cid, []):
            if lg["url"] in seen:
                continue
            seen.add(lg["url"])
            out.append({**lg, "channel": cid, "name": index["channels"][cid][0], "match": how})
    return out
