"""Content types and output templates: read, save, and preview against real guide data."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import auth, scheduler, settings_store
from ..db import get_session
from ..formatting.formats import (ALIASES, ART_VARS, DEFAULT_FORMATS, OPTION_KEYS, VARIABLE_GROUPS, VARIABLES,
                                  format_problems, normalize_formats, validate_formats)
from ..formatting.template import FILTER_HELP, TemplateError
from ..preview import classified, reading
from .system import check_settings

# Settings shown on the Formats page, saved with the formats and previewed before that.
STYLE_KEYS = ("sport_naming", "matchup_style", "rank_style", "gamethumbs_base_url")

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
        "styles": {k: values[k] for k in STYLE_KEYS},
    }


def _checked_styles(styles: dict[str, Any] | None) -> dict[str, Any]:
    return check_settings({k: v for k, v in (styles or {}).items() if k in STYLE_KEYS})


class FormatsBody(BaseModel):
    formats: dict[str, Any]
    styles: dict[str, Any] | None = None  # STYLE_KEYS; those left out stay as they are


@router.put("")
def put_formats(body: FormatsBody, s: Session = Depends(get_session)):
    formats = normalize_formats(body.formats)
    problems = validate_formats(formats)
    if problems:
        raise HTTPException(400, "; ".join(problems[:10]))
    styles = _checked_styles(body.styles)
    settings_store.set_many(s, {"formats": formats, **styles})
    s.commit()
    scheduler.request_build(delay=2)
    values = settings_store.get_all(s)
    return {"formats": formats, "styles": {k: values[k] for k in STYLE_KEYS}}


@router.post("/check")
def check(body: FormatsBody):
    """Every problem in a draft, by type: what keeps the Formats page from saving it."""
    return {"problems": format_problems(normalize_formats(body.formats))}


class PreviewBody(BaseModel):
    formats: dict[str, Any]
    type_id: str
    limit: int = 8
    styles: dict[str, Any] | None = None  # as edited, not saved yet


@router.post("/preview")
def preview(body: PreviewBody, s: Session = Depends(get_session)):
    """Classify upcoming programmes with the draft formats and render a sample of one type. The
    classification is remembered per draft (see app/preview.py), so switching types is quick."""
    with reading:
        return _preview(body, s)


def _preview(body: PreviewBody, s: Session) -> dict:
    formats = normalize_formats(body.formats)
    problems = validate_formats(formats)
    styles = _checked_styles(body.styles)
    try:
        done = classified(s, {**settings_store.get_all(s), **styles}, formats)
    except (TemplateError, Exception) as exc:  # noqa: BLE001 - a broken draft must not 500
        return {"counts": {}, "samples": [], "problems": problems or [str(exc)]}

    formatter = done.formatter
    now = int(time.time())
    samples, seen_titles = [], set()
    for row in done.rows:
        if row.type_id != body.type_id or row.stop <= now:
            continue
        if len(samples) >= min(body.limit, 30):
            break
        key = (row.raw.get("title"), row.raw.get("sub_title"))
        if key in seen_titles:
            continue
        seen_titles.add(key)
        t = row.type
        out = formatter.format(row.raw, row.start, row.stop)
        values = formatter.variables(row.raw, t, row.start, row.stop)
        samples.append({
            "channel": row.channel,
            "start": row.start,
            "stop": row.stop,
            "why": row.why,
            "before": {k: row.raw.get(k) for k in ("title", "sub_title", "desc", "icon", "categories")},
            "after": {k: out.get(k) for k in ("title", "sub_title", "desc", "icon", "categories")},
            "variables": {k: v for k, v in values.items() if v not in (None, "", []) and k not in ("desc", *ALIASES) and not k.startswith("_")},
            "art": formatter.art_link(t, values),  # what the type's URL builder makes, if it has one
        })
    return {"counts": done.counts, "samples": samples, "problems": problems, "scanned": len(done.rows)}
