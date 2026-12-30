"""Fetch a source, validate it, and load it into the database.

A source's data is only replaced after the new copy downloads AND parses. If either
step fails, the last good copy (on disk and in the database) stays in use, which is
what keeps the guide working while a source is down.
"""

from __future__ import annotations

import email.utils
import enum
import hashlib
import logging
import shutil
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import httpx
from sqlalchemy import delete, insert, select

from .. import config, errors, progress, settings_store
from ..db import session_scope
from ..errors import describe as describe_error
from ..models import ChannelMapping, OutputChannel, Source, SourceChannel, SourceProgramme
from ..redact import left_out
from .xmltv_parser import ParsedChannel, fill_missing_stops, parse_file

log = logging.getLogger(__name__)

_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
# Downloads can run side by side, but reading and saving happen one source at a time: SQLite has a
# single writer, and parsing a large file is CPU and memory heavy. Re-entrant so a caller can hold
# it around a load plus follow-up work (see scheduler._refresh_and_map).
load_lock = threading.RLock()
_saves = 0  # sources saved since the app started; a build notes how many it saw


def saves() -> int:
    return _saves
DEFAULT_UA = "epg-alligator/" + config.UA_VERSION


def cached_path(source_id: int) -> Path:
    return config.SOURCES_DIR / f"{source_id}.xmltv"


class Outcome(enum.Enum):
    """How a refresh went. Truthy unless it failed, so callers can keep using it as a bool."""

    LOADED = "loaded"  # new data was read and saved
    UNCHANGED = "unchanged"  # the source hasn't changed; nothing was read
    BUSY = "busy"  # already being updated or reloaded; this request was skipped
    FAILED = "failed"

    def __bool__(self) -> bool:
        return self is not Outcome.FAILED


class CutOff(ValueError):
    """A download that stopped partway, while the last complete copy is still current: kept."""


class NoListings(ValueError):
    """A download without a single current listing, while the last good copy still has some: kept."""


class TooSlow(ValueError):
    """A download that was still going after DOWNLOAD_LIMIT_SECONDS."""


# A server that keeps sending a little at a time never runs into the read timeout.
DOWNLOAD_LIMIT_SECONDS = 30 * 60
LEFT_OUT = "The password was left out of this address when the setup was exported. Edit the source to add it"
NO_LISTINGS = "The guide has no current or upcoming listings"


def _size(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"


def _download(url: str, dest: Path, user_agent: str | None, validators: dict) -> dict | None:
    """Download to `dest`. With `validators` (etag / last_modified from the last download), the
    server may answer "not modified": then nothing is written and None is returned. Otherwise
    returns the new validators plus a hash of the bytes."""
    headers = {"User-Agent": user_agent or DEFAULT_UA, "Accept-Encoding": "gzip"}
    if validators.get("etag"):
        headers["If-None-Match"] = validators["etag"]
    if validators.get("last_modified"):
        headers["If-Modified-Since"] = validators["last_modified"]
    progress.update(stage="Checking for changes")
    started = shown = time.monotonic()
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=httpx.Timeout(60, read=300)) as r:
        if r.status_code == 304:
            return None
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0) or None
        got = 0
        digest = hashlib.sha256()
        progress.update(stage="Downloading", done=0, total=total, unit="bytes")
        with open(dest, "wb") as f:
            # iter_raw keeps gzip files compressed on disk; the parser detects gzip itself.
            # As the pieces arrive, not in fixed sizes: a trickle must reach the time limit too.
            for chunk in r.iter_raw():
                f.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                now = time.monotonic()
                if now - started > DOWNLOAD_LIMIT_SECONDS:
                    raise TooSlow(f"The download was stopped after {DOWNLOAD_LIMIT_SECONDS // 60} minutes: "
                                  f"only {_size(got)} had arrived")
                if now - shown > 0.25:
                    shown = now
                    progress.update(done=got)
        progress.update(done=got)
        info = {"etag": r.headers.get("etag"), "last_modified": r.headers.get("last-modified"),
                "hash": digest.hexdigest()}
        if total and got < total:
            info["short"] = True  # less arrived than the server said it was sending
    if dest.stat().st_size == 0:
        raise ValueError("Source returned an empty file")
    return info


