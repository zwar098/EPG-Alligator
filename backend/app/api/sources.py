"""EPG source management."""

from __future__ import annotations

import re
import shutil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import alerts, auth, config, scheduler, settings_store
from ..automap import _same_url, follow_source_order, search_source_channels
from ..db import get_session
from ..dispatcharr import sources as dispatcharr_sources
from ..dispatcharr.client import DispatcharrClient, DispatcharrError
from ..models import ChannelMapping, OutputChannel, Source
from ..sources.ingest import cached_path, is_stale

router = APIRouter(prefix="/api/sources", dependencies=[Depends(auth.require_user)])
UPLOAD_DIR = config.DATA_DIR / "uploads"


class SourceBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: str = "url"
    location: str = Field(min_length=1)
    enabled: bool = True
    refresh_hours: float = Field(12, ge=0.25, le=24 * 14)
    stale_after_hours: float = Field(48, ge=1, le=24 * 60)
    time_offset_minutes: int = Field(0, ge=-24 * 60, le=24 * 60)
    user_agent: str | None = None
    same_address: bool = False  # add it though another source has this address


def _out(src: Source, snap: dict | None = None) -> dict:
    return {
        "dispatcharr": dispatcharr_sources.source_notice(src, snap),
        "id": src.id, "name": src.name, "kind": src.kind, "location": src.location, "enabled": src.enabled,
        "priority": src.priority, "refresh_hours": src.refresh_hours, "stale_after_hours": src.stale_after_hours,
        "time_offset_minutes": src.time_offset_minutes, "user_agent": src.user_agent, "status": src.status,
        "stale": is_stale(src), "last_attempt_at": src.last_attempt_at, "last_success_at": src.last_success_at,
        "last_error": src.last_error, "channel_count": src.channel_count, "programme_count": src.programme_count,
        "data_start": src.data_start, "data_end": src.data_end,
        "content_changed_at": (src.fetch_state or {}).get("changed_at"),
        "failing_since": src.failing_since, "fail_count": src.fail_count,
        "next_check_at": _next_check(src),
        "retry_at": scheduler.next_run_at(f"retry-source-{src.id}"),
        "acknowledged": bool((src.alert or {}).get("acknowledged")),
    }


def _used_by(s: Session, enabled: set[int]) -> dict[int, dict]:
    """How many channels in the guide have each source first in their list, or lower as a backup. Ones
    that are turned off don't count as being ahead; for one of those, it's as if it were on."""
    lists: dict[int, list[int]] = {}
    for channel_id, source_id in s.execute(
            select(ChannelMapping.channel_id, ChannelMapping.source_id).join(OutputChannel)
            .where(OutputChannel.selected.is_(True), OutputChannel.present.is_(True), OutputChannel.ignored.is_(None))
            .order_by(ChannelMapping.channel_id, ChannelMapping.rank, ChannelMapping.id)):
        ids = lists.setdefault(channel_id, [])
        if source_id not in ids:
            ids.append(source_id)
    out: dict[int, dict] = {}
    for ids in lists.values():
        for i, source_id in enumerate(ids):
            count = out.setdefault(source_id, {"first": 0, "backup": 0})
            count["backup" if enabled.intersection(ids[:i]) else "first"] += 1
    return out


def _next_check(src: Source) -> float | None:
    """When it's checked next: its schedule, or a failure's early retry if that's sooner."""
    times = [t for job in ("source", "retry-source") if (t := scheduler.next_run_at(f"{job}-{src.id}"))]
    return min(times) if src.enabled and times else None


def _validate(body: SourceBody) -> None:
    if body.kind not in ("url", "file"):
        raise HTTPException(400, "kind must be url or file")
    if body.kind == "url" and not re.match(r"^https?://", body.location.strip(), re.I):
        raise HTTPException(400, "URL must start with http:// or https://")


def _check_same_address(s: Session, body: SourceBody, source_id: int | None = None) -> None:
    """409 if another source reads the same address, unless the user said that's meant."""
    if body.same_address:
        return
    for other in s.scalars(select(Source).where(Source.id != source_id) if source_id else select(Source)):
        same = _same_url(other.location, body.location.strip()) if body.kind == "url" else other.location == body.location.strip()
        if same and other.kind == body.kind:
            raise HTTPException(409, f"{other.name} already uses this {'address' if body.kind == 'url' else 'file'}")


@router.get("")
def list_sources(s: Session = Depends(get_session)):
    snap = dispatcharr_sources.snapshot(s)
    sources = s.scalars(select(Source).order_by(Source.priority, Source.id)).all()
    used = _used_by(s, {src.id for src in sources if src.enabled})
    return [{**_out(src, snap), "used_by": used.get(src.id, {"first": 0, "backup": 0})} for src in sources]


@router.get("/problems")
def source_problems(s: Session = Depends(get_session)):
    """How many enabled sources are failing or stale (for the sidebar)."""
    down = [src for src in s.scalars(select(Source).where(Source.enabled.is_(True)))
            if src.status == "error" or is_stale(src)]
    return {"down": len(down)}


