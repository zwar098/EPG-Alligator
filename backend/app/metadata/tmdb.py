"""The TMDB API, trimmed to what the guide uses, with answers cached in DATA_DIR.

A key is either TMDB's v3 "API key" (32 characters, sent as ?api_key=) or its v4 "API read access
token" (a long JWT, sent as a Bearer header); both are on the account's API settings page.

Answers are kept in tmdb_cache.json so a build only asks TMDB about what's new: searches for a
month (a week when nothing was found), show and movie details for a week and a quarter, a season's
episodes for a week (three days for a show's latest season, which gains episodes as it airs).
TMDB allows about 50 requests a second; a few at a time, backing off when it says to, stays well
under that.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Callable

import httpx

from .. import config

log = logging.getLogger(__name__)

API = "https://api.themoviedb.org/3"
IMAGES = "https://image.tmdb.org/t/p"
TIMEOUT = 15
DAY = 86400
TTL = {"search": 30 * DAY, "miss": 7 * DAY, "tv": 7 * DAY, "movie": 90 * DAY, "season": 7 * DAY, "latest": 3 * DAY}
CAST = 6  # actors kept per show or movie


class TmdbError(Exception):
    """TMDB couldn't be asked (network, server) — try again next build."""


class TmdbKeyError(TmdbError):
    """TMDB turned the key down."""


def image(path: str | None, size: str) -> str | None:
    return f"{IMAGES}/{size}{path}" if path else None


def poster_url(path):
    return image(path, "w500")


def backdrop_url(path):
    return image(path, "w780")


def still_url(path):
    return image(path, "original")  # stills only come in w92, w185, w300 or original


def page_url(media: str, tmdb_id: int) -> str:
    return f"https://www.themoviedb.org/{'movie' if media == 'movie' else 'tv'}/{tmdb_id}"


ENGLISH = ("US", "GB", "CA", "AU", "NZ", "IE")  # countries whose names for a show count

# ------------------------------------------------------------------ cache

_lock = threading.Lock()
_cache: dict[str, list] | None = None  # key -> [value, saved at, lifetime]


def _path():
    return config.DATA_DIR / "tmdb_cache.json"


def _load() -> dict[str, list]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            _cache = {}
        except Exception:  # noqa: BLE001 - a damaged file just means asking again
            log.warning("Couldn't read %s; TMDB answers will be fetched again", _path())
            _cache = {}
    return _cache


def save_cache() -> None:
    with _lock:
        cache = _load()
        now = time.time()
        for k in [k for k, (_, at, ttl) in cache.items() if now - at > ttl]:
            del cache[k]
        try:
            _path().write_text(json.dumps(cache), encoding="utf-8")
        except OSError as exc:
            log.warning("Couldn't save TMDB answers: %s", exc)


def clear_cache(prefix: str = "") -> None:
    with _lock:
        cache = _load()
        for k in [k for k in cache if k.startswith(prefix)]:
            del cache[k]


# ------------------------------------------------------------------ client


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and len(date) >= 4 and date[:4].isdigit() else None