def _changed_at(last_modified: str | None) -> int:
    """When the content changed: the server's Last-Modified if it gives a sane one, else now."""
    now = int(time.time())
    try:
        when = int(email.utils.parsedate_to_datetime(last_modified).timestamp()) if last_modified else now
    except (TypeError, ValueError):
        return now
    return when if when <= now else now


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# How far the guide window may move past the last read before an unchanged source is read again.
# Missing a few hours at the far end of the guide is harmless; re-reading a big file isn't free.
WINDOW_SLACK_SECONDS = 6 * 3600


# How far back sources' listings are kept and a build reads them, whatever "Past hours to keep"
# says: what aired earlier decides some flags (a show live this morning isn't New tonight). The
# guide itself only has the past hours that were asked for. No setting looks back further.
LOOK_BACK_SECONDS = 48 * 3600


def _needs_reading(state: dict, offset: int, data_end: int | None, window_end: int) -> bool:
    """Whether an unchanged source must still be read again: its time offset changed, the last read
    kept fewer past listings, or the guide window has moved well past where the last read cut its
    programmes off."""
    if not state.get("loaded_until") or state.get("offset") != offset:
        return True
    if (state.get("look_back") or 0) < LOOK_BACK_SECONDS:
        return True
    cut_off = data_end is not None and data_end > state["loaded_until"]
    return cut_off and window_end - state["loaded_until"] >= WINDOW_SLACK_SECONDS


def _read_for_all(source_id: int, state: dict) -> bool:
    """Whether the last read kept programmes for every channel the source is now wanted for."""
    read_for = state.get("read_for")
    return read_for is not None and not wanted_channel_ids(source_id) - set(read_for)


def wanted_channel_ids(source_id: int) -> set[str]:
    with session_scope() as s:
        rows = s.execute(
            select(ChannelMapping.xmltv_id)
            .join(OutputChannel, OutputChannel.id == ChannelMapping.channel_id)
            .where(ChannelMapping.source_id == source_id, OutputChannel.selected.is_(True),
                   OutputChannel.ignored.is_(None))
        ).scalars()
        return set(rows)


def guide_window() -> tuple[int, int]:
    with session_scope() as s:
        days = float(settings_store.get(s, "guide_days") or 7)
        past = settings_store.get(s, "guide_past_hours")
        past = 6.0 if past is None else float(past)  # 0 is a choice too
    now = int(time.time())
    return now - int(past * 3600), now + int(days * 86400)


def look_back(window: tuple[int, int]) -> int:
    """How far back listings are read for a guide with this window: at least LOOK_BACK_SECONDS."""
    return min(window[0], int(time.time()) - LOOK_BACK_SECONDS)


def refresh_source(source_id: int, download: bool = True, map_channels: Callable[[], int] | None = None,
                   force: bool = False) -> Outcome:
    """Fetch (optional) and load a source. A download that turns out unchanged skips reading,
    unless `force`: then the whole file is downloaded (no "not modified" check) and read.
    `map_channels`: maps the source's new channels, returning how many mappings it made. It runs
    once the file's channel list is read, so the same read keeps the new mappings' programmes."""
    lock = _locks[source_id]
    if not lock.acquire(blocking=False):
        log.info("Source %s is already refreshing", source_id)
        progress.set_result(message="Already being updated")
        return Outcome.BUSY
    try:
        return _refresh(source_id, download, map_channels, force)
    finally:
        lock.release()