@router.post("/{source_id}/alert/acknowledge")
def acknowledge_alert(source_id: int, s: Session = Depends(get_session)):
    """Stop reminders (and a down alert not sent yet) for this source's current outage."""
    src = s.get(Source, source_id)
    if src is None:
        raise HTTPException(404, "Source not found")
    if src.failing_since is None:
        raise HTTPException(400, "This source isn't down")
    alerts.acknowledge(s, src)
    s.commit()
    return _out(src, dispatcharr_sources.snapshot(s))


# ------------------------------------------------------------------ Dispatcharr


def _client(s: Session) -> tuple[DispatcharrClient, dict]:
    values = settings_store.get_all(s)
    if not values.get("dispatcharr_url"):
        raise HTTPException(400, "Dispatcharr isn't connected yet")
    try:
        return DispatcharrClient.from_settings(values), values
    except DispatcharrError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/dispatcharr")
def dispatcharr_list(s: Session = Depends(get_session)):
    """Dispatcharr's EPG sources, read now, each marked importable or with the reason it isn't."""
    client, values = _client(s)
    try:
        with client:
            found = dispatcharr_sources.refresh(s, client, values)
    except DispatcharrError as exc:
        raise HTTPException(502, str(exc)) from exc
    s.commit()
    return {"sources": found}


@router.get("/dispatcharr/new")
def dispatcharr_new(s: Session = Depends(get_session)):
    """Importable Dispatcharr sources not imported or dismissed yet (as of the last channel sync)."""
    values = settings_store.get_all(s)
    snap = dispatcharr_sources.snapshot(s) or {}
    return {"sources": dispatcharr_sources.new_sources(s, values), "checked_at": snap.get("fetched_at")}


@router.post("/dispatcharr/new/dismiss")
def dispatcharr_dismiss_new(s: Session = Depends(get_session)):
    dispatcharr_sources.dismiss_new(s, settings_store.get_all(s))
    s.commit()
    return {"ok": True}


class ImportBody(BaseModel):
    ids: list[int] = Field(min_length=1)
    mapping: str = "unfilled"


@router.post("/dispatcharr/import")
def dispatcharr_import(body: ImportBody, s: Session = Depends(get_session)):
    if body.mapping not in scheduler.IMPORT_MAPPING:
        raise HTTPException(400, f"mapping must be one of {', '.join(scheduler.IMPORT_MAPPING)}")
    client, values = _client(s)
    try:
        with client:
            found = dispatcharr_sources.refresh(s, client, values)
    except DispatcharrError as exc:
        raise HTTPException(502, str(exc)) from exc
    created = dispatcharr_sources.import_sources(s, found, body.ids)
    s.commit()
    if not created:
        raise HTTPException(400, "None of those sources can be imported")
    ids = [src.id for src in created]
    scheduler.reschedule()
    scheduler.run_now(scheduler.job_import_sources, ids, body.mapping, job_id="import-sources")
    snap = dispatcharr_sources.snapshot(s)
    return {"created": [_out(src, snap) for src in created]}


def _linked_source(s: Session, source_id: int) -> Source:
    src = s.get(Source, source_id)
    if src is None:
        raise HTTPException(404, "Source not found")
    if src.dispatcharr_id is None:
        raise HTTPException(400, "This source isn't linked to Dispatcharr")
    return src


@router.post("/{source_id}/dispatcharr/use-new-url")
def dispatcharr_use_new_url(source_id: int, s: Session = Depends(get_session)):
    """Switch to the URL Dispatcharr has now, and download it."""
    src = _linked_source(s, source_id)
    notice = dispatcharr_sources.source_notice(src, dispatcharr_sources.snapshot(s)) or {}
    if notice.get("notice") != "url_changed":
        raise HTTPException(400, "Dispatcharr's URL for this source hasn't changed")
    src.location = src.dispatcharr_url = notice["new_url"]
    s.commit()
    scheduler.run_now(scheduler.job_refresh_source, src.id, job_id=f"refresh-now-{src.id}")
    return _out(src, dispatcharr_sources.snapshot(s))


@router.post("/{source_id}/dispatcharr/keep-current")
def dispatcharr_keep_current(source_id: int, s: Session = Depends(get_session)):
    """Keep this source's URL; say nothing more until Dispatcharr's changes again."""
    src = _linked_source(s, source_id)
    notice = dispatcharr_sources.source_notice(src, dispatcharr_sources.snapshot(s)) or {}
    if notice.get("notice") == "url_changed":
        src.dispatcharr_url = notice["new_url"]
    s.commit()
    return _out(src, dispatcharr_sources.snapshot(s))


@router.post("/{source_id}/dispatcharr/unlink")
def dispatcharr_unlink(source_id: int, s: Session = Depends(get_session)):
    """Make it a plain source, and don't link it again by URL at the next sync."""
    src = _linked_source(s, source_id)
    src.dispatcharr_id, src.dispatcharr_url = None, None
    src.dispatcharr_unlinked = True
    s.commit()
    return _out(src, dispatcharr_sources.snapshot(s))