class Tmdb:
    """One build's (or one request's) connection. `get` is replaceable for tests."""

    def __init__(self, key: str, language: str = "en-US", get: Callable[[str, dict], Any] | None = None):
        self.key = (key or "").strip()
        self.language = language or "en-US"
        self.region = self.language.split("-")[1].upper() if "-" in self.language else "US"
        self.lang = self.language.split("-")[0].lower()
        self.calls = 0
        self._client: httpx.Client | None = None
        self._get = get or self._http_get

    def close(self) -> None:
        if self._client:
            self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _http_get(self, path: str, params: dict) -> Any:
        if self._client is None:
            bearer = len(self.key) > 40 and "." in self.key  # a v4 read access token
            self._client = httpx.Client(
                timeout=TIMEOUT,
                headers={"Accept": "application/json", **({"Authorization": f"Bearer {self.key}"} if bearer else {})},
                params={} if bearer else {"api_key": self.key},
            )
        for attempt in range(4):
            try:
                r = self._client.get(f"{API}{path}", params=params)
            except httpx.HTTPError as exc:
                if attempt == 3:
                    raise TmdbError(f"TMDB couldn't be reached: {type(exc).__name__}") from exc
                time.sleep(1 + attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(float(r.headers.get("Retry-After") or 1 + attempt), 10))
                continue
            if r.status_code == 401:
                raise TmdbKeyError("TMDB turned the API key down")
            if r.status_code == 404:
                return None
            if r.status_code >= 400:
                raise TmdbError(f"TMDB answered {r.status_code}")
            return r.json()
        raise TmdbError("TMDB is busy; try again later")

    def get(self, path: str, **params) -> Any:
        self.calls += 1
        return self._get(path, {"language": self.language, **params})

    def _cached(self, key: str, ttl: Callable[[Any], int], fetch: Callable[[], Any]) -> Any:
        key = f"{self.language}|{key}"
        with _lock:
            hit = _load().get(key)
        if hit and time.time() - hit[1] <= hit[2]:
            return hit[0]
        value = fetch()
        with _lock:
            _load()[key] = [value, time.time(), ttl(value)]
        return value

    def test(self) -> None:
        """Raises TmdbKeyError for a bad key, TmdbError when TMDB can't be reached."""
        if not self.key:
            raise TmdbKeyError("No TMDB API key")
        self.get("/authentication")

    # -------------------------------------------------------------- lookups

    def search(self, media: str, query: str, year: int | None = None) -> list[dict]:
        """Candidates: id, name, original_name, year, popularity, countries, poster, overview."""
        def fetch():
            params = {"query": query, "include_adult": "false"}
            if year and media == "movie":
                params["year"] = year
            data = self.get(f"/search/{media}", **params) or {}
            return [_candidate(media, r) for r in (data.get("results") or [])[:20]]

        return self._cached(f"search2|{media}|{query.lower()}|{year or ''}",
                            lambda v: TTL["search"] if v else TTL["miss"], fetch)

    def details(self, media: str, tmdb_id: int) -> dict | None:
        return self.movie(tmdb_id) if media == "movie" else self.show(tmdb_id)

    def show(self, tmdb_id: int) -> dict | None:
        def fetch():
            r = self.get(f"/tv/{tmdb_id}", append_to_response="content_ratings,credits")
            if not r:
                return None
            ratings = {x.get("iso_3166_1"): x.get("rating") for x in (r.get("content_ratings") or {}).get("results") or []}
            return {
                **_candidate("tv", r),
                "media": "tv",
                "genres": [g["name"] for g in r.get("genres") or []],
                "backdrop": r.get("backdrop_path"),
                "rating": ratings.get(self.region) or None,
                "vote": r.get("vote_average"), "votes": r.get("vote_count") or 0,
                "cast": [c["name"] for c in ((r.get("credits") or {}).get("cast") or [])[:CAST]],
                "seasons": [{"number": s.get("season_number"), "air_date": s.get("air_date"),
                             "episodes": s.get("episode_count")} for s in r.get("seasons") or []],
                "first_air_date": r.get("first_air_date") or None, "last_air_date": r.get("last_air_date") or None,
                "in_production": bool(r.get("in_production")),
            }

        return self._cached(f"tv2|{tmdb_id}", lambda v: TTL["tv"] if v else TTL["miss"], fetch)

    def other_names(self, tmdb_id: int) -> list[str]:
        """What a show is called elsewhere in English: "The Great British Bake Off" is "The Great
        British Baking Show" in the US."""
        def fetch():
            r = self.get(f"/tv/{tmdb_id}/alternative_titles") or {}
            return [x["title"] for x in r.get("results") or []
                    if x.get("title") and x.get("iso_3166_1") in (*ENGLISH, self.region)]

        return self._cached(f"names|{tmdb_id}", lambda v: TTL["search"] if v else TTL["miss"], fetch)

    def movie(self, tmdb_id: int) -> dict | None:
        def fetch():
            r = self.get(f"/movie/{tmdb_id}", append_to_response="credits,release_dates")
            if not r:
                return None
            cert = None
            for country in (r.get("release_dates") or {}).get("results") or []:
                if country.get("iso_3166_1") == self.region:
                    cert = next((d["certification"] for d in country.get("release_dates") or [] if d.get("certification")), None)
            credits = r.get("credits") or {}
            return {
                **_candidate("movie", r),
                "media": "movie",
                "genres": [g["name"] for g in r.get("genres") or []],
                "backdrop": r.get("backdrop_path"),
                "rating": cert,
                "vote": r.get("vote_average"), "votes": r.get("vote_count") or 0,
                "cast": [c["name"] for c in (credits.get("cast") or [])[:CAST]],
                "directors": [c["name"] for c in credits.get("crew") or [] if c.get("job") == "Director"][:3],
                "runtime": r.get("runtime") or None,
            }

        return self._cached(f"movie2|{tmdb_id}", lambda v: TTL["movie"] if v else TTL["miss"], fetch)

    def season(self, tmdb_id: int, number: int, latest: bool = False) -> list[dict]:
        """A season's episodes: season, episode, name, overview, air_date, still."""
        def fetch():
            r = self.get(f"/tv/{tmdb_id}/season/{number}") or {}
            return [{"season": e.get("season_number"), "episode": e.get("episode_number"), "name": e.get("name") or "",
                     "overview": e.get("overview") or "", "air_date": e.get("air_date"), "still": e.get("still_path")}
                    for e in r.get("episodes") or []]

        return self._cached(f"season|{tmdb_id}|{number}", lambda _: TTL["latest" if latest else "season"], fetch)


def _candidate(media: str, r: dict) -> dict:
    name = r.get("title") if media == "movie" else r.get("name")
    original = r.get("original_title") if media == "movie" else r.get("original_name")
    date = r.get("release_date") if media == "movie" else r.get("first_air_date")
    return {
        "id": r.get("id"), "name": name or "", "original_name": original or "", "year": _year(date),
        "popularity": r.get("popularity") or 0,
        "countries": r.get("origin_country") or [c.get("iso_3166_1") for c in r.get("production_countries") or []],
        "poster": r.get("poster_path"), "overview": r.get("overview") or "", "language": r.get("original_language"),
    }
