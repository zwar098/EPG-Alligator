"""ESPN's public scoreboard API: which games are on a given day, with teams and networks.

The API is unofficial (no key, no documented guarantees), so everything here fails soft: an
error or an unexpected shape just means no data, and the guide builds without it. Days are
fetched one at a time (date ranges are refused) and cached for a while.
"""

from __future__ import annotations

import dataclasses
import functools
import gzip
import json
import logging
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import httpx
from rapidfuzz import fuzz

from .. import config

log = logging.getLogger(__name__)

BASE = "https://site.api.espn.com/apis/site/v2/sports"
CACHE_SECONDS = 30 * 60  # scoreboards from yesterday to tomorrow: times, teams and results change
LATER_CACHE_SECONDS = 3 * 3600  # scoreboards further ahead
PAST_CACHE_SECONDS = 24 * 3600  # team lists
PAST_DAY_CACHE_SECONDS = 7 * 86400  # scoreboards for days before yesterday: those games are over
SCHEDULE_CACHE_SECONDS = 6 * 3600  # a team's current season
PAST_SEASON_CACHE_SECONDS = 7 * 86400  # finished seasons don't change
FAILURE_CACHE_SECONDS = 5 * 60  # don't hammer ESPN while it is down
# The cache is saved to DATA_DIR after each build, so a restart doesn't start cold. Answers are
# kept there for a month: past the times above they are refetched, but while ESPN can't be
# reached the last answer is used instead of none.
SAVED_FOR_SECONDS = 30 * 86400
CACHE_FILE_FORMAT = 2  # 2: teams carry their rank
POLL_CACHE_SECONDS = 6 * 3600  # college polls come out weekly
POLL_MAX_AGE_DAYS = 45  # an older poll is last season's: no ranks out of season
TIMEOUT = httpx.Timeout(15)
PARALLEL_REQUESTS = 6
DAY_TZ = ZoneInfo("America/New_York")  # ESPN files games under the US Eastern date
# ESPN's firewall refuses any client name containing "aggregator" (the app's old name; and
# browser-style names from datacenter addresses), so the app uses its short name. If that is ever refused too, retry as
# curl, which Teamarr and game-thumbs both use for ESPN.
USER_AGENTS = ("epgagg/" + config.UA_VERSION, "curl/8.7.1")

# Leagues to look up, by listing text first (more specific than the art league), then by the
# league code the sports parser found. A target is (ESPN path, extra query parameters).
Target = tuple[str, tuple[tuple[str, str], ...]]
# Rugby union: ESPN numbers its competitions.
_PREM, _URC, _SIX, _CHAMPIONS, _CHALLENGE, _TOP14, _SUPER = (
    f"rugby/{n}" for n in (267979, 270557, 180659, 271937, 272073, 270559, 242041))
_WBC = "baseball/world-baseball-classic"
_NRL = "rugby-league/3"
RUGBY_NAMES = {_PREM: "Premiership Rugby", _URC: "United Rugby Championship", _SIX: "Six Nations",
               _CHAMPIONS: "European Rugby Champions Cup", _CHALLENGE: "European Rugby Challenge Cup",
               _TOP14: "Top 14", _SUPER: "Super Rugby Pacific"}
