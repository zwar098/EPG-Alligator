"""Channel logos: what each channel can show, what the user picked, and the one the guide writes.

A channel's choice (`OutputChannel.logo`) is None for automatic, its best-ranked source that has a
logo, or one of:

- {"kind": "source", "source_id", "xmltv_id"}: that source's logo, whatever its address becomes.
  If the channel stops being mapped to it, or it no longer has a logo, the channel goes back to
  automatic and the page says so. With "twin": true, its Gracenote version for dark backgrounds.
- {"kind": "upload", "file"}: an image uploaded here, kept in LOGOS_DIR and served at /logos/.
  The guide links it through the app's address (Settings: public_base_url).
- {"kind": "url", "url"} / {"kind": "iptv", "url"}: an address typed in, or one of iptv-org's.
- {"kind": "none"}: no logo.

With "Fill in missing logos" on, a channel left without one by its sources gets iptv-org's
(https://github.com/iptv-org/database, public domain), matched by the sources' channel ids
("ESPN.us") or, failing that, by name within the channel's country. The list is downloaded once a
day (refresh_iptv) and kept in IPTV_DIR.

Each logo the channels can use is checked in the background (check_logos): whether it loads as an
image, and whether it's dark artwork on a see-through background, which disappears on the dark
guides most players have. Automatic prefers the best-ranked readable one; a Gracenote logo made for
light backgrounds ("_ll_") brings its twin made for dark ones ("_ld_") once a check finds it.

The app never sets logos in Dispatcharr. Dispatcharr's own logo for a channel is only shown beside
these, for comparison.
"""

from __future__ import annotations

import hashlib
import io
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
        return {"kind": "source", "source_id": sid, "xmltv_id": xid, **({"twin": True} if choice.get("twin") else {})}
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
    # The logo setting that gave it in place of the source's own: "newest" or "newest_dark" (Use the
    # newest Gracenote logos: its newest design, or the newest made for dark backgrounds when that's
    # an older design), "prefer_iptv" (Prefer iptv-org's logos) or "fill" (Fill in missing logos
    # from iptv-org).
    via: str | None = None
    ranked: tuple[str, ...] = ()  # automatic: every logo it chose from, best-ranked first


Check = dict  # {"ok": loads as an image, "dark": dark artwork on a see-through background, "at": when}

# Gracenote (tmsimg.com) keeps each station's logos through the years in two series, one made for
# dark backgrounds ("ld") and one for light ("ll"), each versioned aa, ab, ac... The two series are
# numbered on their own (TNT Sports 4's current logo is ld "ad" and ll "ae"), so a logo's other-series
# version is the one uploaded with it, found by date in the station's history (gracenote_history).
_GRACENOTE = re.compile(r"^(https?://[^/]*tmsimg\.com/(?:[^?#]*/)?s\d+_)l([ld])(_h\d+_)([a-z]{2})(\.[a-z]+)(\?[^#]*)?$", re.I)
TWIN_WITHIN = 2 * 86400  # a light logo and its dark one are uploaded together; seconds apart, in practice


def is_gracenote(url: str | None) -> bool:
    return bool(re.match(r"^https?://[^/]*tmsimg\.com/", url or "", re.I))


def gracenote_parts(url: str | None) -> tuple[str, str, str] | None:
    """(station, series, version) of a versioned Gracenote logo: ".../s46594_ld_h15_ad.png?w=360"
    -> (".../s46594_l*_h15_**.png", "d", "ad"). None for any other logo."""
    m = _GRACENOTE.match(url or "")
    if not m:
        return None
    return f"{m.group(1)}l*{m.group(3)}**{m.group(5)}", m.group(2).lower(), m.group(4).lower()


def _query(url: str) -> str:
    """The address's options ("?w=360"), kept on the versions made from it."""
    m = _GRACENOTE.match(url)
    return (m.group(6) or "") if m else ""


