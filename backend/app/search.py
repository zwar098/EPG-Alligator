"""Search the guide's listings by title and subtitle, for the Guide page.

Reading them out of every listing takes about a second, so they're kept until the guide is rebuilt.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import preview
from .db import session_scope
from .models import OutputProgramme

log = logging.getLogger(__name__)

SHOWN = 50  # results listed
MIN_LETTERS = 2
_FLAGS = ("is_live", "is_new", "is_premiere", "previously_shown")
_FIELDS = ("title", "sub_title", *_FLAGS)


@dataclass
class Listing:
    id: int
    channel_id: int
    start: int
    stop: int
    shown: dict  # _FIELDS as the guide has them
    text: str  # what's searched: " peach bowl byu vs georgia"


_lock = threading.Lock()
_kept: tuple[int, list[Listing]] | None = None  # the guide version they're from, and the listings


def plain(text: str | None) -> str:
    """Lower case without accents or punctuation: "St. Louis – México" -> "st louis mexico"."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^\w]+", " ", re.sub(r"['’]", "", text)).split())


def listings(s: Session) -> list[Listing]:
    global _kept
    with _lock:  # one reader: letters typed meanwhile wait for it
        version = preview.version()
        if _kept and _kept[0] == version:
            return _kept[1]
        paths = [f"$._out.{f}" for f in _FIELDS] + [f"$.{f}" for f in _FIELDS]
        found = []
        for pid, ch, start, stop, got in s.execute(
            select(OutputProgramme.id, OutputProgramme.channel_id, OutputProgramme.start, OutputProgramme.stop,
                   func.json_extract(OutputProgramme.data, *paths)).order_by(OutputProgramme.start, OutputProgramme.id)
        ):
            values = json.loads(got)
            n = len(_FIELDS)
            shown = dict(zip(_FIELDS, values[:n] if values[0] else values[n:]))  # formatted when the build has it
            found.append(Listing(pid, ch, start, stop, shown, f" {plain(shown['title'])} {plain(shown['sub_title'])}"))
        _kept = (version, found)
        return found


def search(s: Session, q: str, channels: dict[int, dict], now: float) -> dict:
    """The listings still to end that have every word of `q`, in any order, at the start of a word;
    soonest first. One row for the same listing on several channels at once. `channels`: the ones
    to look on, {id: {"name", "number"}}, in the guide's order."""
    words = [f" {w}" for w in plain(q).split()]
    if sum(len(w) - 1 for w in words) < MIN_LETTERS:
        return {"q": q, "total": 0, "rows": []}
    order = {c: i for i, c in enumerate(channels)}
    rows: dict[tuple, dict] = {}
    for x in listings(s):
        if x.stop <= now or x.channel_id not in channels or not all(w in x.text for w in words):
            continue
        row = rows.setdefault((x.start, x.stop, x.shown["title"], x.shown["sub_title"]),
                              {"start": x.start, "stop": x.stop, **x.shown, "channels": []})
        for f in _FLAGS:
            row[f] = row[f] or x.shown[f]
        row["channels"].append({"id": x.id, "channel_id": x.channel_id, **channels[x.channel_id]})
    for row in rows.values():
        row["channels"].sort(key=lambda c: order[c["channel_id"]])
    found = sorted(rows.values(), key=lambda r: (r["start"], order[r["channels"][0]["channel_id"]]))
    return {"q": q, "total": len(found), "rows": found[:SHOWN]}


def warm() -> None:
    """Read the new guide's listings after a build, so the first search is quick too."""
    try:
        with session_scope() as s:
            listings(s)
    except Exception:  # noqa: BLE001 - only a head start; a search reads them itself otherwise
        log.debug("Preparing the guide's search failed", exc_info=True)