def _refresh(source_id: int, download: bool, map_channels: Callable[[], int] | None,
             force: bool = False) -> Outcome:
    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is None:
            return Outcome.FAILED
        kind, location, ua, offset = src.kind, src.location, src.user_agent, src.time_offset_minutes
        data_end = src.data_end
        state = dict(src.fetch_state or {})
        if download:
            src.status = "fetching"
            src.last_attempt_at = int(time.time())

    cache = cached_path(source_id)
    tmp = cache.with_suffix(".download")
    # Validators and the hash only describe the cached copy, and only for the same location.
    same = cache.exists() and state.get("url") == location
    fetched: dict | None = {}
    candidate: Path
    try:
        if download:
            if kind == "url":
                if left_out(location):
                    raise ValueError(LEFT_OUT)
                fetched = _download(location, tmp, ua, state if same and not force else {})
                candidate = tmp if fetched is not None else cache
            else:
                p = Path(location)
                if not p.is_file():
                    raise FileNotFoundError(f"File not found: {location}")
                shutil.copyfile(p, tmp)
                fetched = {"hash": _file_hash(tmp)}
                candidate = tmp
            unchanged = not force and same and (fetched is None or fetched.get("hash") == state.get("hash"))
            # The same cut-off copy as last time is still cut off: read it again, so it says so. And a
            # channel mapped since the last read needs its programmes: the reload asked for then is
            # skipped while this source is updating.
            if unchanged and state.get("complete", True) and _read_for_all(source_id, state)                     and not _needs_reading(state, offset, data_end, guide_window()[1]):
                return _unchanged(source_id, fetched)
        else:
            if not cache.exists():
                raise FileNotFoundError("No cached copy yet; fetch the source first")
            candidate = cache

        if not load_lock.acquire(blocking=False):
            progress.update(stage="Waiting to read")
            load_lock.acquire()
        try:
            # After "not modified" the cached copy is what gets read, so its hash on file still applies.
            info = {"url": location, **(fetched if fetched is not None else {"hash": state.get("hash")})}
            late = _load(source_id, download, candidate, tmp, offset, info if download else None, map_channels)
            if late and map_channels():  # channels listed after programmes: read again for the new ones
                _load(source_id, False, cache, tmp, offset, None)
            global _saves
            _saves += 1
            return Outcome.LOADED
        finally:
            load_lock.release()
    except Exception as exc:  # noqa: BLE001 - any failure keeps the last good copy
        _failed(source_id, download, exc)
        return Outcome.FAILED
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _unchanged(source_id: int, fetched: dict | None) -> Outcome:
    """The source is the same as last time: record a successful check without reading anything."""
    with session_scope() as s:
        src = s.get(Source, source_id)
        src.status = "ok"
        src.last_error = None
        src.last_success_at = int(time.time())
        src.failing_since, src.fail_count = None, 0
        if fetched:  # a full download with the same bytes may still bring new validators
            src.fetch_state = {**(src.fetch_state or {}), **{k: v for k, v in fetched.items() if v}}
    log.info("Source %s unchanged since the last download", source_id)
    progress.set_result(message="No changes since the last download")
    return Outcome.UNCHANGED


def recover_interrupted() -> list[int]:
    """At startup: sources still "fetching" had their download cut short by a restart or crash.
    Puts back the state they had and returns the enabled ones, to download again."""
    again = []
    with session_scope() as s:
        for src in s.scalars(select(Source).where(Source.status == "fetching")):
            if src.last_success_at is not None and src.failing_since is None:
                src.status = "ok"
            else:
                src.status = "error"
                src.last_error = src.last_error or "The download was interrupted by a restart"
            if src.enabled:
                again.append(src.id)
    if again:
        log.info("Downloading %d source(s) again: a restart interrupted them", len(again))
    return again


def _failed(source_id: int, download: bool, exc: Exception) -> None:
    log.warning("Source %s failed: %s", source_id, exc)
    message = describe_error(exc)
    if download and errors.damaged(exc) and cached_path(source_id).exists():
        message += " Still using the last copy."
    progress.set_result(ok=False, message=message)
    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is not None and download:
            src.status = "error"
            src.last_error = message[:2000]
            if src.failing_since is None:
                src.failing_since = int(time.time())
            src.fail_count = (src.fail_count or 0) + 1


def _save_channels(s, source_id: int, channels: list[ParsedChannel]) -> int:
    """Replace the source's channel list; returns how many channels it has."""
    s.execute(delete(SourceChannel).where(SourceChannel.source_id == source_id))
    seen: set[str] = set()
    rows = []
    for ch in channels:
        if ch.xmltv_id not in seen:
            seen.add(ch.xmltv_id)
            rows.append({"source_id": source_id, "xmltv_id": ch.xmltv_id, "names": ch.names, "icon": ch.icon})
    if rows:
        s.execute(insert(SourceChannel), rows)
    return len(rows)