def version_code(url: str | None) -> str | None:
    parts = gracenote_parts(url)
    return parts[2] if parts else None


def gracenote_url(station: str, series: str, code: str) -> str:
    return station.replace("l*", "l" + series, 1).replace("**", code, 1)


def next_code(code: str) -> str | None:
    """"aa" -> "ab", "az" -> "ba"; None after "zz"."""
    a, b = code
    if b != "z":
        return a + chr(ord(b) + 1)
    return None if a == "z" else chr(ord(a) + 1) + "a"


def _no_history(station: str) -> dict | None:
    return None


def twin(url: str | None, history: Callable[[str], dict | None] | None = None) -> str | None:
    """A Gracenote logo for light backgrounds' version for dark ones: the dark-series logo uploaded
    with it. None for any other logo, or while the station's history isn't known."""
    parts = gracenote_parts(url)
    if not parts or parts[1] != "l":
        return None
    station, _, code = parts
    rec = (history or gracenote_history)(station)
    when = ((rec or {}).get("l") or {}).get(code)
    if when is None:
        return None
    near = [(abs(at - when), c) for c, at in ((rec or {}).get("d") or {}).items() if abs(at - when) <= TWIN_WITHIN]
    return gracenote_url(station, "d", min(near)[1]) + _query(url) if near else None


def newest_logos(url: str, history: Callable[[str], dict | None] | None = None) -> list[str]:
    """With "Use the newest Gracenote logos": a Gracenote logo's station's newest design (its
    dark-background version first, when it has one), then the newest version made for dark
    backgrounds if that's an older design (the newest is often only made for light backgrounds,
    like CBS's 2020 logo). The logo itself for any other logo, or while the history isn't known."""
    parts = gracenote_parts(url)
    rec = (history or gracenote_history)(parts[0]) if parts else None
    if not rec:
        return [url]
    station = parts[0]
    versions = [(at, s, c) for s in ("d", "l") for c, at in (rec.get(s) or {}).items()]
    if not versions:
        return [url]
    at, series, code = max(versions, key=lambda v: (v[0], v[1] == "d"))
    newest = gracenote_url(station, series, code) + _query(url)
    out = [newest]
    if series == "l" and (t := twin(newest, history)):
        out.insert(0, t)
    dark = [(a, c) for a, s, c in versions if s == "d"]
    if dark and (d := gracenote_url(station, "d", max(dark)[1]) + _query(url)) not in out:
        out.append(d)
    return out


def uploaded(url: str | None, history: Callable[[str], dict | None] | None = None) -> int | None:
    """When Gracenote uploaded this version of a logo (Unix time), from its station's history."""
    parts = gracenote_parts(url)
    rec = (history or gracenote_history)(parts[0]) if parts else None
    return ((rec or {}).get(parts[1]) or {}).get(parts[2]) if parts else None


def logo_kind(url: str, given: str, history: Callable[[str], dict | None] | None = None) -> str:
    """How a candidate relates to the logo a source gives (`given`): "given" itself, its "twin"
    (the version for dark backgrounds uploaded with it), Gracenote's "newest" design (or its dark
    twin), or "newest_dark", the newest made for dark backgrounds when that's an older design."""
    if url == given:
        return "given"
    if url == twin(given, history):
        return "twin"
    parts = gracenote_parts(given)
    rec = (history or gracenote_history)(parts[0]) if parts else None
    latest = max((at for s in ("d", "l") for at in ((rec or {}).get(s) or {}).values()), default=None)
    when = uploaded(url, history)
    return "newest_dark" if latest and when and latest - when > TWIN_WITHIN else "newest"


def readable(check: Check | None) -> bool:
    """Loads, and isn't dark artwork on a see-through background (lost on a dark guide). Not checked
    yet counts as readable."""
    return check is None or (bool(check.get("ok")) and not check.get("dark"))


def loads(check: Check | None) -> bool:
    return check is None or bool(check.get("ok"))


def _no_checks(url: str) -> Check | None:
    return None


