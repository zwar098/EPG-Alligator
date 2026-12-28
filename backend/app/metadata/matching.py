"""Deciding which TMDB show, movie or episode a listing is. No network here.

A wrong match is worse than none: it puts another show's plot and poster in the guide. So a show
or movie is matched only when TMDB's name is the listing's title once case, accents and
punctuation are set aside ("Grey's Anatomy" = "Greys Anatomy", "Law & Order" = "Law and Order",
"Karamo" = "Karamo Show"), it was made in the guide's language (an Iranian "Die Hard" series
isn't ABC's film), and a year the listing gives ("Shameless (2011)", a movie's year) agrees.
Candidates are ranked: one from the listing's country ("The Office (US)") or the guide's region
first, then the most popular; the first that was on the air when the listing's episode first
aired (or, for a new episode, that's still running) wins (`airs_then`): CBS's "The Equalizer"
now is the 2021 series, not the 1985 one. When none fits, the first does: the dates only choose
between shows of the same name.

An episode is found by its numbers when the listing has them (and the episode's name doesn't
contradict the listing's episode title), else by its title, else by the day it first aired.
"""

from __future__ import annotations

import functools
import re
import unicodedata

_TAG = re.compile(r"\s*\((\d{4}|[A-Za-z]{2})\)\s*$")
_COUNTRY = {"US": "US", "USA": "US", "UK": "GB", "GB": "GB", "CA": "CA", "AU": "AU", "NZ": "NZ", "IE": "IE"}
_GENERIC_EPISODE = re.compile(r"^(episode|ep|part|chapter|show|program+e?)\s*#?\d+$|^\d+$|^episode \d+ ?: ?$", re.I)
# Only a date: TMDB names daily soaps' episodes by the day they air ("Monday, December 21, 2026").
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE_EPISODE = re.compile(
    r"^(?:(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+)?"
    r"(?:" + _MONTH + r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"  # December 21, 2026
    r"|\d{1,2}\s+" + _MONTH + r",?\s+\d{4}"  # 21 December 2026
    r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"  # 12/21/2026
    r"|\d{4}-\d{2}-\d{2})$", re.I)  # 2026-12-21


@functools.lru_cache(maxsize=1 << 16)  # the same titles come up again and again in a build
def norm(text: str | None) -> str:
    """'Grey’s Anatomy!' -> 'greys anatomy'; 'The Office' -> 'office'; '&' -> 'and'."""
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("&", " and ").replace("+", " plus ").replace("’", "").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return re.sub(r"^the ", "", s)


def split_title(title: str | None) -> tuple[str, int | None, str | None]:
    """'Shameless (2011)' -> ('Shameless', 2011, None); 'The Office (US)' -> ('The Office', None, 'US')."""
    name, year, country = (title or "").strip(), None, None
    while m := _TAG.search(name):
        tag = m.group(1)
        if tag.isdigit() and 1900 <= int(tag) <= 2100:
            year = year or int(tag)
        elif tag.upper() in _COUNTRY:
            country = country or _COUNTRY[tag.upper()]
        else:
            break
        name = name[: m.start()].rstrip()
    return name, year, country


_HOST = re.compile(r"\s+with\s+\S.*$", re.I)


def shorter_names(name: str) -> list[str]:
    """Names to try when TMDB has nothing by the full one: without a subtitle after a colon ("Foul
    Play With Anthony Davis: Shorts"), then without the host ("Comics Unleashed With Byron
    Allen"). A match by a shorter name has to be the only show called that, and the name has to
    keep two words: "Live With Passion!" isn't "Live"."""
    out: list[str] = []
    for n in (name.split(":", 1)[0].strip() if ":" in name else "", name):
        for cand in (n, _HOST.sub("", n).strip() if n else ""):
            if cand and cand != name and len(norm(cand).split()) >= 2 and cand not in out:
                out.append(cand)
    return out


_ANNUAL = re.compile(r"^(?:the\s+)?\d+(?:st|nd|rd|th)\s+annual\s+", re.I)
_EDITION = re.compile(r"\s+(?:19|20)\d\d$")


def without_edition(name: str) -> str | None:
    """A yearly special's name without its year or number: "New Year's Rockin' Eve 2027", "32nd
    Annual Critics Choice Awards". None when it has neither, or one word would be left."""
    short = _EDITION.sub("", _ANNUAL.sub("", name.strip())).strip()
    return short if short != name.strip() and len(norm(short).split()) >= 2 else None


def without_accents(name: str) -> str:
    """'Cristina Pérez' -> 'Cristina Perez': TMDB's search can miss a name over its accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))


def host(name: str) -> str:
    """The host a title names: 'Comics Unleashed With Byron Allen' -> 'Byron Allen'."""
    m = _HOST.search(name.split(":", 1)[0])
    return m.group(0).strip()[4:].strip() if m else ""


def names_host(show: dict, who: str) -> bool:
    """Whether TMDB's show is the host's: their name is in its description or cast. "In Depth With
    Graham Bensinger" isn't C-SPAN's "In Depth"; "Comics Unleashed" is "hosted by Byron Allen"."""
    want = norm(who)
    if not want:
        return True
    texts = [show.get("overview"), show.get("name"), *(show.get("cast") or [])]
    return any(f" {want} " in f" {norm(t)} " for t in texts)


