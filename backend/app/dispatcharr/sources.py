"""Bring EPG sources over from Dispatcharr, and keep a light link to them.

Dispatcharr already knows the user's XMLTV sources. They can be imported here in one go instead of
typing each URL. An imported source (or one added by hand with the same URL) remembers its
Dispatcharr id and the URL Dispatcharr had when the user last accepted it. Each channel sync then
compares: if Dispatcharr's URL changes, or the source is deleted there, the Sources page says so
and the user decides. Nothing here is ever changed or deleted on its own. Sources added in
Dispatcharr since are suggested for import until the user dismisses them.

Not importable: this app's own output (it's in Dispatcharr so channels can use it), sources that
aren't XMLTV (Schedules Direct, dummy), and uploaded files, which live in Dispatcharr's container
where this app can't read them.
"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import settings_store
from ..automap import _same_url
from ..models import Source
from .client import DispatcharrClient

log = logging.getLogger(__name__)

SNAPSHOT_KEY = "dispatcharr_epg_sources"  # {"fetched_at": ts, "sources": [brief, ...]}: the last look
DISMISSED_KEY = "dispatcharr_sources_dismissed"  # Dispatcharr ids not to suggest again
DEFAULT_REFRESH_HOURS = 12
OWN_PATHS = ("/epg.xml", "/epg.xml.gz", "/output/epg.xml", "/output/epg.xml.gz")  # this app's guide (main.py)
OWN_NAMES = {"epg alligator", "epg aggregator"}  # what auto-assign calls it, now and before the rename


def _brief(d: dict) -> dict:
    return {
        "id": d.get("id"), "name": (d.get("name") or "").strip() or f"Dispatcharr source {d.get('id')}",
        "source_type": d.get("source_type") or "", "url": (d.get("url") or "").strip(),
        "is_active": bool(d.get("is_active", True)), "refresh_interval": d.get("refresh_interval") or 0,
        "status": d.get("status") or "", "entries": d.get("epg_data_count"), "file": bool(d.get("file_path")),
    }


def _is_own(b: dict, values: dict) -> bool:
    """Whether it's this app's own guide: the source auto-assign made, or one with this app's
    address (left by an earlier install, or added in Dispatcharr by hand). A new install doesn't
    know its address yet, so the name auto-assign gives it counts too, with one of this app's paths.
    Imported, the guide would be made from itself."""
    own_id, base = values.get("dispatcharr_epg_source_id"), (values.get("public_base_url") or "").strip().rstrip("/")
    if own_id and b["id"] == own_id:
        return True
    names = OWN_NAMES | {(values.get("dispatcharr_epg_source_name") or "").strip().lower()}
    if b["name"].lower() in names and urlsplit(b["url"]).path.rstrip("/").lower() in OWN_PATHS:
        return True
    return bool(base) and any(_same_url(b["url"], f"{base}{path}") for path in OWN_PATHS)


def _why_not(b: dict, values: dict) -> str | None:
    if _is_own(b, values):
        return "This app's own guide"
    if b["source_type"] != "xmltv":
        kind = {"schedules_direct": "Schedules Direct", "dummy": "Dummy"}.get(b["source_type"], b["source_type"] or "This")
        return f"{kind} sources can't be imported, only XMLTV"
    if not b["url"]:
        return "An uploaded file inside Dispatcharr, which this app can't read"
    return None


def _linked(b: dict, sources: list[Source], present: set) -> Source | None:
    """This app's source for a Dispatcharr source: the one linked to it, else one with the same URL
    that isn't linked to anything still in Dispatcharr (deleted there and added again gets a new id)."""
    return next((s for s in sources if s.dispatcharr_id == b["id"]), None) or \
        next((s for s in sources if s.dispatcharr_id not in present and _same_url(s.location, b["url"])), None)


