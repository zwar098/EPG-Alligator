"""The TMDB page's list of looked-up titles, and your fixes, in the tmdb_titles table."""

from __future__ import annotations

import time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import TmdbTitle
from .enrich import Title

# A title this build didn't look up (out of the guide, or its type unticked) leaves the page, unless
# you fixed it: your fix is kept for when it comes back.


def pins(s: Session) -> dict[str, dict]:
    return {k: p for k, p in s.execute(select(TmdbTitle.key, TmdbTitle.pin).where(TmdbTitle.pin.is_not(None)))}


def record(s: Session, titles: list[Title], names: dict[str, str]) -> None:
    """Save what this build found. `names` turns type ids into names for the page."""
    now = int(time.time())
    rows = {r.key: r for r in s.scalars(select(TmdbTitle).where(TmdbTitle.key.in_([t.key for t in titles])))}
    for t in titles:
        row = rows.get(t.key) or TmdbTitle(key=t.key)
        if row.key not in rows:
            s.add(row)
        if t.status == "error" and row.status:
            row.seen_at = now  # TMDB couldn't be asked: keep what the last build found
            continue
        m = t.match or {}
        row.title, row.media, row.status = t.name, t.media, t.status
        row.tmdb_id, row.tmdb_name, row.tmdb_year, row.poster = m.get("id"), m.get("name"), m.get("year"), m.get("poster")
        row.listings = len(t.listings)
        row.types = sorted(names.get(x, x) for x in t.types)
        row.seen_at = now
    s.execute(delete(TmdbTitle).where(TmdbTitle.seen_at < now, TmdbTitle.pin.is_(None)))


def as_dict(r: TmdbTitle) -> dict:
    from .tmdb import page_url, poster_url

    return {
        "key": r.key, "title": r.title, "media": r.media, "status": r.status, "pinned": bool(r.pin),
        "tmdb_id": r.tmdb_id, "tmdb_name": r.tmdb_name, "tmdb_year": r.tmdb_year,
        "poster": poster_url(r.poster).replace("/w500/", "/w154/") if r.poster else None,
        "url": page_url(r.media, r.tmdb_id) if r.tmdb_id else None,
        "listings": r.listings, "types": r.types or [], "seen_at": r.seen_at,
    }
