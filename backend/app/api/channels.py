"""Dispatcharr channel selection and source mapping."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .. import auth, logos, scheduler, settings_store, stationlogos
from .. import automap as matching
from ..automap import auto_map, follow_source_order, search_source_channels
from ..db import get_session
from ..models import ChannelMapping, OutputChannel, OutputProgramme, Source, SourceChannel

router = APIRouter(prefix="/api/channels", dependencies=[Depends(auth.require_user)])


def _reload_soon() -> None:
    """Channel or mapping changes alter which programmes are kept, so reload sources from cache."""
    scheduler.request_reload()


def _logo_out(logo: logos.Resolved, choice: dict | None) -> dict:
    return {"url": logo.url, "how": logo.how, "note": logo.note, "via": logo.via, "choice": choice}


def _channel_out(ch: OutputChannel, names: dict[tuple[int, str], list[str]], source_names: dict[int, str],
                 logo: logos.Resolved | None = None) -> dict:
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
        **({"logo": _logo_out(logo, ch.logo)} if logo else {}),
    }


@router.get("")
def list_channels(q: str = "", group: str = "", selected: bool | None = None, include_ignored: bool = False,
                  profile: str = "", source: str = "", manual: bool | None = None, logo: str = "",
                  s: Session = Depends(get_session)):
    """`profile`: a Dispatcharr channel profile. `source`: a source id (channels with it anywhere in
    their list) or "none" (channels with no source). `manual`: only channels mapped by hand (or not).
    `logo`: "missing" for channels the guide gives no logo, "setting" for ones whose logo comes from
    a logo setting (newest Gracenote, iptv-org's preferred or filled in)."""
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
    resolved = _logos(s, channels)
    if logo == "missing":
        channels = [ch for ch in channels if resolved[ch.id].url is None]
    elif logo == "setting":
        channels = [ch for ch in channels if resolved[ch.id].via]
    return [_channel_out(ch, names, source_names, resolved[ch.id]) for ch in channels]


def _logos(s: Session, channels: list[OutputChannel]) -> dict[int, logos.Resolved]:
    return logos.for_channels(s, channels)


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


@router.get("/automap/preview")
def automap_preview(threshold: int = Query(ge=50, le=100), s: Session = Depends(get_session)):
    """What auto-mapping would do with this match threshold, before it's saved."""
    return matching.preview(s, threshold, int(settings_store.get(s, "auto_map_threshold") or 88))


@router.get("/{channel_id}/why")
def why(channel_id: int, s: Session = Depends(get_session)):
    """Why the channel is mapped to each source or not, and which ones the last build didn't use."""
    ch = _channel(s, channel_id)
    told = matching.why(s, ch, int(settings_store.get(s, "auto_map_threshold") or 88))
    # A build notes the sources it skipped with every listing of the channel.
    steps = s.scalar(select(func.json_extract(OutputProgramme.data, "$._steps"))
                     .where(OutputProgramme.channel_id == ch.id).limit(1))
    skipped = {}
    for x in json.loads(steps or "[]"):
        d = x.get("x") or {}
        if x["r"] == "left_out":
            skipped[d.get("source")] = ("The last build left it out: its schedule matches the other sources only "
                                        f"{d.get('agree', 0)}% of the time. It may be the wrong channel, or need a time offset")
        elif x["r"] == "stale":
            skipped[d.get("source")] = "The last build didn't use it: it hadn't updated lately"
    on = {x["source_id"] for x in told}
    off = [{"source_id": m.source_id, "source_name": "", "xmltv_id": m.xmltv_id, "text": "This source is switched off",
            "candidates": []} for m in ch.mappings if m.source_id not in on]
    return [{**x, "build": skipped.get(x["source_id"]) if x["xmltv_id"] else None} for x in told + off]


@router.get("/source-search")
def source_search(q: str = "", source_id: int | None = None, limit: int = 25, s: Session = Depends(get_session)):
    return search_source_channels(s, q, source_id, min(limit, 200))


# ------------------------------------------------------------------ logos (see logos.py)


def _channel(s: Session, channel_id: int) -> OutputChannel:
    ch = s.get(OutputChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "Channel not found")
    return ch


@router.get("/{channel_id}/logos")
def logo_choices(channel_id: int, s: Session = Depends(get_session)):
    """Everything the channel's logo can be: each mapped source's (one entry per image, naming every
    source that has it), iptv-org's matches, its station's from tv-logos, and Dispatcharr's own (to compare; not a choice)."""
    ch = _channel(s, channel_id)
    sources = {src.id: src for src in s.scalars(select(Source))}
    icons = logos.icon_lookup(s, [ch])
    values = settings_store.get_all(s)
    prefs = logos.Prefs.of(values)
    by_url: dict[str, dict[str, Any]] = {}
    for rank, m in enumerate(ch.mappings):
        url = icons.get((m.source_id, m.xmltv_id))
        src = sources.get(m.source_id)
        if not url or src is None:
            continue
        own = logos.source_logos(url, logos.check_info, light=prefs.light)  # its twin for the background first
        if (ch.logo or {}).get("twin"):  # one picked for the other background
            own += [u for u in logos.source_logos(url, logos.check_info, light=ch.logo["twin"] == "light") if u not in own]
        # With "Use the newest Gracenote logos", its newest versions first (a pick is kept exactly,
        # so one of those is picked as an address).
        newer = [v for v in logos.newest_logos(url, light=prefs.light) if v not in own] if prefs.newest else []
        for v in newer + own:
            kind = logos.logo_kind(v, url, light=prefs.light)
            series = (logos.gracenote_parts(v) or (None, None))[1]
            entry = by_url.setdefault(v, {"url": v, "source_id": m.source_id, "xmltv_id": m.xmltv_id,
                                          "kind": kind, "newest": v in newer,
                                          "gracenote": logos.is_gracenote(v), "uploaded": logos.uploaded(v),
                                          "series": series,
                                          "twin": kind == "twin" and ("light" if series == "l" else True),
                                          "check": logos.check_info(v), "sources": []})
            if not any(e["id"] == src.id for e in entry["sources"]):
                entry["sources"].append({"id": src.id, "name": src.name, "rank": rank + 1, "enabled": src.enabled})
    current = _logos(s, [ch])[ch.id]
    auto = logos.for_channels(s, [ch], automatic=True)[ch.id]  # for the Automatic tile
    for url, e in by_url.items():
        e["why"] = logos.why_not(url, auto, on=any(x["enabled"] for x in e["sources"]), light=prefs.light)
    return {
        "choice": ch.logo,
        "current": _logo_out(current, ch.logo),
        "auto": _logo_out(auto, None),
        "sources": list(by_url.values()),
        "unmapped": [{"source_id": m.source_id, "name": sources[m.source_id].name, "rank": i + 1}
                     for i, m in enumerate(ch.mappings) if m.source_id in sources and not icons.get((m.source_id, m.xmltv_id))],
        "iptv": [{**m, "check": logos.check_info(m["url"]), "why": logos.why_not(m["url"], auto, iptv=True, fill=prefs.fill, light=prefs.light)}
                 for m in logos.iptv_matches([m.xmltv_id for m in ch.mappings], [ch.name])],
        "iptv_list": logos.iptv_status(),
        "stations": [{**m, "check": logos.check_info(m["url"]), "why": logos.why_not(m["url"], auto, station=True, light=prefs.light)}
                     for m in stationlogos.listed(ch.name)],
        "background": "light" if prefs.light else "dark",
        "dispatcharr": f"/api/channels/{ch.id}/dispatcharr-logo" if ch.dispatcharr_logo_id else None,
        "fill": prefs.fill,
        "newest": prefs.newest,
        "prefer_iptv": prefs.prefer_iptv,
        "has_address": bool(values.get("public_base_url")),
    }


class LogoBody(BaseModel):
    choice: dict | None = None  # None: automatic


def _set_logo(s: Session, ch: OutputChannel, choice: dict | None) -> dict:
    try:
        ch.logo = logos.clean_choice(choice)
    except logos.LogoError as exc:
        raise HTTPException(400, str(exc)) from exc
    if ch.logo and ch.logo["kind"] == "source" and not any(
            (m.source_id, m.xmltv_id) == (ch.logo["source_id"], ch.logo["xmltv_id"]) for m in ch.mappings):
        raise HTTPException(400, "The channel isn't mapped to that source")
    s.flush()
    logos.remove_unused(c["file"] for c in s.scalars(select(OutputChannel.logo)) if c and c.get("kind") == "upload")
    s.commit()
    scheduler.request_build(delay=5)
    return _logo_out(_logos(s, [ch])[ch.id], ch.logo)


@router.put("/{channel_id}/logo")
def set_logo(channel_id: int, body: LogoBody, s: Session = Depends(get_session)):
    return _set_logo(s, _channel(s, channel_id), body.choice)


@router.post("/{channel_id}/logo/upload")
def upload_logo(channel_id: int, file: UploadFile, s: Session = Depends(get_session)):
    ch = _channel(s, channel_id)
    data = file.file.read(logos.MAX_UPLOAD + 1)
    try:
        name = logos.save_upload(data)
    except logos.LogoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _set_logo(s, ch, {"kind": "upload", "file": name})


@router.get("/{channel_id}/dispatcharr-logo")
def dispatcharr_logo(channel_id: int, s: Session = Depends(get_session)):
    """Dispatcharr's own logo for the channel, fetched from Dispatcharr (the browser may not reach it)."""
    from ..dispatcharr.client import DispatcharrClient, DispatcharrError

    ch = _channel(s, channel_id)
    if not ch.dispatcharr_logo_id:
        raise HTTPException(404, "Dispatcharr has no logo for this channel")
    try:
        with DispatcharrClient.from_settings(settings_store.get_all(s)) as client:
            data, media_type = client.logo_image(ch.dispatcharr_logo_id)
    except DispatcharrError as exc:
        raise HTTPException(502, str(exc)) from exc
    return Response(data, media_type=media_type, headers={"Cache-Control": "private, max-age=3600", **logos.IMAGE_HEADERS})
