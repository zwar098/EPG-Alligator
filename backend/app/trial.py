"""Try it, on the Rules page: what rule changes would do to the guide, without saving anything.

The guide is made twice from the same sources (pipeline.make), with the saved settings and with the
changed ones, and the two are compared. Comparing with the guide as built would mix in whatever the
sources changed since. Nothing is written: no guide file, listings, run or lookups.

What a build puts in use for the whole app (the leagues and team names added on the page, the
leagues learned from shows) is put back afterwards. Meanwhile builds, sources being saved and the
Formats preview wait: a few seconds.
"""

from __future__ import annotations

import logging
import time
from collections import Counter

from . import history, pipeline, preview, progress
from .formatting import sports
from .formatting.formats import normalize_formats
from .sources.ingest import guide_window, load_lock

log = logging.getLogger(__name__)

WAIT = 120  # seconds, for a build that's running
VALUES = 60  # different changes listed per field
AIRINGS = 25  # listings shown per change
# The order fields are listed in; others follow.
FIELDS = ("title", "sub_title", "is_live", "is_new", "previously_shown", "is_premiere", "type", "categories", "icon")
PICTURE = "picture_unsure"  # not a change: the picture depends on an answer game-thumbs hasn't given


class Busy(Exception):
    pass


def run(saved: dict, edited: dict) -> dict:
    """How the guide differs with the `edited` settings from the `saved` ones."""
    if not pipeline.making.acquire(timeout=WAIT):
        raise Busy("The guide is still being built. Try again when that's done.")
    try:
        with progress.track("try-rules", "Trying rule changes"), load_lock, preview.reading:
            began, window, learned = time.monotonic(), guide_window(), sports.show_leagues()
            log.info("Trying rule changes: making the guide twice, saving neither")
            try:
                before = pipeline.make(saved, window, [], trial=True)
                after = pipeline.make(edited, window, [], trial=True)
            finally:
                pipeline.make_formatter(saved)
                sports.set_show_leagues(learned)
            out = compare(before, after, {t["id"]: t["name"] for t in normalize_formats(saved.get("formats"))["types"]})
            message = f"{out['changed']:,} of {out['listings']:,} listings would change"
            log.info("Tried rule changes in %.1f s: %s", time.monotonic() - began, message)
            progress.set_result(message=message)
            return out
    finally:
        pipeline.making.release()


def compare(before: pipeline.Made, after: pipeline.Made, types: dict[str, str]) -> dict:
    """{"listings", "changed", "fields": [{"field", "count", "values": [{"before", "after", "count",
    "at": [indexes in "changes"]}], "more": values left out}], "changes": [one listing each]}."""
    def key(row: dict) -> tuple:
        return row["channel_id"], row["start"], row["stop"]

    channels = {row["channel_id"]: ch for row, (ch, *_) in zip(after.rows, after.programmes)}
    names = {c.id: c.name for c in after.channels}
    old = {key(row): (i, row["data"]["_out"]) for i, row in enumerate(before.rows)}
    changed = 0
    found: dict[str, dict[str, dict]] = {}  # field -> its change, as text -> that change
    changes: list[dict] = []
    for i, row in enumerate(after.rows):
        if key(row) not in old:
            continue
        j, was = old[key(row)]
        now = row["data"]["_out"]
        diff = {f: v for f, v in history.changes(was, now).items() if f not in history.QUIET}
        if was.get("_type") != now.get("_type"):
            diff["type"] = [types.get(x, x) for x in (was.get("_type"), now.get("_type"))]
        changed += bool(diff)
        if after.unasked.get(i, set()) - before.unasked.get(j, set()):
            diff[PICTURE] = [None, None]
        at = None
        for f, (a, b) in diff.items():
            group = found.setdefault(f, {}).setdefault(repr((a, b)), {"before": a, "after": b, "count": 0, "at": []})
            group["count"] += 1
            if len(group["at"]) < AIRINGS:
                if at is None:
                    at = len(changes)
                    changes.append({
                        "channel": names.get(channels[row["channel_id"]]), "start": row["start"], "stop": row["stop"],
                        "title": now.get("title"), "sub_title": now.get("sub_title"),
                        "changes": [{"field": g, "before": x, "after": y} for g, (x, y) in diff.items()],
                    })
                group["at"].append(at)
    counts = Counter({f: sum(g["count"] for g in groups.values()) for f, groups in found.items()})
    order = sorted(found, key=lambda f: (f == PICTURE, FIELDS.index(f) if f in FIELDS else len(FIELDS), -counts[f]))
    fields = []
    for f in order:
        values = sorted(found[f].values(), key=lambda g: -g["count"])
        fields.append({"field": f, "count": counts[f], "values": values[:VALUES], "more": max(0, len(values) - VALUES)})
    return {"listings": len(after.rows), "changed": changed, "fields": fields, "changes": changes}