def film_fits(runtime: int | None, slot_minutes: int) -> bool:
    """Whether a film of this length fills this slot: with ads, 60% to all of it (a few minutes
    over allowed for a slot cut short). An hour-long "Rudolph" special (47 minutes) fits."""
    return bool(runtime and slot_minutes and 0.6 * slot_minutes <= runtime <= slot_minutes + 5)


def show_name(title: str | None) -> str:
    """The show in 'Show - Episode' titles (some sources put the episode there)."""
    t = (title or "").strip()
    return t.split(" - ", 1)[0].strip() if " - " in t else t


def split_episode(title: str | None, sub_title: str | None) -> tuple[str, str] | None:
    """'9-1-1 - Holy Mother of God' -> ('9-1-1', 'Holy Mother of God'): the show and the episode a
    title holds, when the subtitle is empty or names the same episode. None otherwise ("Show - A"
    with a subtitle "B" keeps both)."""
    t = (title or "").strip()
    if " - " not in t:
        return None
    show, rest = (x.strip() for x in t.split(" - ", 1))
    if not norm(show) or not norm(rest):
        return None
    a, b = norm(rest), norm(sub_title)
    if b and not (a.startswith(b) or b.startswith(a)):
        return None
    return show, rest


def forms(text: str | None) -> set[str]:
    """The ways a title may be written: 'Karamo Show' is also 'Karamo'."""
    n = norm(text)
    out = {n} if n else set()
    if n.endswith(" show") and len(n) > 5:
        out.add(n[:-5].strip())
    return out


def ranked(candidates: list[dict], name: str, media: str, year: int | None = None, country: str | None = None,
           region: str = "US", language: str = "en") -> list[dict]:
    """The candidates that are this title, most likely first (empty when none surely is).

    Only TMDB's English name counts, not the original one: "Lost In" is no Thai "Lost in Kiriwong".
    """
    want = forms(name)
    if not want:
        return []
    same = [c for c in candidates if forms(c.get("name")) & want]
    if language:
        same = [c for c in same if not c.get("language") or c["language"] == language]
    if year:
        slack = 1 if media == "movie" else 0  # a film's release year varies by country
        same = [c for c in same if c.get("year") and abs(c["year"] - year) <= slack]
    here = country or region
    return sorted(same, key=lambda c: (here not in (c.get("countries") or []), -(c.get("popularity") or 0)))


def pick(candidates: list[dict], name: str, media: str, year: int | None = None, country: str | None = None,
         region: str = "US", language: str = "en") -> dict | None:
    found = ranked(candidates, name, media, year, country, region, language)
    return found[0] if found else None


def days_before(date: str, days: int) -> str:
    from datetime import date as _date, timedelta

    try:
        return (_date.fromisoformat(date[:10]) - timedelta(days=days)).isoformat()
    except ValueError:
        return ""


def airs_then(show: dict, latest: str | None, new: bool, today: str) -> bool:
    """Whether a TV show fits the listings: on the air when their episode first aired (`latest`,
    the newest such day), or still running for a new episode. With neither known, any show fits."""
    first, last, running = show.get("first_air_date"), show.get("last_air_date"), show.get("in_production")
    if latest:
        if first and first > latest[:10]:
            return False
        return bool(running or not last or last >= days_before(latest, 400))
    if new:
        return bool(running or (last and last >= days_before(today, 400)))
    return True


def generic_episode_name(name: str | None) -> bool:
    """'Episode 12', or only a date ("Monday, December 21, 2026"), tells nothing; don't use it as
    an episode title."""
    return not name or bool(_GENERIC_EPISODE.match(name.strip()) or _DATE_EPISODE.match(name.strip()))


def episode_by_number(episodes: list[dict], season: int, episode: int) -> dict | None:
    return next((e for e in episodes if e.get("season") == season and e.get("episode") == episode), None)


def episode_by_name(episodes: list[dict], sub_title: str | None) -> dict | None:
    want = norm(sub_title)
    if not want or generic_episode_name(sub_title):
        return None
    found = [e for e in episodes if norm(e.get("name")) == want]
    return found[0] if len(found) == 1 else None


def episode_by_date(episodes: list[dict], date: str | None) -> dict | None:
    """The one episode first shown that day (a show with two that day can't tell them apart)."""
    if not date:
        return None
    found = [e for e in episodes if e.get("air_date") == date[:10]]
    return found[0] if len(found) == 1 else None


def seasons_for_date(seasons: list[dict], date: str) -> list[int]:
    """The season running on that day, then the one before (premieres and finales straddle)."""
    dated = sorted((s for s in seasons if s.get("air_date") and s.get("number")), key=lambda s: s["air_date"])
    started = [s["number"] for s in dated if s["air_date"] <= date[:10]]
    return list(reversed(started[-2:]))


def seasons_newest_first(seasons: list[dict], limit: int = 40) -> list[int]:
    """Seasons to search for an episode title: newest first, specials last."""
    nums = sorted((s["number"] for s in seasons if s.get("number")), reverse=True)[:limit]
    return nums + ([0] if any(s.get("number") == 0 for s in seasons) else [])


def latest_season(seasons: list[dict]) -> int | None:
    nums = [s["number"] for s in seasons if s.get("number")]
    return max(nums) if nums else None