_BY_TEXT: list[tuple[re.Pattern, list[Target]]] = [
    (re.compile(r"women'?s\b.*\bU-?17 World Cup|U-?17 Women'?s World Cup", re.I), [("soccer/fifa.wworld.u17", ())]),
    (re.compile(r"U-?17 World Cup", re.I), [("soccer/fifa.world.u17", ())]),
    (re.compile(r"CONCACAF W(?:omen'?s)? Championship", re.I), [("soccer/concacaf.womens.championship", ())]),
    (re.compile(r"Club World Cup", re.I), [("soccer/fifa.cwc", ())]),
    (re.compile(r"Conference League", re.I), [("soccer/uefa.europa.conf", ())]),
    (re.compile(r"Premiership Rugby|\bPREM Rugby\b|Gallagher Prem", re.I), [(_PREM, ())]),
    (re.compile(r"(?:European|Investec|Heineken|EPCR) (?:Rugby )?Champions Cup|\brugby\b.*\bChampions Cup\b|"
                r"\bChampions Cup\b.*\brugby\b", re.I), [(_CHAMPIONS, ())]),
    (re.compile(r"(?:European|EPCR) (?:Rugby )?Challenge Cup|\brugby union\b.*\bChallenge Cup\b|"
                r"\bChallenge Cup\b.*\brugby union\b", re.I), [(_CHALLENGE, ())]),
    (re.compile(r"\bTop 14\b", re.I), [(_TOP14, ())]),
    (re.compile(r"\bSuper Rugby\b(?! (?:Americas|Aupiki|Women|W\b|AU\b|Aotearoa|Trans))", re.I), [(_SUPER, ())]),
]
# These are the men's competitions; women's and youth ones share their names, and rugby league has a
# Challenge Cup of its own.
_OTHER_RUGBY = re.compile(r"\bwomen|\bU-?(?:18|19|20|21)\b|\bunder[- ]?(?:18|19|20|21)|\brugby league\b", re.I)
# College scoreboards only list a featured subset unless asked for a division.
_FBS, _FCS = (("groups", "80"),), (("groups", "81"),)
_D1 = (("groups", "50"),)
_BY_CODE: dict[str, list[Target]] = {
    "nfl": [("football/nfl", ())],
    "ufl": [("football/ufl", ())],
    "ncaaf": [("football/college-football", _FBS), ("football/college-football", _FCS)],
    "nba": [("basketball/nba", ())],
    "wnba": [("basketball/wnba", ())],
    "ncaam": [("basketball/mens-college-basketball", _D1)],
    "ncaaw": [("basketball/womens-college-basketball", _D1)],
    "mlb": [("baseball/mlb", ())],
    "ncaabb": [("baseball/college-baseball", ())],
    "nhl": [("hockey/nhl", ())],
    "ncaah": [("hockey/mens-college-hockey", ())],
    "ncaawvb": [("volleyball/womens-college-volleyball", ())],
    "ncaavb": [("volleyball/mens-college-volleyball", ())],
    "mls": [("soccer/usa.1", ())],
    "usa.nwsl": [("soccer/usa.nwsl", ())],
    "epl": [("soccer/eng.1", ())],
    "championship": [("soccer/eng.2", ())],
    "league-one": [("soccer/eng.3", ())],
    "league-two": [("soccer/eng.4", ())],
    "engfa": [("soccer/eng.fa", ())],
    "engleaguecup": [("soccer/eng.league_cup", ())],
    "uefa": [("soccer/uefa.champions", ())],
    "europa": [("soccer/uefa.europa", ())],
    "laliga": [("soccer/esp.1", ())],
    "copadelrey": [("soccer/esp.copa_del_rey", ())],
    "esp.super_cup": [("soccer/esp.super_cup", ())],
    "ita.super_cup": [("soccer/ita.super_cup", ())],
    "bundesliga": [("soccer/ger.1", ())],
    "seriea": [("soccer/ita.1", ())],
    "ligue1": [("soccer/fra.1", ())],
    "ned.1": [("soccer/ned.1", ())],
    "spfl": [("soccer/sco.1", ())],
    "worldcup": [("soccer/fifa.world", ())],
    "cfl": [("football/cfl", ())],
    "pwhl": [("hockey/pwhl", ())],
    "bbl": [("cricket/8044", ())],
    "wbc": [(_WBC, ())],
    "ksa.1": [("soccer/ksa.1", ())],
    "ncaaws": [("soccer/usa.ncaa.w.1", ())],
    "prem": [(_PREM, ())],
    "urc": [(_URC, ())],
    "6n": [(_SIX, ())],
    "aus.1": [("soccer/aus.1", ())],
    "aus.w.1": [("soccer/aus.w.1", ())],
    "ind.1": [("soccer/ind.1", ())],
    "afl": [("australian-football/afl", ())],
    "nrl": [(_NRL, ())],
    "nbl": [("basketball/nbl", ())],
    "fifa.world.u17": [("soccer/fifa.world.u17", ())],
    "fifa.wworld.u17": [("soccer/fifa.wworld.u17", ())],
    "fifa.world.u20": [("soccer/fifa.world.u20", ())],
    "fifa.cwc": [("soccer/fifa.cwc", ())],
    "fifa.wwc": [("soccer/fifa.wwc", ())],
    # National-team tournaments and their qualifiers (formatting/sports.py's TOURNAMENTS).
    **{code: [(f"soccer/{code}", ())] for code in (
        "uefa.euro", "uefa.euroq", "uefa.weuro", "uefa.nations", "concacaf.gold", "concacaf.w.gold",
        "concacaf.nations.league", "concacaf.nations.league_qual", "concacaf.womens.championship",
        "conmebol.america", "conmebol.america.femenina", "caf.nations", "caf.nations_qual", "afc.asian.cup",
        "afc.cupq", "fifa.olympics", "fifa.w.olympics", "fifa.shebelieves", "fifa.wworldq.uefa",
        *(f"fifa.worldq.{c}" for c in ("uefa", "concacaf", "conmebol", "caf", "afc", "ofc")))},
}


# "EFL 18/19: Leeds Utd v Derby County" doesn't say which division. The sports parser tells it
# from where both teams play now, and otherwise says Premier League (for game-thumbs' art). An
# old game or a since-promoted team is then looked for in every division, Championship first.
_EFL = re.compile(r"\bEFL\b(?!\s*(?:Cup|Trophy))", re.I)
_EFL_TARGETS: list[Target] = [("soccer/eng.2", ()), ("soccer/eng.3", ()), ("soccer/eng.4", ()), ("soccer/eng.1", ())]


