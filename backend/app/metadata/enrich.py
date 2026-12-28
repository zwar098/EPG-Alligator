"""Filling listings in from TMDB during a build (see tmdb.py for the API, matching.py for the rules).

Which listings: those whose content type is ticked in Settings (Movies, Series, Kids and Other
by default), apart from paid programming and placeholders like "Sign Off". It runs after the
category guesses, so a news show or a sports channel's studio show is already News or Sports
Shows and only looked up if that type is ticked. Movies are searched as films, everything else
as TV. A title TMDB has no show by is tried by a shorter name ("Comics Unleashed With Byron
Allen" is "Comics Unleashed" there), and, when its listings have no episode details, as a film
that fits the time slot: TMDB files holiday specials ("Rudolph the Red-Nosed Reindeer") and
the odd film in Other ("Die Hard" on ABC) as films.
Listings are grouped by title, so a build asks once per show.

What it fills, by default only where the sources left it empty:
- a show's episode: title, plot, season and episode numbers, first air date, and its still;
- a show or movie: plot (when there's no episode plot), year (movies), genres, cast and
  director, rating (TV-14, PG-13) and TMDB's score;
- artwork: the poster, or a landscape picture (the episode's still, else the show's backdrop).

"Always use TMDB artwork" replaces the sources' artwork too. "Use TMDB's details over the
sources'" replaces the plot, episode title, numbers and air date with a matched episode's (or a
movie's plot and year); the title, times and live/new flags always stay the sources', except a
"Show - Episode" title (local stations): once TMDB has the show, the title is the show and the
episode goes in the subtitle, where it was usually empty (or said the same again).

Genres become categories where a listing has none (unless that would change its content type:
"NBC News Daily" stays News), or are added to a listing in Other, which moves it out. Sports
types never get them.

Your fixes on the TMDB page (a different show or movie, or "don't match") are kept in
tmdb_titles.pin and win over the search.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Callable

from . import matching
from .tmdb import Tmdb, TmdbError, TmdbKeyError, backdrop_url, page_url, poster_url, still_url

log = logging.getLogger(__name__)

WORKERS = 4
DEFAULT_TYPES = ["movie", "series", "kids", "other"]
ARTWORK = ("poster", "landscape", "none")

# TMDB's genres as the categories the content types know ("Kids" is Kids' "children"; TV's
# "Family" is left out: it's on plenty of sitcoms, and Kids would take them).
TV_GENRES = {
    "Action & Adventure": "Action", "Animation": "Animated", "Comedy": "Comedy", "Crime": "Crime drama",
    "Documentary": "Documentary", "Drama": "Drama", "Kids": "Children", "Mystery": "Mystery", "News": "News",
    "Reality": "Reality", "Sci-Fi & Fantasy": "Science fiction", "Soap": "Soap", "Talk": "Talk",
    "War & Politics": "War", "Western": "Western",
}
MOVIE_GENRES = {"Science Fiction": "Science fiction", "TV Movie": None}


@dataclass
class Options:
    enabled: bool = False
    key: str = ""
    language: str = "en-US"
    types: set[str] = field(default_factory=lambda: set(DEFAULT_TYPES))
    artwork: str = "poster"
    always_art: bool = False
    prefer: bool = False


def options(values: dict) -> Options:
    types = values.get("tmdb_types")
    art = values.get("tmdb_artwork") or "poster"
    return Options(
        enabled=bool(values.get("tmdb_enabled")) and bool(values.get("tmdb_api_key")),
        key=values.get("tmdb_api_key") or "",
        language=values.get("tmdb_language") or "en-US",
        types=set(types if isinstance(types, list) else DEFAULT_TYPES),
        artwork=art if art in ARTWORK else "poster",
        always_art=bool(values.get("tmdb_always_artwork")),
        prefer=bool(values.get("tmdb_prefer_details")),
    )


def title_key(media: str, name: str, year: int | None = None) -> str:
    """How a title is stored on the TMDB page: 'tv|greys anatomy', 'movie|halloween|1978'."""
    return f"{media}|{matching.norm(name)}" + (f"|{year}" if media == "movie" and year else "")


@dataclass
class Title:
    key: str
    media: str
    name: str  # as listed, without a "(2011)" or "(US)" tag
    year: int | None
    country: str | None
    listings: list[int] = field(default_factory=list)
    shown: int = 0  # how many of them are in the guide, not only looked back at
    types: set[str] = field(default_factory=set)
    match: dict | None = None  # the show or movie's details
    status: str = "not_found"  # matched | not_found | error | skipped (you said don't match)
    latest: str | None = None  # the newest day one of its listings' episodes first aired
    new: bool = False  # one of its listings is a new episode
    minutes: int = 0  # its longest listing's slot
    episodic: bool = False  # one of its listings has a season, episode or episode title


@dataclass
class Want:
    """One listing to fill in."""
    index: int
    data: dict
    type_id: str
    is_other: bool
    is_sports: bool


class Enricher:
    def __init__(self, api: Tmdb, opts: Options, pins: dict[str, dict] | None = None):
        self.api = api
        self.opts = opts
        self.pins = pins or {}
        self.titles: dict[str, Title] = {}
        self.filled = 0
        self.episodes = 0
        self.error: str | None = None

    # -------------------------------------------------------------- which listings

    def collect(self, listings: list[dict], classify: Callable[[int, dict], str], is_skipped: Callable[[dict], bool],
                sports_types: set[str], span: Callable[[int], tuple[int, int]] | None = None,
                shown: Callable[[int], bool] = lambda i: True) -> list[Want]:
        wants = []
        for i, d in enumerate(listings):
            tid = classify(i, d)
            if tid not in self.opts.types or not d.get("title") or is_skipped(d):
                continue
            media = "movie" if tid == "movie" else "tv"
            name, year, country = matching.split_title(d["title"])
            if media == "tv":
                name = matching.show_name(name)  # a TV listing's own year is its episode's, not the show's
            else:
                year = year or d.get("year") or _year(d.get("original_air_date"))
            if not matching.norm(name):
                continue
            key = title_key(media, name, year)
            t = self.titles.get(key) or self.titles.setdefault(key, Title(key, media, name, year, country))
            t.listings.append(len(wants))
            t.shown += shown(i)
            t.types.add(tid)
            start, stop = span(i) if span else (0, 0)
            aired = (d.get("original_air_date") or "")[:10]
            if aired and start and not d.get("is_new") and \
                    aired >= matching.days_before(datetime.fromtimestamp(start, timezone.utc).date().isoformat(), 1):
                aired = ""  # a rerun "first aired" the day it's on: some sources give the showing's own date
            if aired and (not t.latest or aired > t.latest):
                t.latest = aired
            t.new = t.new or bool(d.get("is_new"))
            t.minutes = max(t.minutes, (stop - start) // 60)
            t.episodic = t.episodic or bool(d.get("season") or d.get("episode") or d.get("sub_title"))
            wants.append(Want(i, d, tid, tid == "other", tid in sports_types))
        return wants

    # -------------------------------------------------------------- matching

    def resolve(self, t: Title) -> None:
        pin = self.pins.get(t.key)
        if pin and pin.get("none"):
            t.status = "skipped"
            return
        if pin and pin.get("id"):
            t.media = pin.get("media") or t.media
            t.match = self.api.details(t.media, int(pin["id"]))
        else:
            t.match = self.find(t, t.media)
            if not t.match and t.media == "tv":
                who = matching.host(t.name)
                for name in matching.shorter_names(t.name):
                    # Without the host's name, TMDB's show must name them: many shows share a short name.
                    dropped = who and matching.norm(who) not in matching.norm(name)
                    t.match = self.find(t, "tv", name, only=True,
                                        accept=(lambda s: matching.names_host(s, who)) if dropped else None)
                    if t.match:
                        break
            if not t.match and t.media == "tv" and not t.episodic and t.minutes:
                # A film TMDB says nothing about is too obscure to trust ("Women on the Move", 1990).
                film = self.find(t, "movie", accept=lambda f: bool(f.get("overview"))
                                 and matching.film_fits(f.get("runtime"), t.minutes))
                if film:
                    t.media, t.match = "movie", film
            if not t.match:
                t.match = self.find_otherwise(t)
        t.status = "matched" if t.match else "not_found"

    def find_otherwise(self, t: Title) -> dict | None:
        """More ways to look for a title the search has nothing for, surest first. Each still needs a
        name that's exactly the same."""
        plain = matching.without_accents(t.name)
        if plain != t.name and (found := self.find(t, t.media, plain)):
            return found
        if t.media != "tv":
            return None
        if t.types == {"kids"} and len(matching.norm(t.name).split()) >= 3:
            # Many kids' shows are dubbed (Miraculous is French). Elsewhere, another language's show
            # is mostly another show with the same name (an Iranian "Die Hard").
            if found := self.find(t, "tv", plain, only=True, language=""):
                return found
        short = matching.without_edition(plain)
        if short and (found := self.find(t, "tv", short, only=True)):
            return found
        for name in filter(None, (plain, short)):
            if found := self.by_other_name(t, name):
                return found
        return None

    def by_other_name(self, t: Title, name: str) -> dict | None:
        """The show TMDB files under another name: its US one, or an older one ("Judge Mathis" is now
        "Mathis Court"). It has to have been on the air when the listings say."""
        lang, want = self.api.lang, matching.forms(name)
        found = [c for c in self.api.search("tv", name)[:5] if not lang or not c.get("language") or c["language"] == lang]
        for c in found:
            if any(matching.forms(n) & want for n in self.api.other_names(c["id"])):
                show = self.api.details("tv", c["id"])
                if show and matching.airs_then(show, t.latest, t.new, date.today().isoformat()):
                    return show
        return None

    def find(self, t: Title, media: str, name: str | None = None, only: bool = False,
             accept: Callable[[dict], bool] | None = None, language: str | None = None) -> dict | None:
        """The details of the first of up to four candidates that was on the air when the listings
        say, else of the first candidate. The dates only choose between shows of the same name:
        TMDB's end dates go stale ("Open House NYC" ended in 2008 there) and sources mark reruns
        new, so they never rule out the only one. `only`: there must be just one by that name.
        `accept`: a candidate must pass it (a film tried for a TV title has to fit the time slot),
        and only one film may: three "Women on the Move" documentaries are a guess, not a match.
        `language`: in place of the setting's; "" takes any."""
        language = self.api.lang if language is None else language
        name = name or t.name
        year = t.year if media == t.media else None

        def ranked(search_year):
            found = self.api.search(media, name, search_year)
            return matching.ranked(found, name, media, year, t.country, self.api.region, language)

        cands = ranked(year)
        if not cands and year and media == "movie":
            cands = ranked(None)  # searching with the year can miss a film TMDB dates a year off
        if only and len(cands) != 1:
            return None
        today = date.today().isoformat()
        first = None
        films = []
        for c in cands[:4]:
            details = self.api.details(media, c["id"])
            if not details or (accept and not accept(details)):
                continue
            if media == "movie":
                if not accept:
                    return details
                films.append(details)
                continue
            if matching.airs_then(details, t.latest, t.new, today):
                return details
            first = first or details
        if media == "movie":
            return films[0] if len(films) == 1 else None
        return first

    def episode(self, show: dict, d: dict) -> dict | None:
        seasons = show.get("seasons") or []
        latest = matching.latest_season(seasons)
        season, number, sub, date = d.get("season"), d.get("episode"), d.get("sub_title"), d.get("original_air_date")

        def load(n):
            return self.api.season(show["id"], n, latest=n == latest)

        if season and number and season < 1000:  # 2026 / 1203: numbered by date, not TMDB's seasons
            ep = matching.episode_by_number(load(season), season, number)
            if ep and (not sub or matching.generic_episode_name(sub) or matching.norm(ep["name"]) == matching.norm(sub)
                       or matching.generic_episode_name(ep["name"])):
                return ep
        if sub and not matching.generic_episode_name(sub):
            for n in matching.seasons_newest_first(seasons):
                if ep := matching.episode_by_name(load(n), sub):
                    return ep
        if date:
            for n in matching.seasons_for_date(seasons, date):
                if ep := matching.episode_by_date(load(n), date):
                    return ep
        return None

    # -------------------------------------------------------------- the build stage

    def run(self, listings: list[dict], classify, is_skipped, sports_types: set[str],
            progress: Callable[[int, int], None] | None = None,
            span: Callable[[int], tuple[int, int]] | None = None,
            shown: Callable[[int], bool] = lambda i: True) -> dict[int, tuple[dict, dict]]:
        """{listing index: (new data, fields filled -> "tmdb")} for the listings TMDB matched.
        `span` gives a listing's start and stop (epoch seconds). `shown`: whether it's in the
        guide; the others are filled in too, but not counted."""
        wants = self.collect(listings, classify, is_skipped, sports_types, span, shown)
        titles = list(self.titles.values())
        out: dict[int, tuple[dict, dict]] = {}
        done = 0

        def work(t: Title):
            if self.error:
                return []
            try:
                self.resolve(t)
                if not t.match:
                    return []
                res = []
                for w in (wants[j] for j in t.listings):
                    look = w.data
                    # "Show - Episode" with nothing else to go on: find the episode by that name. Not
                    # before an air date: "Paternity Questions" is Part 1 by name, Part 2 by its date.
                    if t.media == "tv" and not (look.get("sub_title") or look.get("season") or look.get("episode")
                                                or look.get("original_air_date")) \
                            and (split := matching.split_episode(look.get("title"), None)):
                        look = {**look, "sub_title": split[1]}
                    ep = self.episode(t.match, look) if t.media == "tv" else None
                    res.append((w, ep))
                return res
            except TmdbKeyError as exc:
                self.error = str(exc)
            except TmdbError as exc:
                self.error = self.error or str(exc)
            except Exception:  # noqa: BLE001 - one odd title mustn't stop the rest
                log.exception("TMDB lookup for %r failed", t.name)
            t.status = "error"
            return []

        with ThreadPoolExecutor(WORKERS) as pool:
            for t, results in zip(titles, pool.map(work, titles)):
                done += 1
                if progress and done % 10 == 0:
                    progress(done, len(titles))
                for w, ep in results:
                    # Kept even when nothing was empty: {poster} and the rest are there for templates.
                    data, filled = fill(w.data, t.match, ep, t.media, self.opts, w.is_other, w.is_sports)
                    if "categories" in filled and not w.is_other and classify(w.index, data) != w.type_id:
                        # Genres for an empty listing mustn't change its type ("NBC News Daily" stays News).
                        if w.data.get("categories"):
                            data["categories"] = w.data["categories"]
                        else:
                            data.pop("categories", None)
                        del filled["categories"]
                    out[w.index] = (data, filled)
                    if shown(w.index):
                        self.filled += bool(filled)
                        self.episodes += bool(ep)
        return out


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and len(date) >= 4 and date[:4].isdigit() else None