def _check_copy(source_id: int, result, candidate: Path, fetched: dict, now: int) -> str | None:
    """What's wrong with a new download that was read, if anything: it stopped partway, or has no
    current listings. Raises when the last good copy should be kept instead of it."""
    cache = cached_path(source_id)
    listed = result.data_end is not None and result.data_end > now
    with session_scope() as s:
        src = s.get(Source, source_id)
        state = src.fetch_state or {}
        complete_at = state.get("complete_at") or src.last_success_at  # copies from before this count as complete
        current = complete_at is not None and now - complete_at < src.stale_after_hours * 3600
        have = cache.exists() and candidate is not cache
        whole = have and state.get("complete", True)
        # A copy from another address isn't this guide's.
        still_lists = have and state.get("url") == fetched.get("url") and (src.data_end or 0) > now
        said_so = (src.last_error or "").startswith(NO_LISTINGS)
    if not result.complete or fetched.get("short"):
        cut_off = (f"The download was cut off after {_size(candidate.stat().st_size)} (listings for "
                   f"{len(result.scheduled):,} of {len(result.channels):,} channels).")
        if (whole and current) or (still_lists and not listed):
            raise CutOff(f"{cut_off} Still using the last complete copy.")
        return f"{cut_off} Using what arrived, since there's no recent complete copy."
    if listed:
        return None
    if still_lists:
        raise NoListings(f"{NO_LISTINGS}. Still using the last copy that has some.")
    # Nothing left to keep. A guide that simply has nothing on (an events guide, say) isn't failing,
    # but one that lost its listings earlier still is.
    return f"{NO_LISTINGS}, and the last copy that had some has run out." if said_so else None


PREMIERES_MIN = 50  # listings, before a guide's premieres are doubted
PREMIERES_SHARE = 0.9


def _all_premieres(per_channel: dict[str, list[tuple[int, int, dict]]]) -> bool:
    """Some guides mark every listing a premiere, which says nothing: takes the mark off all of them."""
    every = [data for progs in per_channel.values() for _, _, data in progs]
    if len(every) < PREMIERES_MIN or sum(bool(d.get("is_premiere")) for d in every) < PREMIERES_SHARE * len(every):
        return False
    for d in every:
        d.pop("is_premiere", None)
    return True