def refresh(s: Session, client: DispatcharrClient, values: dict) -> list[dict]:
    """Look at Dispatcharr's sources now: save what was seen (for the notices) and link this
    app's unlinked sources that have the same URL. Returns the sources, classified."""
    briefs = [_brief(d) for d in client.list_epg_sources()]
    settings_store.set_many(s, {SNAPSHOT_KEY: {"fetched_at": int(time.time()), "sources": briefs}})
    sources = list(s.scalars(select(Source)))
    present = {b["id"] for b in briefs}
    for b in briefs:
        if _why_not(b, values):
            continue
        src = _linked(b, sources, present)
        if src is not None and src.dispatcharr_id != b["id"] and not src.dispatcharr_unlinked:
            src.dispatcharr_id, src.dispatcharr_url = b["id"], b["url"]
            log.info("Linked source %r to Dispatcharr's %r (same URL)", src.name, b["name"])
    s.flush()
    return classify(s, briefs, values)


def classify(s: Session, briefs: list[dict], values: dict) -> list[dict]:
    sources = list(s.scalars(select(Source)))
    present = {b["id"] for b in briefs}
    out = []
    for b in briefs:
        reason = _why_not(b, values)
        src = None if reason else _linked(b, sources, present)
        if src is not None:
            reason = f"Already added as {src.name}"
        out.append({**b, "importable": reason is None, "reason": reason,
                    "source_id": src.id if src is not None else None})
    return sorted(out, key=lambda x: (not x["importable"], x["name"].lower()))


def snapshot(s: Session) -> dict | None:
    return settings_store.get(s, SNAPSHOT_KEY)


def source_notice(src: Source, snap: dict | None) -> dict | None:
    """What the Sources page should say about a linked source, from the last look at Dispatcharr."""
    if src.dispatcharr_id is None:
        return None
    if not snap:
        return {"linked": True, "notice": None}
    seen = next((b for b in snap.get("sources") or [] if b["id"] == src.dispatcharr_id), None)
    if seen is None:
        return {"linked": True, "notice": "gone"}
    if seen["url"] and not _same_url(seen["url"], src.dispatcharr_url):
        return {"linked": True, "notice": "url_changed", "new_url": seen["url"], "dispatcharr_name": seen["name"]}
    return {"linked": True, "notice": None, "dispatcharr_name": seen["name"]}


def new_sources(s: Session, values: dict) -> list[dict]:
    """Importable Dispatcharr sources the user hasn't imported or dismissed (from the last look)."""
    snap = snapshot(s)
    if not snap:
        return []
    dismissed = set(settings_store.get(s, DISMISSED_KEY) or [])
    return [{"id": b["id"], "name": b["name"]} for b in classify(s, snap.get("sources") or [], values)
            if b["importable"] and b["id"] not in dismissed]


def dismiss_new(s: Session, values: dict) -> None:
    dismissed = set(settings_store.get(s, DISMISSED_KEY) or [])
    dismissed |= {b["id"] for b in new_sources(s, values)}
    settings_store.set_many(s, {DISMISSED_KEY: sorted(dismissed)})


def _free_name(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    for n in range(1, 100):
        candidate = f"{name} (Dispatcharr)" if n == 1 else f"{name} (Dispatcharr {n})"
        if candidate not in taken:
            return candidate
    return f"{name} ({int(time.time())})"


def import_sources(s: Session, classified: list[dict], ids: list[int]) -> list[Source]:
    """Create sources for the chosen Dispatcharr sources (importable ones only), after the
    existing ones in priority, linked to Dispatcharr."""
    taken = set(s.scalars(select(Source.name)))
    last = s.scalar(select(Source.priority).order_by(Source.priority.desc()).limit(1)) or 0
    created = []
    for b in classified:
        if b["id"] not in ids or not b["importable"]:
            continue
        name = _free_name(b["name"][:100], taken)
        taken.add(name)
        last += 10
        hours = float(b["refresh_interval"]) if b["refresh_interval"] and b["refresh_interval"] > 0 else DEFAULT_REFRESH_HOURS
        src = Source(name=name, kind="url", location=b["url"], enabled=b["is_active"], priority=last,
                     refresh_hours=min(hours, 24 * 14), dispatcharr_id=b["id"], dispatcharr_url=b["url"])
        s.add(src)
        created.append(src)
    s.flush()
    log.info("Imported %d source(s) from Dispatcharr: %s", len(created), ", ".join(c.name for c in created))
    return created