def genres(match: dict, media: str) -> list[str]:
    table = TV_GENRES if media == "tv" else MOVIE_GENRES
    out = []
    for g in match.get("genres") or []:
        c = table.get(g, g if media == "movie" else None)
        if c and c not in out:
            out.append(c)
    return out + (["Series"] if media == "tv" else ["Movie"])


def fill(d: dict, match: dict, ep: dict | None, media: str, opts: Options, is_other: bool = False,
         is_sports: bool = False) -> tuple[dict, dict]:
    """The listing with TMDB's details put in, and the fields that changed."""
    new = dict(d)
    filled: dict[str, str] = {}

    def put(field_name, value, replace=False):
        if value in (None, "", [], {}):
            return
        if new.get(field_name) in (None, "", [], {}) or (replace and new.get(field_name) != value):
            new[field_name] = value
            filled[field_name] = "tmdb"

    if media == "tv" and not is_sports and (split := matching.split_episode(d.get("title"), d.get("sub_title"))):
        new["title"] = split[0]
        filled["title"] = "tmdb"
        if not new.get("sub_title"):
            new["sub_title"] = split[1]  # the source's own episode name

    prefer = opts.prefer
    if ep:
        if not matching.generic_episode_name(ep.get("name")):
            put("sub_title", ep["name"], prefer)
        put("desc", ep.get("overview"), prefer)
        if ep.get("season") and ep.get("episode") and (prefer or not (d.get("season") or d.get("episode"))):
            put("season", ep["season"], True)
            put("episode", ep["episode"], True)
        put("original_air_date", ep.get("air_date"), prefer)
    if media == "movie":
        put("desc", match.get("overview"), prefer)
        put("year", match.get("year"), prefer)
    else:
        put("desc", match.get("overview"))  # the show's plot only where there's nothing at all

    if not is_sports:
        cats = genres(match, media)
        if not d.get("categories"):
            put("categories", cats)
        elif is_other:
            have = {c.lower() for c in d["categories"]}
            extra = [c for c in cats if c.lower() not in have]
            if extra:
                new["categories"] = list(d["categories"]) + extra
                filled["categories"] = "tmdb"

    credits = {}
    if match.get("directors"):
        credits["director"] = match["directors"]
    if match.get("cast"):
        credits["actor"] = match["cast"]
    put("credits", credits)
    if match.get("rating"):
        if not d.get("rating"):
            new["rating_system"] = "MPAA" if media == "movie" else "VCHIP"
        put("rating", match["rating"])
    score = f"{match['vote']:.1f}/10" if match.get("vote") and match.get("votes", 0) >= 20 else None
    put("star_rating", score)

    poster = poster_url(match.get("poster"))
    backdrop = backdrop_url(match.get("backdrop"))
    still = still_url(ep.get("still")) if ep else None
    art = {"poster": poster, "landscape": still or backdrop, "none": None}[opts.artwork]
    put("icon", art, opts.always_art)

    new["_tmdb"] = {
        "id": match.get("id"), "media": media, "name": match.get("name"), "url": page_url(media, match.get("id")),
        "poster": poster, "backdrop": backdrop, "still": still,
        "rating": f"{match['vote']:.1f}" if match.get("vote") and match.get("votes", 0) >= 20 else None,
    }
    return new, filled
