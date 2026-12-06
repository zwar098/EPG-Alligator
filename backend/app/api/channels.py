"""Dispatcharr channel selection and source mapping."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .. import auth, scheduler, settings_store
from ..automap import auto_map, follow_source_order, search_source_channels
from ..db import get_session
from ..models import ChannelMapping, OutputChannel, Source, SourceChannel

router = APIRouter(prefix="/api/channels", dependencies=[Depends(auth.require_user)])


def _reload_soon() -> None:
    """Channel or mapping changes alter which programmes are kept, so reload sources from cache."""
    scheduler.request_reload()


def _channel_out(ch: OutputChannel, names: dict[tuple[int, str], list[str]], source_names: dict[int, str]) -> dict:
    return {
        "id": ch.id, "dispatcharr_id": ch.dispatcharr_id, "name": ch.name, "number": ch.number,
        "group": ch.group_name, "tvg_id": ch.tvg_id, "epg_data_id": ch.epg_data_id, "selected": ch.selected,
        "present": ch.present, "output_id": ch.output_id, "ignored": ch.ignored,
        "manual": bool(ch.mapping_edited),  # mapped by hand: see set_mappings
        "mappings": [
            {"source_id": m.source_id, "source_name": source_names.get(m.source_id, "?"), "xmltv_id": m.xmltv_id,
             "names": names.get((m.source_id, m.xmltv_id), []), "rank": m.rank, "auto": m.auto}
            for m in ch.mappings
        ],
    }


@router.get("")
def list_channels(q: str = "", group: str = "", selected: bool | None = None, include_ignored: bool = False,
                  profile: str = "", source: str = "", manual: bool | None = None, s: Session = Depends(get_session)):
    """`profile`: a Dispatcharr channel profile. `source`: a source id (channels with it anywhere in
    their list) or "none" (channels with no source). `manual`: only channels mapped by hand (or not)."""
    stmt = select(OutputChannel).options(selectinload(OutputChannel.mappings)).where(OutputChannel.present.is_(True))
    if not include_ignored:
        stmt = stmt.where(OutputChannel.ignored.is_(None))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(OutputChannel.name.ilike(like), OutputChannel.tvg_id.ilike(like)))
    if group:
        stmt = stmt.where(OutputChannel.group_name == group)
    if selected is not None:
        stmt = stmt.where(OutputChannel.selected.is_(selected))
    if manual is not None:
        stmt = stmt.where(OutputChannel.mapping_edited.is_(True) if manual else OutputChannel.mapping_edited.is_not(True))
    if source == "none":
        stmt = stmt.where(~OutputChannel.mappings.any())
    elif source:
        try:
            stmt = stmt.where(OutputChannel.mappings.any(ChannelMapping.source_id == int(source)))
        except ValueError:
            raise HTTPException(400, "source must be a source id or 'none'") from None
    channels = s.scalars(stmt.order_by(OutputChannel.number, OutputChannel.name)).all()
    if profile:  # the channels enabled in that profile, as on the Guide page
        channels = [c for c in channels if profile in (c.profiles or [])]

    keys = {(m.source_id, m.xmltv_id) for ch in channels for m in ch.mappings}
    names: dict[tuple[int, str], list[str]] = {}
    if keys:
        for sc in s.scalars(select(SourceChannel).where(SourceChannel.xmltv_id.in_({k[1] for k in keys}))):
            names[(sc.source_id, sc.xmltv_id)] = sc.names
    source_names = dict(s.execute(select(Source.id, Source.name)).all())
    return [_channel_out(ch, names, source_names) for ch in channels]


@router.get("/groups")
def groups(profile: str = "", s: Session = Depends(get_session)):
    """Channel groups; with `profile` (a Dispatcharr channel profile), only groups with a channel in it."""
    rows = s.execute(
        select(OutputChannel.group_name, OutputChannel.profiles)
        .where(OutputChannel.present.is_(True), OutputChannel.ignored.is_(None))
        .order_by(OutputChannel.group_name)
    )
    return list(dict.fromkeys(g for g, names in rows if g and (not profile or profile in (names or []))))


@router.get("/profiles")
def profiles(s: Session = Depends(get_session)):
    """Names of the Dispatcharr channel profiles the channels are in, for the Guide and Channels filters."""
    rows = s.scalars(select(OutputChannel.profiles).where(OutputChannel.present.is_(True), OutputChannel.ignored.is_(None)))
    return sorted({p for names in rows for p in names or []}, key=str.lower)


@router.get("/ignored")
def ignored_summary(s: Session = Depends(get_session)):
    """How many channels are hidden, and why."""
    rows = s.execute(
        select(OutputChannel.ignored, func.count())
        .where(OutputChannel.present.is_(True), OutputChannel.ignored.is_not(None))
        .group_by(OutputChannel.ignored)
    ).all()
    return {"count": sum(n for _, n in rows), "reasons": {r: n for r, n in rows}}


class SelectBody(BaseModel):
    ids: list[int]
    selected: bool


@router.post("/select")
def select_channels(body: SelectBody, s: Session = Depends(get_session)):
    rows = s.scalars(select(OutputChannel).where(OutputChannel.id.in_(body.ids))).all()
    for ch in rows:
        ch.selected = body.selected
    s.flush()
    created = 0
    if body.selected:
        threshold = int(settings_store.get(s, "auto_map_threshold") or 88)
        created = auto_map(s, threshold, only_unmapped=True, channel_ids=body.ids)["created"]
    s.commit()
    _reload_soon()
    return {"updated": len(rows), "auto_mapped": created}


class MappingItem(BaseModel):
    source_id: int
    xmltv_id: str


class MappingsBody(BaseModel):
    mappings: list[MappingItem]


@router.put("/{channel_id}/mappings")
def set_mappings(channel_id: int, body: MappingsBody, s: Session = Depends(get_session)):
    ch = s.get(OutputChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "Channel not found")
    seen_sources: set[int] = set()
    for item in body.mappings:
        if item.source_id in seen_sources:
            raise HTTPException(400, "Map at most one channel per source")
        seen_sources.add(item.source_id)
        if s.get(Source, item.source_id) is None:
            raise HTTPException(400, f"Source {item.source_id} does not exist")
    for m in list(ch.mappings):
        s.delete(m)
    s.flush()
    ch.mapping_edited = True  # automatic retries leave this channel alone from now on
    for rank, item in enumerate(body.mappings):
        s.add(ChannelMapping(channel_id=ch.id, source_id=item.source_id, xmltv_id=item.xmltv_id, rank=rank))
    s.commit()
    _reload_soon()
    return {"ok": True}


@router.post("/{channel_id}/automatic")
def back_to_automatic(channel_id: int, s: Session = Depends(get_session)):
    """Undo "mapped by hand": the channel keeps its sources, gets any it's missing, and follows the
    source order again; from now on auto-mapping and source reordering treat it like the rest."""
    ch = s.get(OutputChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "Channel not found")
    ch.mapping_edited = False
    s.flush()
    threshold = int(settings_store.get(s, "auto_map_threshold") or 88)
    created = auto_map(s, threshold, only_unmapped=True, channel_ids=[ch.id])["created"]
    follow_source_order(s, [ch.id])  # auto_map skips channels that aren't selected
    s.commit()
    _reload_soon()
    return {"ok": True, "created": created}


class AutoMapBody(BaseModel):
    channel_ids: list[int] | None = None
    only_unmapped: bool = True


@router.post("/automap")
def automap(body: AutoMapBody, s: Session = Depends(get_session)):
    threshold = int(settings_store.get(s, "auto_map_threshold") or 88)
    result = auto_map(s, threshold, only_unmapped=body.only_unmapped, channel_ids=body.channel_ids)
    s.commit()
    _reload_soon()
    return result


@router.get("/source-search")
def source_search(q: str = "", source_id: int | None = None, limit: int = 25, s: Session = Depends(get_session)):
    return search_source_channels(s, q, source_id, min(limit, 200))
