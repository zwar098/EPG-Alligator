"""Read the merged guide for the program guide page."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import auth, history, logos, rulebook, search, settings_store
from ..db import get_session
from ..formatting.formats import normalize_formats
from ..models import BuildRun, ChannelMapping, OutputChannel, OutputProgramme, Source, SourceProgramme
from ..sources.ingest import is_stale
from .espn import REASONS as ESPN_REASONS

router = APIRouter(prefix="/api/guide", dependencies=[Depends(auth.require_user)])

SUMMARY_FIELDS = ("title", "sub_title", "season", "episode", "is_new", "is_live", "is_premiere", "previously_shown",
                  "categories")


def _channels(s: Session, group: str, profile: str) -> list[OutputChannel]:
    """The guide's channels in a group and a Dispatcharr channel profile ("" for all), in order."""
    stmt = select(OutputChannel).options(selectinload(OutputChannel.mappings)).where(
        OutputChannel.selected.is_(True), OutputChannel.present.is_(True), OutputChannel.ignored.is_(None)
    )
    if group:
        stmt = stmt.where(OutputChannel.group_name == group)
    found = s.scalars(stmt.order_by(OutputChannel.number, OutputChannel.name)).all()
    return [c for c in found if not profile or profile in (c.profiles or [])]


@router.get("/search")
def search_listings(q: str = "", group: str = "", profile: str = "", s: Session = Depends(get_session)):
    """Upcoming listings by title and subtitle, on the channels these filters show."""
    channels = {c.id: {"name": c.name, "number": c.number} for c in _channels(s, group, profile)}
    return search.search(s, q, channels, time.time())


@router.get("")
def guide(start: int | None = None, hours: float = 6, group: str = "", profile: str = "", q: str = "",
          s: Session = Depends(get_session)):
    start = start or int(time.time()) // 1800 * 1800
    end = start + int(min(max(hours, 1), 48) * 3600)
    channels = _channels(s, group, profile)
    # The search box looks for listings too: when it names no channel, the guide stays whole.
    named = [c for c in channels if q.strip().lower() in c.name.lower()]
    channels = named or channels
    ids = [c.id for c in channels]
    progs: dict[int, list[dict]] = {i: [] for i in ids}
    if ids:
        rows = s.scalars(
            select(OutputProgramme)
            .where(OutputProgramme.channel_id.in_(ids), OutputProgramme.stop > start, OutputProgramme.start < end)
            .order_by(OutputProgramme.start)
        )
        for p in rows:
            shown = p.data.get("_out") or p.data  # formatted output when the build has it
            progs[p.channel_id].append({
                "id": p.id, "start": p.start, "stop": p.stop, "type": shown.get("_type"),
                **{k: shown.get(k) for k in SUMMARY_FIELDS},
            })
    logo = logos.for_channels(s, channels)  # as the guide writes them (Channels page: pick another)
    return {
        "start": start,
        "end": end,
        "q_named": bool(named),  # q is in a channel's name
        "channels": [
            {"id": c.id, "name": c.name, "number": c.number, "group": c.group_name, "logo": logo[c.id].url,
             "logo_via": logo[c.id].via,
             "programmes": progs[c.id]}
            for c in channels
        ],
    }


def _prov_name(v, names: dict) -> str:
    """Where a field came from: a source's name, ESPN, or a guess ("guess:sports channel")."""
    if v == "espn":
        return "ESPN"
    if v == "tmdb":
        return "TMDB"
    if isinstance(v, str) and v.startswith("guess:"):
        return f"Guessed: {v[6:]}"
    return names.get(v, f"source {v}")


def _source_versions(s: Session, p: OutputProgramme, used: list[int]) -> dict:
    """What each of the channel's sources lists at this time now, best source first: the airing
    that overlaps the programme most. Sources may have updated since the build (`newer`)."""
    built = s.scalar(select(BuildRun.started_at).where(BuildRun.status == "ok").order_by(BuildRun.id.desc()).limit(1))
    rows, newer = [], False
    for m, src in s.execute(
        select(ChannelMapping, Source).join(Source, Source.id == ChannelMapping.source_id)
        .where(ChannelMapping.channel_id == p.channel_id).order_by(ChannelMapping.rank)
    ):
        found = s.execute(
            select(SourceProgramme.start, SourceProgramme.stop, SourceProgramme.data).where(
                SourceProgramme.source_id == m.source_id, SourceProgramme.xmltv_id == m.xmltv_id,
                SourceProgramme.start < p.stop, SourceProgramme.stop > p.start)
        ).all()
        best = max(found, key=lambda r: min(r.stop, p.stop) - max(r.start, p.start), default=None)
        newer = newer or bool(built and src.last_success_at and src.last_success_at > built)
        rows.append({
            "source": src.name, "used": m.source_id in used,
            "state": "off" if not src.enabled else "stale" if is_stale(src) else None,
            "start": best.start if best else None, "stop": best.stop if best else None,
            **{k: (best.data.get(k) if best else None) or None
               for k in ("title", "sub_title", "desc", "is_new", "is_live", "is_premiere", "previously_shown")},
        })
    return {"rows": rows, "newer": newer}


@router.get("/programme/{programme_id}")
def programme(programme_id: int, s: Session = Depends(get_session)):
    p = s.get(OutputProgramme, programme_id)
    if p is None:
        raise HTTPException(404, "Listing not found")
    names = dict(s.execute(select(Source.id, Source.name)).all())
    data = dict(p.data)
    prov = data.pop("_prov", {})
    sources = data.pop("_sources", [])
    method = data.pop("_method", None)
    out = data.pop("_out", None) or {}
    data = {k: v for k, v in data.items() if not k.startswith("_")}  # the build's own notes (_espn, _tmdb...)
    values = settings_store.get_all(s)
    ch = s.get(OutputChannel, p.channel_id)
    type_names = {t["id"]: t["name"] for t in normalize_formats(values.get("formats"))["types"]}
    told = None  # built before histories were kept: nothing to tell until the next build
    if "_steps" in p.data:
        told = history.History(p.data, sources=names, types=type_names, tz=values.get("timezone"),
                               channels=dict(s.execute(select(OutputChannel.id, OutputChannel.name)).all()),
                               espn_reasons=ESPN_REASONS, start=p.start)
    return {
        "history": [{**x, "skippable": x["rule"] in rulebook.OFF} for x in told.steps()] if told else None,
        "checked": told.checked() if told else [],
        "versions": _source_versions(s, p, sources),
        "id": p.id, "start": p.start, "stop": p.stop, "channel": ch.name if ch else None, "data": data,
        "output": {k: out.get(k) for k in ("title", "sub_title", "desc", "icon", "categories")},
        "type": type_names.get(out.get("_type"), out.get("_type")),
        "why": out.get("_why"),
        "provenance": {k: _prov_name(v, names) for k, v in prov.items()},
        "sources": [names.get(v, f"source {v}") for v in sources],
        "method": method,
    }