def home_first(path: str) -> bool:
    """Whether listings of the sport name the home side first ("Rangers v Celtic" is at Ibrox). Not
    US colleges' ("Virginia vs. North Carolina", at neither's)."""
    return ".ncaa." not in path and path.startswith(
        ("soccer/", "rugby/", "rugby-league/", "cricket/", "australian-football/"))


def by_season(path: str) -> bool:
    """Whether ESPN has no team schedules for the sport, only whole years (`season_games`). The World
    Baseball Classic's schedules lack its semifinals and final."""
    return path.startswith(("rugby/", "cricket/")) or path in _YEARLY


# Of those, the ones whose season is within a calendar year.
_YEARLY = {_WBC, _NRL}


def has_rounds(path: str) -> bool:
    """Whether ESPN numbers the league's rounds as listings do: "AFL - Round 7 BRI v ADE"."""
    return path in (_NRL, "australian-football/afl")


def by_year(path: str) -> bool:
    return path in _YEARLY


# Clubs ESPN and game-thumbs know by nickname alone ("Cowboys"): the places listings put before it.
_NRL_PLACES = {
    "Broncos": ("Brisbane",), "Bulldogs": ("Canterbury", "Canterbury Bankstown", "Canterbury-Bankstown"),
    "Cowboys": ("North Queensland", "NQ"), "Dolphins": ("Redcliffe",),
    "Dragons": ("St George Illawarra", "St. George Illawarra", "St George"), "Eels": ("Parramatta",),
    "Knights": ("Newcastle",), "Panthers": ("Penrith",), "Rabbitohs": ("South Sydney", "Souths"),
    "Raiders": ("Canberra",), "Roosters": ("Sydney", "Eastern Suburbs"),
    "Sea Eagles": ("Manly", "Manly Warringah", "Manly-Warringah"),
    "Sharks": ("Cronulla", "Cronulla Sutherland", "Cronulla-Sutherland"), "Storm": ("Melbourne",),
    "Titans": ("Gold Coast",), "Warriors": ("New Zealand", "NZ"),
}


def targets_for(text: str, league_code: str | None) -> list[Target]:
    targets = _targets_for(text, league_code)
    if targets and targets[0][0].startswith("rugby/") and _OTHER_RUGBY.search(text):
        return []
    return targets


def _targets_for(text: str, league_code: str | None) -> list[Target]:
    for rx, targets in _BY_TEXT:
        if rx.search(text):
            return targets
    if league_code == "epl" and _EFL.search(text):
        return _EFL_TARGETS
    return _BY_CODE.get(league_code or "", [])


# ------------------------------------------------------------------ events


def net_key(name: str) -> str:
    """Comparable network name: "ESPN+" -> "espnplus", "Fox" -> "fox", "USA Net" -> "usanet"."""
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("+", "plus"))


_TBD_NAMES = {"tbd", "tba", "tbc", "to be determined", "to be announced"}
# Names listings use that ESPN doesn't: listing name -> ESPN name (both normalized).
_ALIASES = {
    "man united": "manchester united", "man utd": "manchester united", "man city": "manchester city",
    "inter": "internazionale", "inter milan": "internazionale", "spurs": "tottenham hotspur",
    "wolves": "wolverhampton wanderers", "psg": "paris saint germain", "paris st germain": "paris saint germain",
    "sheff utd": "sheffield united", "sheff wed": "sheffield wednesday", "qpr": "queens park rangers",
    "nottm forest": "nottingham forest", "leipzig": "rb leipzig", "uconn": "connecticut",
    "oakland athletics": "athletics", "oakland as": "athletics",
    # Schools ESPN (and game-thumbs) know by a newer name: "App State Mountaineers".
    "appalachian state": "app state", "appalachian state mountaineers": "app state mountaineers",
    # Sky's short forms in archive listings ("PL Greatest: Newc/Leics '97").
    "man u": "manchester united", "lpool": "liverpool", "whu": "west ham united", "leics": "leicester city",
    "newc": "newcastle united", "bmouth": "afc bournemouth", "mboro": "middlesbrough", "soton": "southampton",
    "pmouth": "portsmouth", "c palace": "crystal palace", "n forest": "nottingham forest",
    "wba": "west bromwich albion", "sheff weds": "sheffield wednesday",
    # Sky's live listings: "Sheff Utd v West Ham Utd", "Burnley v Preston NE", "B'ham".
    "sheff united": "sheffield united", "man united": "manchester united", "preston ne": "preston north end",
    "bham": "birmingham city",
    "jjumpers": "tasmania jackjumpers",  # Australia's NBL
}


# The user's team names (Rules page), like the ones above: "Plymouth P." and "Plymouth Parkway" are
# the same team. A built-in one comes first, so "Spurs = San Antonio Spurs" can't unmatch Tottenham.
_own_names: dict[str, str] = {}


