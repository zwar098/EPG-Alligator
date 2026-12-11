"""Read the merged guide for the program guide page."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import auth, logos, settings_store
from ..db import get_session
from ..formatting.formats import normalize_formats
from ..models import OutputChannel, OutputProgramme, Source

router = APIRouter(prefix="/api/guide", dependencies=[Depends(auth.require_user)])

SUMMARY_FIELDS = ("title", "sub_title", "season", "episode", "is_new", "is_live", "is_premiere", "previously_shown",
                  "categories")


@router.get("")
def guide(start: int | None = None, hours: float = 6, group: str = "", profile: str = "", q: str = "",
          s: Session = Depends(get_session)):
    start = start or int(time.time()) // 1800 * 1800
    end = start + int(min(max(hours, 1), 48) * 3600)
    stmt = select(OutputChannel).options(selectinload(OutputChannel.mappings)).where(
        OutputChannel.selected.is_(True), OutputChannel.present.is_(True), OutputChannel.ignored.is_(None)
    )
    if group:
        stmt = stmt.where(OutputChannel.group_name == group)
    if q:
        stmt = stmt.where(OutputChannel.name.ilike(f"%{q}%"))
    channels = s.scalars(stmt.order_by(OutputChannel.number, OutputChannel.name)).all()
    if profile:  # a Dispatcharr channel profile: the channels enabled in it
        channels = [c for c in channels if profile in (c.profiles or [])]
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


@router.get("/programme/{programme_id}")
def programme(programme_id: int, s: Session = Depends(get_session)):
    p = s.get(OutputProgramme, programme_id)
    if p is None:
        raise HTTPException(404, "Programme not found")
    names = dict(s.execute(select(Source.id, Source.name)).all())
    data = dict(p.data)
    prov = data.pop("_prov", {})
    sources = data.pop("_sources", [])
    method = data.pop("_method", None)
    out = data.pop("_out", None) or {}
    data = {k: v for k, v in data.items() if not k.startswith("_")}  # the build's own notes (_espn, _tmdb...)
    ch = s.get(OutputChannel, p.channel_id)
    type_names = {t["id"]: t["name"] for t in normalize_formats(settings_store.get(s, "formats"))["types"]}
    return {
        "id": p.id, "start": p.start, "stop": p.stop, "channel": ch.name if ch else None, "data": data,
        "output": {k: out.get(k) for k in ("title", "sub_title", "desc", "icon", "categories")},
        "type": type_names.get(out.get("_type"), out.get("_type")),
        "why": out.get("_why"),
        "provenance": {k: _prov_name(v, names) for k, v in prov.items()},
        "sources": [names.get(v, f"source {v}") for v in sources],
        "method": method,
    }
