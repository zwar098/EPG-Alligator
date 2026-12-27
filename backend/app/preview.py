"""The Formats page's preview: the guide's upcoming programmes classified with a draft of the formats.

Classifying every upcoming programme is most of a preview's work, and it's the same whichever
content type the page shows, so it's remembered per draft (the formats and the settings the
formatter reads) until the guide is rebuilt, or for a few minutes; switching types then only
formats that type's samples. Channels ignored or renamed since the build make it a new draft.
After a build the saved formats are classified straight away
(`warm`), so opening the page doesn't wait for it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import settings_store
from .db import session_scope
from .formatting.formats import Formatter
from .models import OutputChannel, OutputProgramme

log = logging.getLogger(__name__)

KEEP_SECONDS = 600  # programmes end and new days start: work it out again now and then
KEEP = 4  # drafts remembered (the saved formats and the ones being edited)
SCAN_LIMIT = 4000  # upcoming programmes looked at, soonest first
HORIZON_SECONDS = 2 * 86400

# What the build stores alongside a programme once it's formatted: not part of what it formats.
_STORED = {"_out", "_prov", "_sources", "_method", "_steps"}


def raw(data: dict) -> dict:
    """The programme as the build formatted it. The build's own notes stay, since formatting reads
    them (`_league`, `_espn_note`, `_shared_note`, `_espn_dated`, `_played`, `_tmdb`): without them a preview could
    differ from the guide."""
    return {k: v for k, v in data.items() if k not in _STORED}


@dataclass
class Row:
    channel: str
    start: int
    stop: int
    raw: dict
    type: dict  # the content type it falls in
    why: str

    @property
    def type_id(self) -> str:
        return self.type["id"]


@dataclass
class Classified:
    formatter: Formatter
    rows: list[Row]
    counts: dict[str, int]
    made_at: float
    guide: int  # the guide version it was worked out from


_lock = threading.Lock()
_cache: OrderedDict[str, Classified] = OrderedDict()
_guide = 0  # counts rebuilt guides
# Held while listings are read and formatted for a preview, and by a trial of rule changes
# (trial.py), which has other leagues and team names in use.
reading = threading.RLock()


def forget() -> None:
    """The guide was rebuilt: what's remembered describes the old one."""
    global _guide
    with _lock:
        _guide += 1
        _cache.clear()


def version() -> int:
    """Changes when the guide is rebuilt, for others that remember something about it."""
    return _guide


def _key(inputs: dict) -> str:
    return hashlib.sha1(json.dumps(inputs, sort_keys=True, default=str).encode()).hexdigest()


def classified(s: Session, values: dict, formats: dict) -> Classified:
    """Upcoming programmes with their content type under these formats. Raises what making the
    formatter raises (a broken draft)."""
    from .pipeline import formatter_inputs, make_formatter  # pipeline imports this module

    # Channels can be ignored or renamed between builds: which ones the preview reads, and as what.
    channels = s.execute(select(OutputChannel.id, OutputChannel.name, OutputChannel.ignored)
                         .order_by(OutputChannel.id)).all()
    key = _key({**formatter_inputs(values, formats), "_channels": [tuple(c) for c in channels]})
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit.guide == _guide and now - hit.made_at < KEEP_SECONDS:
            _cache.move_to_end(key)
            return hit
        guide = _guide
    with reading:
        return _classify(s, make_formatter(values, formats), formats, key, now, guide)


def _classify(s: Session, formatter: Formatter, formats: dict, key: str, now: float, guide: int) -> Classified:
    found = s.execute(
        select(OutputProgramme, OutputChannel.name)
        .join(OutputChannel, OutputChannel.id == OutputProgramme.channel_id)
        .where(OutputProgramme.stop > int(now), OutputProgramme.start < int(now) + HORIZON_SECONDS,
               OutputChannel.ignored.is_(None))  # the guide may predate an ignore change
        .order_by(OutputProgramme.start)
        .limit(SCAN_LIMIT)
    ).all()
    counts: dict[str, int] = {t["id"]: 0 for t in formats["types"]}
    rows = []
    for prog, channel in found:
        data = raw(prog.data)
        t, why = formatter.classify_why(data, prog.start, prog.stop)
        counts[t["id"]] = counts.get(t["id"], 0) + 1
        rows.append(Row(channel, prog.start, prog.stop, data, t, why))
    entry = Classified(formatter, rows, counts, now, guide)
    with _lock:
        if guide == _guide:  # not if the guide was rebuilt meanwhile
            _cache[key] = entry
            _cache.move_to_end(key)
            while len(_cache) > KEEP:
                _cache.popitem(last=False)
    return entry


def warm() -> None:
    """Classify the new guide with the saved formats (after a build), so the Formats page opens
    quickly."""
    from .formatting.formats import normalize_formats

    try:
        with session_scope() as s:
            values = settings_store.get_all(s)
            classified(s, values, normalize_formats(values.get("formats")))
    except Exception:  # noqa: BLE001 - only a head start; the page works it out itself otherwise
        log.debug("Preparing the Formats preview failed", exc_info=True)