def source_logos(url: str, info: Callable[[str], Check | None] = _no_checks,
                 newest: Callable[[str], list[str]] | None = None) -> list[str]:
    """A source's logo as candidates: its dark-background twin first, once a check found it, then
    itself. `newest`: with "Use the newest Gracenote logos", newest_logos in their place."""
    if newest is not None and (found := newest(url)) != [url]:
        return found
    t = twin(url)
    return [t, url] if t and info(t) is not None and loads(info(t)) else [url]


def best(urls: list[str], info: Callable[[str], Check | None] = _no_checks) -> str | None:
    """The first readable logo, else the first that loads, else the first."""
    for good in (readable, loads):
        for u in urls:
            if good(info(u)):
                return u
    return urls[0] if urls else None


def resolve(choice: dict | None, mappings: Iterable[tuple[int, str]], icon_of: Callable[[int, str], str | None],
            *, fill: bool, iptv: Callable[[], list[dict]] | None = None, base: str | None = None,
            info: Callable[[str], Check | None] = _no_checks, newest: Callable[[str], list[str]] | None = None,
            prefer_iptv: bool = False) -> Resolved:
    """The channel's logo. `mappings`: its (source_id, xmltv_id), best-ranked first, enabled sources
    only. `icon_of`: a source channel's logo. `iptv`: its iptv-org matches, looked up only when
    needed. `base`: the app's address for an uploaded logo in the guide; None for the page's own
    "/logos/…" link. `info`: what checking a logo found (check_info); automatic takes the
    best-ranked readable one, and a source's dark-background twin ahead of its own. `newest`: with
    "Use the newest Gracenote logos", a Gracenote logo's newest version, for automatic only (picks
    stay as picked). `prefer_iptv`: iptv-org's matches rank after the sources' Gracenote logos and
    ahead of their others."""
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
            if choice.get("twin"):  # its version for dark backgrounds, while it's there
                url = source_logos(url, info)[0]
            return Resolved(url, "source")
        note = ("That source no longer has a logo for this channel; using the automatic one" if key in mappings
                else "The channel isn't mapped to that source any more; using the automatic one")
    via: dict[str, str | None] = {}  # each candidate, and the setting that brought it in
    for sid, xid in mappings:
        if url := icon_of(sid, xid):
            for u in source_logos(url, info, newest):
                kind = logo_kind(u, url)
                via.setdefault(u, None if kind in ("given", "twin") else kind)
    if prefer_iptv and iptv is not None and (found := [f["url"] for f in iptv()]):
        gracenote = {u: v for u, v in via.items() if is_gracenote(u)}
        via = {**gracenote, **{u: "prefer_iptv" for u in found if u not in gracenote},
               **{u: v for u, v in via.items() if u not in gracenote}}
    if via:
        url = best(list(via), info)
        return Resolved(url, "auto", note, via[url], tuple(via))
    if fill and iptv is not None:
        found = iptv()
        if found:
            urls = [f["url"] for f in found]
            return Resolved(best(urls, info), "fill", note, "fill", tuple(urls))
    return Resolved(None, "missing", note)


def why_not(url: str, auto: Resolved, *, on: bool = True, iptv: bool = False, fill: bool = True) -> str | None:
    """Why automatic gives a channel the logo it does, or not this one, for the logo picker. None
    when what its check found (hard to see, doesn't load) says it already. `on`: a source that has
    it is on; `iptv`: it's from iptv-org's list."""
    check = check_info(url)
    if url == auto.url:
        if not readable(check):
            return "Automatic uses this: no other is easier to see"
        return "Automatic uses this: the best-ranked logo" + ("" if auto.ranked[:1] == (url,) else " that's easy to see")
    if not readable(check):
        return None
    if url in auto.ranked:
        return "Not used: ranked lower"
    if not on:
        return "Not used: its source is off"
    if iptv:
        return "Not used: its sources have a logo" if fill or auto.url else "Not used: filling in from iptv-org is off"
    return "Not used: a newer version is"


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