@router.post("")
def create_source(body: SourceBody, s: Session = Depends(get_session)):
    _validate(body)
    if s.scalar(select(Source).where(Source.name == body.name.strip())):
        raise HTTPException(400, "A source with that name already exists")
    _check_same_address(s, body)
    last = s.scalar(select(Source.priority).order_by(Source.priority.desc()).limit(1))
    src = Source(**{**body.model_dump(exclude={"same_address"}), "name": body.name.strip(), "location": body.location.strip()},
                 priority=(last or 0) + 10)
    s.add(src)
    s.commit()
    scheduler.reschedule()
    scheduler.run_now(scheduler.job_refresh_source, src.id, job_id=f"refresh-now-{src.id}")
    return _out(src)


class RowsBody(BaseModel):
    """What's set in the Sources page's rows, by source id: how often it's checked, and whether it's on."""
    hours: dict[int, Annotated[float, Field(ge=0.25, le=24 * 14)]] = {}
    enabled: dict[int, bool] = {}


@router.put("/rows")
def save_rows(body: RowsBody, s: Session = Depends(get_session)):
    """The guide is rebuilt only if a source was turned on or off: when it's checked doesn't change it."""
    switched = False
    for src in s.scalars(select(Source).where(Source.id.in_({*body.hours, *body.enabled}))):
        src.refresh_hours = body.hours.get(src.id, src.refresh_hours)
        on = body.enabled.get(src.id, src.enabled)
        switched |= on != src.enabled
        src.enabled = on
    s.commit()
    scheduler.reschedule()
    if switched:
        scheduler.request_build()
    return {"rebuilding": switched}


@router.put("/{source_id}")
def update_source(source_id: int, body: SourceBody, s: Session = Depends(get_session)):
    _validate(body)
    src = s.get(Source, source_id)
    if src is None:
        raise HTTPException(404, "Source not found")
    clash = s.scalar(select(Source).where(Source.name == body.name.strip(), Source.id != source_id))
    if clash:
        raise HTTPException(400, "A source with that name already exists")
    if src.location != body.location.strip():
        _check_same_address(s, body, source_id)
    location_changed = src.location != body.location.strip() or src.time_offset_minutes != body.time_offset_minutes
    for k, v in body.model_dump(exclude={"same_address"}).items():
        setattr(src, k, v.strip() if isinstance(v, str) and k in ("name", "location") else v)
    s.commit()
    scheduler.reschedule()
    if location_changed:
        scheduler.run_now(scheduler.job_refresh_source, src.id, job_id=f"refresh-now-{src.id}")
    else:
        scheduler.request_build()
    return _out(src)


@router.delete("/{source_id}")
def delete_source(source_id: int, s: Session = Depends(get_session)):
    src = s.get(Source, source_id)
    if src is None:
        raise HTTPException(404, "Source not found")
    s.delete(src)
    s.commit()
    cached_path(source_id).unlink(missing_ok=True)
    scheduler.reschedule()
    scheduler.request_build(delay=5)
    return {"ok": True}


@router.post("/{source_id}/refresh")
def refresh(source_id: int, force: bool = False, s: Session = Depends(get_session)):
    """`force`: download the whole file and read it even if it hasn't changed."""
    if s.get(Source, source_id) is None:
        raise HTTPException(404, "Source not found")
    scheduler.run_now(scheduler.job_refresh_source, source_id, True, force, job_id=f"refresh-now-{source_id}")
    return {"ok": True}


class ReorderBody(BaseModel):
    ids: list[int]


@router.post("/reorder")
def reorder(body: ReorderBody, s: Session = Depends(get_session)):
    for i, sid in enumerate(body.ids):
        src = s.get(Source, sid)
        if src is not None:
            src.priority = (i + 1) * 10
    s.flush()
    # Channels nobody ordered by hand follow the new order; the guide is built with it.
    reordered = follow_source_order(s)
    s.commit()
    scheduler.request_build(delay=2)
    return {"ok": True, "reordered": reordered}


@router.get("/{source_id}/channels")
def source_channels(source_id: int, q: str = "", limit: int = 25, s: Session = Depends(get_session)):
    return search_source_channels(s, q, source_id, min(limit, 200))


@router.post("/upload")
def upload(file: UploadFile, s: Session = Depends(get_session)):
    """Keep an uploaded guide file. One a source already reads is never written over: a second
    "guide.xml" gets a name of its own, and its source reads it because its path is new."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "upload.xml")[:120] or "upload.xml"
    dest, n = UPLOAD_DIR / name, 1
    used = set(s.scalars(select(Source.location).where(Source.kind == "file")))
    stem, dot, ending = name.partition(".")
    while str(dest) in used:
        n += 1
        dest = UPLOAD_DIR / f"{stem}-{n}{dot}{ending}"
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"path": str(dest)}
