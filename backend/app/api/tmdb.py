"""TMDB: test a key, list what builds looked up, search, and fix matches."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, settings_store
from ..db import get_session
from ..metadata import store
from ..metadata.tmdb import Tmdb, TmdbError, TmdbKeyError, page_url, poster_url
from ..models import TmdbTitle

router = APIRouter(prefix="/api/tmdb", dependencies=[Depends(auth.require_user)])


def _api(s: Session, key: str | None = None) -> Tmdb:
    values = settings_store.get_all(s)
    key = (key or "").strip() or values.get("tmdb_api_key")
    if not key:
        raise HTTPException(400, "Add a TMDB API key in Settings › TMDB first")
    return Tmdb(key, values.get("tmdb_language") or "en-US")


class TestBody(BaseModel):
    tmdb_api_key: str | None = None  # test this instead of the saved key


@router.post("/test")
def test(body: TestBody, s: Session = Depends(get_session)):
    with _api(s, body.tmdb_api_key) as api:
        try:
            api.test()
        except TmdbKeyError as exc:
            raise HTTPException(400, f"{exc}. Check it on TMDB's API settings page.") from exc
        except TmdbError as exc:
            raise HTTPException(502, str(exc)) from exc
    return {"ok": True}


@router.get("/titles")
def titles(s: Session = Depends(get_session)):
    rows = s.scalars(select(TmdbTitle).order_by(TmdbTitle.listings.desc(), TmdbTitle.title)).all()
    return {"titles": [store.as_dict(r) for r in rows]}


@router.get("/search")
def search(q: str, media: str = "tv", s: Session = Depends(get_session)):
    if media not in ("tv", "movie"):
        raise HTTPException(400, "media must be tv or movie")
    if not q.strip():
        return {"results": []}
    with _api(s) as api:
        try:
            found = api.search(media, q.strip())
        except TmdbError as exc:
            raise HTTPException(502, str(exc)) from exc
    return {"results": [{
        "id": c["id"], "media": media, "name": c["name"], "year": c["year"], "overview": c["overview"],
        "countries": c["countries"], "poster": poster_url(c["poster"]).replace("/w500/", "/w154/") if c["poster"] else None,
        "url": page_url(media, c["id"]),
    } for c in found[:12]]}


class PinBody(BaseModel):
    key: str
    action: str  # match | none | clear
    id: int | None = None
    media: str | None = None


@router.post("/titles/pin")
def pin(body: PinBody, s: Session = Depends(get_session)):
    row = s.get(TmdbTitle, body.key)
    if row is None:
        raise HTTPException(404, "That title isn't in the list any more")
    if body.action == "clear":
        row.pin = None  # matched again by the next build
        row.status, row.tmdb_id, row.tmdb_name, row.tmdb_year, row.poster = "pending", None, None, None, None
    elif body.action == "none":
        row.pin = {"none": True}
        row.status, row.tmdb_id, row.tmdb_name, row.tmdb_year, row.poster = "skipped", None, None, None, None
    elif body.action == "match":
        media = body.media or row.media
        if not body.id or media not in ("tv", "movie"):
            raise HTTPException(400, "Pick a show or movie")
        with _api(s) as api:
            try:
                found = api.details(media, body.id)
            except TmdbError as exc:
                raise HTTPException(502, str(exc)) from exc
        if not found:
            raise HTTPException(404, "TMDB doesn't have that one")
        row.pin = {"id": body.id, "media": media}
        row.media, row.status = media, "matched"
        row.tmdb_id, row.tmdb_name, row.tmdb_year, row.poster = found["id"], found["name"], found["year"], found["poster"]
    else:
        raise HTTPException(400, "action must be match, none or clear")
    s.commit()
    return store.as_dict(row)