def for_channels(s, channels, automatic: bool = False) -> dict[int, Resolved]:
    """Each channel's logo as the guide has it, by channel id, for the app's own pages (uploads as
    this app's /logos/ link). The channels' mappings must be loaded. `automatic`: the one it would
    get without its choice."""
    from sqlalchemy import select

    from . import settings_store
    from .models import Source

    icons = icon_lookup(s, channels)
    enabled = set(s.scalars(select(Source.id).where(Source.enabled.is_(True))))
    prefs = Prefs.of(settings_store.get_all(s))
    return {ch.id: for_channel(ch, enabled, icons, prefs, automatic=automatic) for ch in channels}


@dataclass(frozen=True)
class Prefs:
    """The guide's logo settings."""
    fill: bool = True  # logo_fill_iptv: a channel none of whose sources has a logo gets iptv-org's
    newest: bool = False  # logo_newest_gracenote: Gracenote logos' newest versions
    prefer_iptv: bool = False  # logo_prefer_iptv: iptv-org's ahead of the sources' other logos

    @classmethod
    def of(cls, values: dict) -> Prefs:
        return cls(bool(values.get("logo_fill_iptv", True)), bool(values.get("logo_newest_gracenote")),
                   bool(values.get("logo_prefer_iptv")))


def for_channel(ch, enabled: set[int], icons: dict[tuple[int, str], str], prefs: Prefs, *,
                base: str | None = None, automatic: bool = False) -> Resolved:
    """`resolve` for an OutputChannel (mappings loaded): `enabled` source ids, `icons` from icon_lookup."""
    maps = [(m.source_id, m.xmltv_id) for m in ch.mappings if m.source_id in enabled]
    return resolve(None if automatic else ch.logo, maps, lambda sid, xid: icons.get((sid, xid)), fill=prefs.fill,
                   base=base, info=check_info, newest=newest_logos if prefs.newest else None,
                   prefer_iptv=prefs.prefer_iptv,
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
_iptv_cache: dict[str, Any] = {"mtime": None, "index": None}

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
        if _iptv_cache["mtime"] != mtime:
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
            _iptv_cache.update(mtime=mtime, index=index)
        return _iptv_cache["index"]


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


# ------------------------------------------------------------------ checking logos

CHECKS_FILE = "logo-checks.json"  # in DATA_DIR: logo address -> Check
HISTORY_FILE = "gracenote-logos.json"  # in DATA_DIR: Gracenote station -> {"d": {version: uploaded}, "l": {...}, "at"}
CHECK_AGE = 7 * 86400  # checked again after this
CHECK_VERSION = 3  # checks made by an older measure() are made again
CHECK_MAX_BYTES = 5 * 1024 * 1024
_files: dict[str, dict[str, Any]] = {}  # name -> {"mtime", "data"}
_files_lock = threading.Lock()


def _read(name: str) -> dict[str, Any]:
    """A JSON file in DATA_DIR, read again only when it changed."""
    path = config.DATA_DIR / name
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    with _files_lock:
        held = _files.get(name)
        if held is None or held["mtime"] != mtime:
            try:
                held = {"mtime": mtime, "data": json.loads(path.read_text(encoding="utf-8"))}
            except (OSError, ValueError):
                held = {"mtime": mtime, "data": {}}
            _files[name] = held
        return held["data"]


def _write(name: str, found: dict[str, Any]) -> None:
    data = {**_read(name), **found}
    path = config.DATA_DIR / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def checks() -> dict[str, Check]:
    """Every check made."""
    return _read(CHECKS_FILE)


def check_info(url: str) -> Check | None:
    return checks().get(url)


def _save_checks(found: dict[str, Check]) -> None:
    _write(CHECKS_FILE, found)


def gracenote_history(station: str) -> dict | None:
    """A Gracenote station's logos, as last looked up (find_history): {"d": {version: uploaded},
    "l": {...}} (Unix times); None when not looked up yet."""
    return _read(HISTORY_FILE).get(station)


def measure(data: bytes) -> Check:
    """Whether bytes are an image, and whether it's hard to see on a dark guide. SVGs can't be
    looked at here; they count as readable.

    Looked at 200 px wide: a pixel shows on a dark guide when it's light enough (luma 64+) or
    brightly coloured (a channel 120+ and luma 45+). Dark pixels more than 4 px from any that
    show are lost. A logo is hard to see when over 20% of it is lost, unless the dark part is a
    backdrop: what shows is at least a tenth of the logo and mostly edged by the dark part
    (white lettering on a navy box reads; black lettering beside a coloured emblem doesn't), or
    the other way round (dark lettering on a white box)."""
    if sniff(data) == ".svg":
        return {"ok": True, "dark": None}
    from PIL import Image, ImageChops, ImageFilter, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as im:
            im.draft("RGB", (256, 256))  # JPEGs decode small
            im = im.convert("RGBA")
            im.thumbnail((200, 200))
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return {"ok": False, "dark": None}
    solid = im.getchannel("A").point(lambda a: 255 if a > 128 else 0)
    total = solid.histogram()[255]
    if total < 16:  # see-through, or a pixel or two: a placeholder (Gracenote's for a retired logo)
        return {"ok": False, "dark": None, "empty": True}
    rgb = im.convert("RGB")
    luma = rgb.convert("L")
    r, g, b = rgb.split()
    vivid = ImageChops.multiply(ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v >= 120 else 0),
                                luma.point(lambda v: 255 if v >= 45 else 0))
    shows = ImageChops.multiply(solid, ImageChops.lighter(luma.point(lambda v: 255 if v >= 64 else 0), vivid))
    unseen = ImageChops.subtract(solid, shows)
    lost = ImageChops.subtract(unseen, shows.filter(ImageFilter.MaxFilter(9))).histogram()[255] / total
    def mostly_on(part, other) -> bool:  # the ring just outside `part` is mostly `other`, not see-through
        ring = ImageChops.subtract(part.filter(ImageFilter.MaxFilter(5)), part)
        n = ring.histogram()[255]
        return n > 0 and ImageChops.multiply(ring, other).histogram()[255] >= 0.6 * n

    backdrop = ((shows.histogram()[255] >= total / 10 and mostly_on(shows, unseen))  # light on a dark box
                or mostly_on(unseen, shows))  # dark on a light one
    return {"ok": True, "dark": lost > 0.2 and not backdrop}