def _load(source_id: int, download: bool, candidate: Path, tmp: Path, offset: int, fetched: dict | None,
          map_channels: Callable[[], int] | None = None) -> bool:
    """Parse the downloaded (or cached) copy and replace the source's data. Call with load_lock held.
    `fetched` describes a new download (url, validators, hash); None for a reload of the cached copy.
    Returns whether the file listed channels after its programmes, too late for `map_channels`."""
    cache = cached_path(source_id)
    wanted = wanted_channel_ids(source_id)
    window = guide_window()
    window = (look_back(window), window[1])
    per_channel: dict[str, list[tuple[int, int, dict]]] = defaultdict(list)
    old_channels: list[dict] | None = None  # the channel list replaced below, put back if the copy isn't used

    def channels_read(channels: list[ParsedChannel]) -> set[str] | None:
        """Map the new channels before any programme is read, so this one read keeps theirs."""
        nonlocal wanted, old_channels
        progress.update(stage="Mapping channels")
        with session_scope() as s:
            old_channels = [{"source_id": source_id, "xmltv_id": c.xmltv_id, "names": c.names, "icon": c.icon}
                            for c in s.scalars(select(SourceChannel).where(SourceChannel.source_id == source_id))]
            _save_channels(s, source_id, channels)
        if not map_channels():
            progress.update(stage="Reading")
            return None
        wanted = wanted_channel_ids(source_id)
        progress.update(stage="Reading")
        return wanted

    progress.update(stage="Reading", done=0, total=candidate.stat().st_size, unit="bytes")
    now = int(time.time())
    try:
        result = parse_file(
            candidate,
            wanted,
            lambda cid, start, stop, data: per_channel[cid].append((start, stop, data)),
            offset_minutes=offset,
            window=window,
            # With the unit each time: mapping new channels is a stage of its own, and "Reading" again
            # starts without one.
            on_progress=lambda pos, size: progress.update(done=pos, total=size, unit="bytes"),
            on_channels=channels_read if map_channels else None,
        )
        if not result.channels and result.programmes == 0:
            raise ValueError("Source contains no channels or listings")
        problem = _check_copy(source_id, result, candidate, fetched, now) if fetched is not None else None
    except Exception:
        if old_channels:  # the last good copy stays, and so does its channel list
            with session_scope() as s:
                s.execute(delete(SourceChannel).where(SourceChannel.source_id == source_id))
                s.execute(insert(SourceChannel), old_channels)
        raise

    if _all_premieres(per_channel):
        log.info("Source %s calls nearly everything a premiere; leaving that out", source_id)
    progress.update(stage="Saving")
    rows = []
    for cid, progs in per_channel.items():
        for start, stop, data in fill_missing_stops(progs):
            if stop > window[0] and start < window[1]:
                rows.append({"source_id": source_id, "xmltv_id": cid, "start": start, "stop": stop, "data": data})

    with session_scope() as s:
        channel_count = _save_channels(s, source_id, result.channels)
        s.execute(delete(SourceProgramme).where(SourceProgramme.source_id == source_id))
        for i in range(0, len(rows), 5000):
            s.execute(insert(SourceProgramme), rows[i : i + 5000])
        src = s.get(Source, source_id)
        if download:
            # A reload from the cached copy says nothing about the source's health.
            src.status = "error" if problem else "ok"
            src.last_error = problem
            src.last_success_at = now  # its listings are current, whole or not: the guide uses them
            if problem:  # retried, and counted toward the down notification, like a failed download
                src.failing_since = src.failing_since or now
                src.fail_count = (src.fail_count or 0) + 1
            else:
                src.failing_since, src.fail_count = None, 0
        src.channel_count = channel_count
        src.programme_count = result.programmes
        src.data_start, src.data_end = result.data_start, result.data_end
        state = dict(src.fetch_state or {})
        if fetched is not None:
            if fetched.get("hash") != state.get("hash") or fetched.get("url") != state.get("url"):
                state["changed_at"] = _changed_at(fetched.get("last_modified"))
            # A 304 brings no validators or hash; the ones on file still describe the cached copy.
            state.update({k: v for k, v in fetched.items() if v is not None and k != "short"})
            state["complete"] = problem is None
            if problem is None:
                state["complete_at"] = now
        # read_for: the channels this read kept programmes for (see reload_needed)
        src.fetch_state = {**state, "offset": offset, "loaded_until": window[1],
                           "look_back": LOOK_BACK_SECONDS, "read_for": sorted(wanted)}

    if candidate is tmp:
        tmp.replace(cache)
    log.info(
        "Source %s loaded: %d channels, %d programmes (%d kept)",
        source_id, len(result.channels), result.programmes, len(rows),
    )
    progress.set_result(message=f"{len(result.channels):,} channels, {result.programmes:,} listings read, "
                                f"{len(rows):,} kept")
    return result.late_channels and map_channels is not None


def reload_needed(source_id: int) -> bool:
    """After a channel or mapping change, whether the source's file must be read again: only if it
    should now keep programmes for a channel it wasn't read for (or its time offset changed, or the
    guide window moved well past the last read). Channels no longer wanted just lose their programmes."""
    wanted = wanted_channel_ids(source_id)
    with load_lock, session_scope() as s:
        src = s.get(Source, source_id)
        if src is None:
            return False
        state = src.fetch_state or {}
        read_for = state.get("read_for")
        if read_for is None or not cached_path(source_id).exists():
            return True
        if wanted - set(read_for) or _needs_reading(state, src.time_offset_minutes, src.data_end, guide_window()[1]):
            return True
        gone = set(read_for) - wanted
        if gone:
            s.execute(delete(SourceProgramme).where(SourceProgramme.source_id == source_id,
                                                    SourceProgramme.xmltv_id.in_(gone)))
            src.fetch_state = {**state, "read_for": sorted(wanted)}
            log.info("Source %s: dropped %d channel(s) without reading it again", source_id, len(gone))
    return False


def is_stale(src: Source, now: int | None = None) -> bool:
    """A source is stale when its last good fetch is older than its threshold."""
    if src.last_success_at is None:
        return True
    now = now or int(time.time())
    return now - src.last_success_at > src.stale_after_hours * 3600