def set_own_names(names: dict[str, str]) -> bool:
    """Use these names (a listing's -> the team's) when comparing teams. Returns whether they
    changed; teamindex.rebuild() must follow then, as its names are kept as compared."""
    global _own_names
    own = {}
    for short, full in names.items():
        a, b = _plain(short), _plain(full)
        b = _ALIASES.get(b, b)
        if a and b and a != b and a not in _ALIASES:
            own[a] = b
    if own == _own_names:
        return False
    _own_names = own
    norm_name.cache_clear()
    _schools.clear()
    return True


# Remembered: a build compares the same few thousand names millions of times.
@functools.lru_cache(maxsize=1 << 16)
def norm_name(name: str) -> str:
    """Comparable team name: lower case, no accents or punctuation ("Bodø/Glimt" -> "bodoglimt"),
    and one name for a team known by several."""
    text = _plain(name)
    return _ALIASES.get(text) or _own_names.get(text, text)


def _plain(name: str) -> str:
    text = unicodedata.normalize("NFKD", (name or "").replace("ø", "o").replace("Ø", "O"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower().replace("&", "")
    text = re.sub(r"[^a-z0-9 ]", "", text.replace("-", " "))
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r" st$", " state", text)  # "Ohio St." is Ohio State ("St. John's" keeps its Saint)
    text = re.sub(r" utd$", " united", text)  # "West Ham Utd", "Peterborough Utd"
    return text


MATCH_SCORE = 90
# "North Melbourne" isn't Melbourne, nor "Port Adelaide" Adelaide: a word before the name that makes
# it another club.
_ELSEWHERE = {"north", "south", "east", "west", "port"}
_NRL_CLUBS = {_plain(f"{place} {club}"): _plain(club) for club, places in _NRL_PLACES.items() for place in places}


def nrl_club(name: str) -> str | None:
    """The nickname of an NRL club named in full ("North Queensland Cowboys" -> "Cowboys") or by its
    place ("Penrith" -> "Panthers"); None for any other name."""
    key = _plain(name)
    return next((club for club, places in _NRL_PLACES.items()
                 for place in places if key in (_plain(place), _plain(f"{place} {club}"))), None)
_CAMPUS = re.compile(r"^([A-Za-z][A-Za-z.' ]*?)\s*-\s*([A-Za-z][A-Za-z.' ]*)$")


def campus_forms(name: str) -> set[str]:
    """How ESPN may name a college's campus that a listing writes "State-Campus": the initials with
    "U" first ("Texas-San Antonio" UTSA, "Alabama-Birmingham" UAB), or for a state of two words
    or more, "U" after its initials ("Southern Illinois-Edwardsville" SIUE, "SIU Edwardsville").
    Normalized; empty for any other name."""
    m = _CAMPUS.match((name or "").strip())
    if not m:
        return set()
    state, campus = m[1].split(), m[2].split()
    a, b = "".join(w[0] for w in state), "".join(w[0] for w in campus)
    forms = {f"u{a}{b}"}
    if len(state) > 1:  # "SIU": not for one word, where "AUB" (Alabama-Birmingham) would be Auburn
        forms |= {f"{a}u{b}", f"{a}u {' '.join(campus)}"}
    return {norm_name(f) for f in forms}
_YOUTH = re.compile(r"\s+U-?(?:17|19|20|21|23)$", re.I)  # "Mali U17": the listing already says U-17


@dataclass
class Team:
    display: str
    location: str = ""
    short: str = ""
    nickname: str = ""
    abbreviation: str = ""
    tbd: bool = False
    id: str = ""
    rank: int | None = None  # in a college poll: at the game (scoreboards) or now (polls)

    def names(self) -> list[str]:
        return [n for n in (self.display, self.location, self.short, self.nickname, self.abbreviation) if n]

    def score(self, name: str) -> int:
        """How surely a listing's team name means this team, 0-100. Stricter than a loose fuzzy
        match: "Texas" must not pass for "Texas A&M", but "Iowa State" is "Iowa State Cyclones"."""
        # Remembered per team (a build matches the same names against the same teams again and
        # again); kept outside the dataclass fields, so it isn't saved with the team.
        if self.__dict__.get("_scored_with") is not _own_names:
            self.__dict__.update(_scored_with=_own_names, _scores={})
        scores = self.__dict__["_scores"]
        if (known := scores.get(name)) is None:
            known = scores[name] = self._score(name)
        return known

    def _score(self, name: str) -> int:
        n = norm_name(name)
        if len(n) < 3 or self.tbd:
            return 0
        names = {norm_name(x) for x in self.names()} - {""}
        if n in names or _NRL_CLUBS.get(n) == norm_name(self.display):
            return 100
        if names & campus_forms(name):
            return 98  # "Texas-San Antonio" is UTSA
        # One word more or less: "Shakhtar" / "Shakhtar Donetsk", "Lens" / "RC Lens". Not two, or
        # "Texas" would be "Texas A&M Aggies".
        full = norm_name(self.display)
        longer, shorter = (full, n) if len(full) > len(n) else (n, full)
        extra = longer.removeprefix(shorter + " ") if longer.startswith(shorter + " ") else \
            longer.removesuffix(" " + shorter) if longer.endswith(" " + shorter) else None
        if extra in _ELSEWHERE and longer.startswith(extra):
            return int(fuzz.ratio(n, full))
        if extra is not None and len(shorter) >= 4 and " " not in extra:
            return 95
        return int(max(fuzz.ratio(n, x) for x in names if len(x) >= 3)) if names else 0

    def is_named(self, name: str) -> bool:
        return self.score(name) >= MATCH_SCORE

    def label(self, path: str) -> str:
        """How a listing would name the team: "Northern Arizona" for colleges, the full name otherwise."""
        name = self.location if "college" in path and self.location else self.display
        return _YOUTH.sub("", name)


@dataclass
class Event:
    id: str
    path: str
    start: int
    home: Team
    away: Team
    networks: set[str] = field(default_factory=set)
    note: str = ""
    venue: str = ""
    time_valid: bool = True  # False while ESPN shows a placeholder time (kickoff not set yet)
    postseason: bool = False
    called_off: bool = False  # postponed or canceled: ESPN keeps the entry beside the rescheduled game
    round: int | None = None  # of a regular-season AFL or NRL game

    @property
    def soccer(self) -> bool:
        return self.path.startswith("soccer/")

    def has(self, a: str, b: str) -> bool:
        """Whether these two teams (either way round) are the ones playing."""
        return (self.home.is_named(a) and self.away.is_named(b)) or (self.home.is_named(b) and self.away.is_named(a))


def game_ranks(game: Event) -> dict:
    """What a listing keeps of ESPN's game for its teams' ranks at the time (`ranks.Ranker`)."""
    return {"home_id": game.home.id, "away_id": game.away.id, "home_rank": game.home.rank, "away_rank": game.away.rank}


def _clean(value) -> str:
    """ESPN's older MLB seasons pad names: "New York             Yankees"."""
    return " ".join(str(value or "").split())


def _rank(value) -> int | None:
    """A poll position; ESPN gives unranked teams 99."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 50 else None


# Rugby clubs ESPN still calls by an old name, or by one listings don't use.
_RUGBY_CLUBS = {"Bristol Rugby": "Bristol Bears", "Newcastle Falcons": "Newcastle Red Bulls", "Cardiff Blues": "Cardiff",
                "Benetton Treviso": "Benetton", "Zebre": "Zebre Parma", "Stade Toulousain": "Toulouse",
                "New South Wales Waratahs": "Waratahs", "Queensland Reds": "Reds"}


def _rugby_team(team: Team) -> Team:
    """A club under its present name; ESPN's still matches too (older listings use it)."""
    now = _RUGBY_CLUBS.get(team.display)
    return dataclasses.replace(team, display=now, short=team.display) if now else team


_SHOUTED = {"GWS GIANTS": "GWS Giants", "Gold Coast SUNS": "Gold Coast Suns", "FC GOA": "FC Goa"}


def _team(competitor: dict) -> Team:
    t = competitor.get("team") or {}
    display = _clean(t.get("displayName") or t.get("name"))
    display = _SHOUTED.get(display, display)
    return Team(
        display=display,
        location=_clean(t.get("location")),
        short=_clean(t.get("shortDisplayName")),
        nickname=_clean(t.get("name")),
        abbreviation=_clean(t.get("abbreviation")),
        tbd=not display or display.lower() in _TBD_NAMES or str(t.get("id", "")).startswith("-"),
        id=str(t.get("id") or ""),
        rank=_rank((competitor.get("curatedRank") or {}).get("current")),
    )


_CALLED_OFF = {"STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_CANCELLED", "STATUS_SUSPENDED"}


def parse_events(payload: dict, path: str) -> list[Event]:
    events = []
    for e in payload.get("events") or []:
        try:
            comp = e["competitions"][0]
            sides = {c.get("homeAway"): _team(c) for c in comp.get("competitors") or []}
            if "home" not in sides or "away" not in sides:
                continue
            if path.startswith("rugby/"):
                sides = {where: _rugby_team(t) for where, t in sides.items()}
            start = int(datetime.fromisoformat(e["date"].replace("Z", "+00:00")).timestamp())
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        networks = {net_key(n) for b in comp.get("broadcasts") or [] for n in b.get("names") or [] if n}
        networks |= {net_key(m) for b in comp.get("geoBroadcasts") or []
                     for m in [((b.get("media") or {}).get("shortName"))] if m}
        note = "; ".join(n.get("headline", "") for n in comp.get("notes") or [] if n.get("headline"))
        venue = ((comp.get("venue") or {}).get("fullName") or "").strip()
        # Schedules give "seasonType", scoreboards "season"; type 3 is the postseason.
        season = e.get("season") or {}
        season_type = (e.get("seasonType") or {}).get("type") or season.get("type")
        # The round of a regular-season game (the NRL's season types are its own: 1, then 2 for finals).
        regular = "-reg-" in str(season.get("slug")) if path == _NRL else str(season_type) == "2"
        number = (e.get("week") or {}).get("number") if has_rounds(path) and regular else None
        events.append(Event(str(e.get("id")), path, start, sides["home"], sides["away"], networks, note, venue,
                            comp.get("timeValid") is not False, str(season_type) == "3",
                            ((comp.get("status") or {}).get("type") or {}).get("name") in _CALLED_OFF, number))
    return events


# ------------------------------------------------------------------ fetching

_cache: dict[tuple, tuple[float, float, object]] = {}  # key -> (fetched at, keep for, value)
_cache_lock = threading.Lock()
_key_locks: dict[tuple, threading.Lock] = {}
_retry_at: dict[tuple, float] = {}  # stale answers in use while ESPN is unreachable: when to try again
_loaded = False  # the saved cache has been read
_changed = False  # something new to save


def _cached(key: tuple, keep: float, load: Callable[[], object]):
    """`load()` once per `keep` seconds; a None (ESPN unreachable) is retried after a few minutes,
    meanwhile using the last answer if there is one. Threads asking for the same thing at once
    wait for one request instead of each making it."""
    global _changed
    _load_saved()
    with _cache_lock:
        key_lock = _key_locks.setdefault(key, threading.Lock())
    with key_lock:
        now = time.time()
        with _cache_lock:
            hit = _cache.get(key)
            if hit and (now - hit[0] < hit[1] or _retry_at.get(key, 0) > now):
                return hit[2]
        value = load()
        with _cache_lock:
            if value is not None:
                _cache[key] = (now, keep, value)
                _retry_at.pop(key, None)
                _changed = True
            elif hit and hit[2] is not None:
                _retry_at[key] = now + FAILURE_CACHE_SECONDS
                log.info("ESPN unreachable for %s; using the answer from %s", key[:2],
                         datetime.fromtimestamp(hit[0]).strftime("%Y-%m-%d %H:%M"))
                return hit[2]
            else:
                _cache[key] = (now, FAILURE_CACHE_SECONDS, None)
        return value


# ------------------------------------------------------------------ the saved cache


def _cache_path():
    return config.DATA_DIR / "espn_cache.json.gz"


def _key_out(key):
    return [_key_out(k) for k in key] if isinstance(key, tuple) else key


def _key_in(key):
    return tuple(_key_in(k) for k in key) if isinstance(key, list) else key


def _value_out(value: list) -> dict:
    if value and isinstance(value[0], Team):
        return {"teams": [dataclasses.asdict(t) for t in value]}
    return {"events": [{**dataclasses.asdict(e), "networks": sorted(e.networks)} for e in value]}


def _value_in(saved: dict) -> list:
    if "teams" in saved:
        return [Team(**t) for t in saved["teams"]]
    return [Event(**{**e, "home": Team(**e["home"]), "away": Team(**e["away"]), "networks": set(e["networks"])})
            for e in saved["events"]]


def _load_saved() -> None:
    """Read the saved cache, once. A missing, old-format or damaged file just means starting cold."""
    global _loaded
    if _loaded:
        return
    with _cache_lock:
        if _loaded:
            return
        _loaded = True
        path = _cache_path()
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                saved = json.load(f)
            if saved.get("format") != CACHE_FILE_FORMAT:
                return
            since = time.time() - SAVED_FOR_SECONDS
            for key, fetched, keep, value in saved["entries"]:
                if fetched >= since:
                    _cache.setdefault(_key_in(key), (fetched, keep, _value_in(value)))
            log.info("ESPN cache: %d saved answers loaded", len(saved["entries"]))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            log.warning("Couldn't read the saved ESPN cache %s; starting without it", path, exc_info=True)


def save_cache() -> None:
    """Save the cache (answers from the last month) if anything new was fetched since the last save."""
    global _changed
    _load_saved()
    since = time.time() - SAVED_FOR_SECONDS
    with _cache_lock:
        if not _changed:
            return
        entries = [[_key_out(k), fetched, keep, _value_out(v)] for k, (fetched, keep, v) in _cache.items()
                   if v is not None and fetched >= since]
        _changed = False
    path = _cache_path()
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump({"format": CACHE_FILE_FORMAT, "entries": entries}, f, separators=(",", ":"))
    tmp.replace(path)
    log.info("ESPN cache: %d answers saved", len(entries))


def espn_day(ts: int) -> str:
    return datetime.fromtimestamp(ts, DAY_TZ).strftime("%Y%m%d")


def espn_days(start: int, end: int) -> list[str]:
    """The ESPN days (YYYYMMDD, US Eastern) from `start` to `end`."""
    first = datetime.fromtimestamp(start, DAY_TZ).date()
    last = datetime.fromtimestamp(max(start, end), DAY_TZ).date()
    return [(first + timedelta(days=i)).strftime("%Y%m%d") for i in range((last - first).days + 1)]


def fetch_day(path: str, params: tuple[tuple[str, str], ...], day: str) -> list[Event] | None:
    """Games for one ESPN scoreboard day (YYYYMMDD, US Eastern). None if ESPN couldn't be read."""
    now = int(time.time())
    if day < espn_day(now - 86400):
        keep = PAST_DAY_CACHE_SECONDS  # results before yesterday won't change
    elif day > espn_day(now + 86400):
        keep = LATER_CACHE_SECONDS
    else:
        keep = CACHE_SECONDS

    def load():
        payload = get_json(f"{BASE}/{path}/scoreboard", {"dates": day, **dict(params)})
        return parse_events(payload, path) if payload is not None else None

    return _cached(("day", path, params, day), keep, load)


def teams(path: str) -> list[Team] | None:
    """Every team in a league, as ESPN lists them."""
    def load():
        payload = get_json(f"{BASE}/{path}/teams", {"limit": 1000})
        if payload is None:
            return None
        return [_team(t) for sp in payload.get("sports") or [] for lg in sp.get("leagues") or []
                for t in lg.get("teams") or []]

    return _cached(("teams", path), PAST_CACHE_SECONDS, load)


def choose_poll(payload: dict, now: float) -> list[Team]:
    """The ranked teams of the one poll a sport's ranks come from, so no two teams share a rank:
    football's Playoff rankings when they're out, else the AP poll; for a sport with neither, its
    only poll (USCHO for hockey, Inside Lacrosse). Never a coaches' poll or tournament seedings,
    and nothing older than POLL_MAX_AGE_DAYS (out of season: no ranks)."""
    def age_days(r: dict) -> float:
        try:
            when = datetime.fromisoformat(str(r.get("date") or r.get("lastUpdated")).replace("Z", "+00:00"))
        except ValueError:
            return float("inf")
        return (now - when.timestamp()) / 86400

    polls = [r for r in payload.get("rankings") or []
             if str(r.get("type") or "").lower() not in ("tournament", "usa")
             and "coach" not in str(r.get("name") or "").lower() and age_days(r) <= POLL_MAX_AGE_DAYS]
    chosen = next((r for kind in ("cfp", "ap") for r in polls if str(r.get("type") or "").lower() == kind), None)
    if chosen is None and len(polls) == 1:
        chosen = polls[0]
    if chosen is None:
        return []
    return [Team(**{**dataclasses.asdict(_team(r)), "rank": _rank(r.get("current"))})
            for r in chosen.get("ranks") or [] if _rank(r.get("current"))]


def poll(path: str) -> list[Team] | None:
    """The ranked teams a college sport's ranks come from now (see `choose_poll`); None if ESPN
    couldn't be read."""
    def load():
        payload = get_json(f"{BASE}/{path}/rankings")
        return choose_poll(payload, time.time()) if payload is not None else None

    return _cached(("poll", path), POLL_CACHE_SECONDS, load)


def team_list_path(league_code: str) -> str | None:
    """The ESPN path whose team list holds a league's teams ("ncaaf" -> "football/college-football")."""
    targets = _BY_CODE.get(league_code)
    return targets[0][0] if targets else None


def find_team(path: str, name: str) -> Team | None:
    """The league's team a listing names, if exactly one fits best."""
    scored = sorted(((t.score(name), t) for t in teams(path) or []), key=lambda x: -x[0])
    if not scored or scored[0][0] < MATCH_SCORE:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None  # two teams fit equally well
    return scored[0][1]


_schools: dict[tuple[str, str], str | None] = {}


def school_name(league: str | None, name: str | None) -> str | None:
    """ESPN's everyday name for a college team a listing names ("Texas-San Antonio" -> "UTSA",
    "Alabama-Birmingham" -> "UAB"), when exactly one team fits and ESPN's name is no longer than
    the listing's ("Pitt" stays Pitt, not "Pittsburgh"). None otherwise, or when ESPN can't be read."""
    path = team_list_path(league) if league and name else None
    if not (path and "college" in path):
        return None
    key = (path, norm_name(name))
    if key not in _schools:
        if teams(path) is None:
            return None  # ESPN unreachable: ask again next time
        found = find_team(path, name)
        school = found.location if found else ""
        _schools[key] = school if school and len(school) <= len(name) and norm_name(school) != key[1] else None
    return _schools[key]


def with_school_names(info):
    """A parsed listing (`formatting.sports.SportsInfo`) with its college teams named as ESPN
    names them (`school_name`); anything else as it was."""
    try:
        away, home = school_name(info.league, info.away_team), school_name(info.league, info.home_team)
    except Exception:  # noqa: BLE001 - a failed lookup keeps the listing's names
        log.debug("ESPN school name lookup failed", exc_info=True)
        return info
    if not (away or home):
        return info
    return dataclasses.replace(info, away_team=away or info.away_team, home_team=home or info.home_team)


# Team lists to look a soccer team up in when the competition's own list doesn't have it: a cup's
# list only holds this season's entrants, but ESPN uses the same team id in every competition.
_SOCCER_TEAM_LISTS = ("eng.1", "eng.2", "eng.3", "eng.4", "sco.1", "sco.2", "esp.1", "ger.1", "ita.1", "fra.1",
                      "ned.1", "por.1", "usa.1", "uefa.champions", "uefa.europa")


def find_team_anywhere(path: str, name: str) -> Team | None:
    """Like find_team, but a soccer team missing from the competition's list is looked for in the
    main leagues' lists (Manchester United for an old FA Cup tie, Livingston after relegation)."""
    team = find_team(path, name)
    if team or not path.startswith("soccer/"):
        return team
    found: dict[str, tuple[int, Team]] = {}
    for league in _SOCCER_TEAM_LISTS:
        other = "soccer/" + league
        if other != path and (t := find_team(other, name)) and t.id:
            found.setdefault(t.id, (t.score(name), t))
    # The best fit wins: "QPR" is Queens Park Rangers exactly, Scotland's Queen's Park only nearly.
    best = max((score for score, _ in found.values()), default=0)
    top = [t for score, t in found.values() if score == best]
    return top[0] if len(top) == 1 else None


def schedule(path: str, team_id: str, season: int | None = None, postseason: bool = False) -> list[Event] | None:
    """A team's games for a season (ESPN's current one when `season` is None): the regular season,
    or with `postseason` the playoffs, which ESPN keeps apart. The regular season is asked for by
    its number: without one ESPN gives the part under way, only the bowls from December on, which
    hid that fall's games. Soccer has no such parts (asking gets nothing), and this is its results;
    for other sports the whole season, played or not."""
    part = {"seasontype": 3} if postseason else {} if path.startswith("soccer/") else {"seasontype": 2}

    def load():
        params = {**({"season": season} if season else {}), **part}
        payload = get_json(f"{BASE}/{path}/teams/{team_id}/schedule", params or None)
        if payload is None:
            return None
        events = parse_events(payload, path)
        for e in events:
            e.postseason = e.postseason or postseason
        return events

    keep = PAST_SEASON_CACHE_SECONDS if season and season < datetime.now().year - 1 else SCHEDULE_CACHE_SECONDS
    return _cached(("schedule", path, team_id, season, part.get("seasontype", False)), keep, load)


def season_games(path: str, season: int) -> list[Event] | None:
    """A rugby or cricket competition's matches from July of `season` to the next June, or the World
    Baseball Classic's or NRL's in that year. ESPN has no
    team schedules for them, but its scoreboard gives a whole calendar year at once."""
    def year(y: int):
        def load():
            payload = get_json(f"{BASE}/{path}/scoreboard", {"dates": str(y), "limit": 500})
            return parse_events(payload, path) if payload is not None else None

        keep = PAST_SEASON_CACHE_SECONDS if y < datetime.now().year else SCHEDULE_CACHE_SECONDS
        return _cached(("year", path, y), keep, load)

    if path in _YEARLY:
        return year(season)
    years = [year(y) for y in (season, season + 1)]
    if all(got is None for got in years):
        return None
    begin, end = (datetime(y, 7, 1, tzinfo=DAY_TZ).timestamp() for y in (season, season + 1))
    return [e for got in years for e in got or [] if begin <= e.start < end]


def fetch_days(jobs: set[tuple[str, tuple[tuple[str, str], ...], str]]) -> None:
    """Load many scoreboard days at once (path, params, day), so later lookups hit the cache."""
    if not jobs:
        return
    with ThreadPoolExecutor(min(PARALLEL_REQUESTS, len(jobs)), thread_name_prefix="espn") as pool:
        list(pool.map(lambda job: fetch_day(*job), sorted(jobs)))


def get_json(url: str, params: dict | None = None) -> dict | None:
    """GET an ESPN JSON document, or None (logged) if it can't be had."""
    for i, agent in enumerate(USER_AGENTS):
        try:
            r = httpx.get(url, params=params, timeout=TIMEOUT, headers={"User-Agent": agent})
            if r.status_code == 403 and i + 1 < len(USER_AGENTS):
                log.info("ESPN refused User-Agent %r; retrying as %r", agent, USER_AGENTS[i + 1])
                continue
            r.raise_for_status()
            data = r.json()
            return data if isinstance(data, dict) else None
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("ESPN %s %s: %s", url.removeprefix(BASE), params or "", exc)
            return None
    return None


def clear_cache() -> None:
    """Forget everything, in memory (the saved file is left alone and not read again)."""
    global _loaded, _changed
    with _cache_lock:
        _cache.clear()
        _key_locks.clear()
        _retry_at.clear()
        _loaded, _changed = True, False