def check_url(http: httpx.Client, url: str) -> Check | None:
    """Download and measure a logo. None when it couldn't be reached, or the server is busy or
    failing (tried again next time); a refusal, a missing file or something that isn't an image is
    a logo that doesn't load."""
    try:
        with http.stream("GET", url) as r:
            if r.status_code == 429 or r.status_code >= 500:
                return None
            if r.status_code >= 400:
                return {"ok": False, "dark": None, "missing": True, "at": int(time.time()), "v": CHECK_VERSION}
            data = b""
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > CHECK_MAX_BYTES:
                    break
    except httpx.HTTPError:
        return None
    return {**measure(data), "at": int(time.time()), "v": CHECK_VERSION}


def _guide_channels(s):
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from .models import OutputChannel

    return s.scalars(select(OutputChannel).options(selectinload(OutputChannel.mappings)).where(
        OutputChannel.selected.is_(True), OutputChannel.present.is_(True), OutputChannel.ignored.is_(None))).all()


def guide_logos(s) -> dict[int, str | None]:
    """The logo each of the guide's channels gets now, by channel id."""
    return {k: r.url for k, r in for_channels(s, _guide_channels(s)).items()}


def candidate_urls(s) -> set[str]:
    """Every logo address the guide's channels could use: their sources' (with Gracenote twins),
    iptv-org's matches, and addresses picked."""
    channels = _guide_channels(s)
    urls: set[str] = set()
    for url in icon_lookup(s, channels).values():
        urls.add(url)
        if t := twin(url):
            urls.add(t)
    from . import settings_store

    urls.update([t for u in urls if (t := twin(u))])  # uploaded with it, from the stations' history
    if settings_store.get(s, "logo_newest_gracenote"):
        urls.update([n for u in list(urls) for n in newest_logos(u)])
    for ch in channels:
        urls.update(m["url"] for m in iptv_matches([m.xmltv_id for m in ch.mappings], [ch.name]))
        if ch.logo and ch.logo.get("kind") in ("url", "iptv"):
            urls.add(ch.logo["url"])
    return {u for u in urls if re.match(r"^https?://", u, re.I)}


