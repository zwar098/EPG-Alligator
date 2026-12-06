"""Content types and output templates: read, save, and preview against real guide data."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, scheduler, settings_store
from ..db import get_session
from ..formatting.formats import (ALIASES, ART_VARS, DEFAULT_FORMATS, OPTION_KEYS, VARIABLE_GROUPS, VARIABLES,
                                  format_problems, normalize_formats, validate_formats)
from ..formatting.template import FILTER_HELP, TemplateError
from ..models import OutputChannel, OutputProgramme
from ..pipeline import make_formatter

router = APIRouter(prefix="/api/formats", dependencies=[Depends(auth.require_user)])


@router.get("")
def get_formats(s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    return {
        "formats": normalize_formats(values.get("formats")),
        "defaults": DEFAULT_FORMATS,
        "variables": VARIABLES,
        # As the Formats page lists them; artwork ones are only for the Artwork URL.
        "variable_groups": [{"name": name, "variables": list(group), "artwork": bool(set(group) & ART_VARS)}
                            for name, group in VARIABLE_GROUPS],
        "filters": FILTER_HELP,
        "options": OPTION_KEYS,
        "gamethumbs_base_url": values.get("gamethumbs_base_url") or "",
    }


class FormatsBody(BaseModel):
    formats: dict[str, Any]


@router.put("")
def put_formats(body: FormatsBody, s: Session = Depends(get_session)):
    formats = normalize_formats(body.formats)
    problems = validate_formats(formats)
    if problems:
        raise HTTPException(400, "; ".join(problems[:10]))
    settings_store.set_many(s, {"formats": formats})
    s.commit()
    scheduler.request_build(delay=2)
    return {"formats": formats}


@router.post("/check")
def check(body: FormatsBody):
    """Every problem in a draft, by type: what keeps the Formats page from saving it."""
    return {"problems": format_problems(normalize_formats(body.formats))}


class PreviewBody(BaseModel):
    formats: dict[str, Any]
    type_id: str
    limit: int = 8


# What the build stores alongside a programme once it's formatted: not part of what it formats.
_STORED = {"_out", "_prov", "_sources", "_method"}


def _raw(data: dict) -> dict:
    """The programme as the build formatted it. The build's own notes stay, since formatting reads
    them (`_league`, `_espn_note`, `_espn_dated`, `_played`, `_tmdb`): without them a preview could
    differ from the guide."""
    return {k: v for k, v in data.items() if k not in _STORED}


@router.post("/preview")
def preview(body: PreviewBody, s: Session = Depends(get_session)):
    """Classify upcoming programmes with the draft formats and render a sample of one type."""
    formats = normalize_formats(body.formats)
    problems = validate_formats(formats)
    try:
        formatter = make_formatter(settings_store.get_all(s), formats)
    except (TemplateError, Exception) as exc:  # noqa: BLE001 - a broken draft must not 500
        return {"counts": {}, "samples": [], "problems": problems or [str(exc)]}

    now = int(time.time())
    rows = s.execute(
        select(OutputProgramme, OutputChannel.name)
        .join(OutputChannel, OutputChannel.id == OutputProgramme.channel_id)
        .where(OutputProgramme.stop > now, OutputProgramme.start < now + 2 * 86400,
               OutputChannel.ignored.is_(None))  # the guide may predate an ignore change
        .order_by(OutputProgramme.start)
        .limit(4000)
    ).all()

    counts: dict[str, int] = {t["id"]: 0 for t in formats["types"]}
    samples, seen_titles = [], set()
    for prog, ch_name in rows:
        raw = _raw(prog.data)
        t, why = formatter.classify_why(raw, prog.start, prog.stop)
        counts[t["id"]] = counts.get(t["id"], 0) + 1
        if t["id"] != body.type_id or len(samples) >= min(body.limit, 30):
            continue
        key = (raw.get("title"), raw.get("sub_title"))
        if key in seen_titles:
            continue
        seen_titles.add(key)
        out = formatter.format(raw, prog.start, prog.stop)
        values = formatter.variables(raw, t, prog.start, prog.stop)
        samples.append({
            "channel": ch_name,
            "start": prog.start,
            "stop": prog.stop,
            "why": why,
            "before": {k: raw.get(k) for k in ("title", "sub_title", "desc", "icon", "categories")},
            "after": {k: out.get(k) for k in ("title", "sub_title", "desc", "icon", "categories")},
            "variables": {k: v for k, v in values.items() if v not in (None, "", []) and k not in ("desc", *ALIASES) and not k.startswith("_")},
            "art": formatter.art_link(t, values),  # what the type's URL builder makes, if it has one
        })
    return {"counts": counts, "samples": samples, "problems": problems, "scanned": len(rows)}