PLACEHOLDER_BYTES = 1000  # Gracenote answers a retired logo with a 1x1 image of a few dozen bytes


def find_history(http: httpx.Client, station: str) -> dict | None:
    """A Gracenote station's logos in both series, with when each was uploaded (Last-Modified),
    asked for with HEAD (nothing downloaded): aa, ab... until two in a row don't exist. Retired
    logos' placeholders are left out. None when Gracenote couldn't be reached (asked again next time)."""
    from email.utils import parsedate_to_datetime

    rec: dict[str, Any] = {"d": {}, "l": {}}
    for series in ("d", "l"):
        code, misses = "aa", 0
        while code and misses < 2:
            try:
                r = http.head(gracenote_url(station, series, code))
            except httpx.HTTPError:
                return None
            if r.status_code == 429 or r.status_code >= 500:
                return None
            if r.status_code >= 400:
                misses += 1
            else:
                misses = 0
                size = int(r.headers.get("content-length") or 0)
                try:
                    when = parsedate_to_datetime(r.headers.get("last-modified") or "").timestamp()
                except (TypeError, ValueError):
                    when = None
                if size >= PLACEHOLDER_BYTES and when:
                    rec[series][code] = int(when)
            code = next_code(code)
    return rec


def check_logos(s, limit: int = 400) -> int:
    """Look up Gracenote stations' logo histories (twins and newest versions are found from them),
    then check the logos not checked yet, or not for a week. Returns how many were looked up or
    checked."""
    from concurrent.futures import ThreadPoolExecutor

    now = time.time()
    headers = {"User-Agent": "epg-alligator/" + config.UA_VERSION, "Accept": "image/*,*/*;q=0.8"}
    looked = 0
    with httpx.Client(timeout=15, follow_redirects=True, headers=headers) as http, ThreadPoolExecutor(4) as pool:
        # Gracenote stations' histories first: twins (and newest versions) are found by date.
        known = _read(HISTORY_FILE)
        stations = sorted({p[0] for u in candidate_urls(s) if (p := gracenote_parts(u))})
        due = [st for st in stations if now - (known.get(st) or {}).get("at", 0) > CHECK_AGE][:limit]
        results = dict(zip(due, pool.map(lambda st: find_history(http, st), due)))
        got = {st: {**rec, "at": int(now)} for st, rec in results.items() if rec is not None}
        if got:
            _write(HISTORY_FILE, got)
            log.info("Looked up the logo history of %d Gracenote stations", len(got))
        looked += len(got)
        done = checks()
        due = sorted(u for u in candidate_urls(s) if (c := done.get(u) or {}).get("v") != CHECK_VERSION
                     or now - c.get("at", 0) > CHECK_AGE)[:limit]
        results = dict(zip(due, pool.map(lambda u: check_url(http, u), due)))
    found = {u: c for u, c in results.items() if c is not None}
    if found:
        _save_checks(found)
        log.info("Checked %d logos: %d don't load, %d hard to see on dark", len(found),
                 sum(1 for c in found.values() if not c["ok"]), sum(1 for c in found.values() if c.get("dark")))
    return looked + len(found)
