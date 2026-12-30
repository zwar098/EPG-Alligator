"""Which leagues a team name belongs to, from ESPN's team lists.

Some listings name the teams but not the league: "Boston Bruins vs. Florida Panthers", "All-Time
Games | 1998: Minnesota Twins at New York Yankees", "Sydney FC v Melbourne Victory". The sports
parser asks this index for the leagues each team plays in, and takes the league only when both
teams are in it and in no other (see formatting/sports.py for the rest of the safeguards).

The index is built from ESPN's team lists for the leagues below and kept in DATA_DIR, so it
survives restarts and works when ESPN doesn't. A build refreshes it once a week. Names are kept
as full names ("Boston Bruins"), nicknames ("Bruins"), and for soccer the short name ("Man
United") and the name without "FC" ("Atlanta United"). Not the city alone: "Washington at
Indiana" is just as likely a college game.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from rapidfuzz import fuzz

from .. import config
from . import espn

log = logging.getLogger(__name__)

REFRESH_SECONDS = 7 * 86400
FORMAT = 3  # each team's names, its full name first; an older file is rebuilt at the next build
            # 3: Australian and Indian leagues
# League code (as the sports parser names leagues) -> ESPN path. Domestic leagues only: cups and
# European competitions share their teams with the leagues, so they can't be told from the teams.
LEAGUES: dict[str, str] = {
    "nfl": "football/nfl", "cfl": "football/cfl", "ufl": "football/ufl",
    "nba": "basketball/nba", "wnba": "basketball/wnba", "nhl": "hockey/nhl", "mlb": "baseball/mlb",
    "mls": "soccer/usa.1", "usa.nwsl": "soccer/usa.nwsl", "aus.1": "soccer/aus.1",
    "epl": "soccer/eng.1", "championship": "soccer/eng.2", "league-one": "soccer/eng.3", "league-two": "soccer/eng.4",
    "spfl": "soccer/sco.1", "laliga": "soccer/esp.1", "bundesliga": "soccer/ger.1", "seriea": "soccer/ita.1",
    "ligue1": "soccer/fra.1", "ned.1": "soccer/ned.1",
    "ind.1": "soccer/ind.1", "afl": "australian-football/afl", "nbl": "basketball/nbl",
}
# Leagues whose nicknames are a bigger one's: "Kings vs. Hawks" is the NBA's unless the listing says
# NBL, though "Sydney Kings" is Australia's. (The NRL isn't here at all: ESPN has only nicknames,
# most of them the NFL's.)
FULL_NAMES_ONLY = {"nbl"}

_lock = threading.Lock()
_index: dict[str, frozenset[str]] | None = None  # normalized name -> league codes
_full: frozenset[str] = frozenset()  # normalized full names ("boston bruins", not "bruins")
_display: dict[str, frozenset[str]] = {}  # normalized name -> the full names of teams called that
_in_league: dict[str, dict[str, frozenset[str]]] = {}  # league code -> normalized name -> full names
_teams: dict[str, list[str]] = {}  # league code -> its teams' full names
# The sport a league plays, as the sports parser names sports ("Soccer", "Football", ...).
SPORT_OF_PATH = {"soccer": "Soccer", "football": "Football", "basketball": "Basketball", "hockey": "Hockey",
                 "baseball": "Baseball", "australian-football": "Australian Rules Football"}
_updated = 0
_given: dict[str, list[list[str]]] = {}  # what set_index was last given
_version = 0  # counts changes of the index, so results worked out from it can be thrown away


def _path():
    return config.DATA_DIR / "team_index.json"


def team_names(team: espn.Team, soccer: bool) -> list[str]:
    """The names a listing may use for the team, its full name first."""
    names = {team.display, team.nickname} | ({team.short} if soccer or team.short == team.nickname else set())
    if soccer:
        for n in list(names):
            for cut in (" FC", " SC", " CF", " AFC"):
                if n.endswith(cut):
                    names.add(n[: -len(cut)])
            for cut in ("FC ", "AFC ", "CF "):
                if n.startswith(cut):
                    names.add(n[len(cut):])
    return [team.display] + sorted(n for n in names - {team.display} if n and len(espn.norm_name(n)) >= 3)


def version() -> int:
    """Changes whenever the index does."""
    return _version


def set_index(leagues: dict[str, list[list[str]]], updated: float | None = None) -> None:
    """Use these teams (league code -> each team's names, its full name first)."""
    global _index, _full, _display, _in_league, _teams, _updated, _version, _given
    found: dict[str, set[str]] = {}
    display: dict[str, set[str]] = {}
    in_league: dict[str, dict[str, set[str]]] = {}
    teams_of: dict[str, list[str]] = {}
    full = set()
    for code, teams in leagues.items():
        for names in teams:
            for n in names:
                if code not in FULL_NAMES_ONLY or n == names[0]:
                    found.setdefault(espn.norm_name(n), set()).add(code)
                    if names[0]:
                        display.setdefault(espn.norm_name(n), set()).add(names[0])
                if names[0]:
                    in_league.setdefault(code, {}).setdefault(espn.norm_name(n), set()).add(names[0])
            if names:
                full.add(espn.norm_name(names[0]))
                if names[0]:
                    teams_of.setdefault(code, []).append(names[0])
    with _lock:
        _index = {k: frozenset(v) for k, v in found.items() if k}
        _display = {k: frozenset(v) for k, v in display.items() if k}
        _in_league = {c: {k: frozenset(v) for k, v in m.items() if k} for c, m in in_league.items()}
        _teams = teams_of
        _given = leagues
        _full = frozenset(full - {""})
        _updated = updated if updated is not None else time.time()
        _version += 1


def rebuild() -> None:
    """Work the index out again: the names teams are compared by changed (espn.set_own_names)."""
    if _index is not None:
        set_index(_given, _updated)


def _load() -> None:
    global _index, _version
    try:
        saved = json.loads(_path().read_text(encoding="utf-8"))
        set_index(saved["leagues"], saved.get("updated", 0) if saved.get("format") == FORMAT else 0)
    except FileNotFoundError:
        with _lock:
            _index = {}
            _version += 1
    except Exception:  # noqa: BLE001 - a damaged file just means no index until the next refresh
        log.warning("Couldn't read %s; leagues won't be told from team names until it is rebuilt", _path())
        with _lock:
            _index = {}
            _version += 1


def leagues_for(name: str) -> frozenset[str]:
    """The leagues a team of this name plays in (empty if unknown)."""
    if _index is None:
        _load()
    return (_index or {}).get(espn.norm_name(name), frozenset())


def full_name(name: str) -> str | None:
    """The full name of the one team called this ("Man United" -> "Manchester United"), or None."""
    if _index is None:
        _load()
    names = _display.get(espn.norm_name(name), frozenset())
    return next(iter(names)) if len(names) == 1 else None


def full_names_in(name: str, league: str | None, sport: str | None) -> set[str]:
    """The full name of every team called this in the league, or in its sport's leagues for a cup or
    a league not indexed. Empty when unknown, or when neither is."""
    if _index is None:
        _load()
    return _match(name, _codes(league, sport) or [])


def _codes(league: str | None, sport: str | None) -> list[str] | None:
    """The leagues to look in: the listing's own, else every league of its sport; None for all."""
    if league in LEAGUES:
        return [league]
    if sport:
        return [c for c, path in LEAGUES.items()
                if SPORT_OF_PATH.get(path.split("/")[0]) == sport and c not in FULL_NAMES_ONLY]
    return None


def _initials_match(name: str, full: str) -> bool:
    """ "W. Bremen" and "Werder Bremen": each word the same, or a lone letter for the word's first."""
    short, long = name.replace(".", ". ").split(), full.split()
    if len(short) != len(long) or not any(w.rstrip(".") and len(w.rstrip(".")) == 1 for w in short):
        return False
    for s, w in zip(short, long):
        s = s.rstrip(".")
        if len(s) == 1:
            if not w.lower().startswith(s.lower()):
                return False
        elif espn.norm_name(s) != espn.norm_name(w):
            return False
    return True


def full_name_in(name: str, league: str | None = None, sport: str | None = None) -> str | None:
    """The full name of the one team called this in the listing's league (or, for a cup or a
    league not indexed, any league of its sport; and those too when its own league has no such
    team, for a relegated club in a retro game): "Spurs" in the Premier League is Tottenham
    Hotspur, not the San Antonio Spurs. A name with initials ("W. Bremen") matches the one team
    in those leagues whose words it abbreviates. None when unknown or still ambiguous, and for college
    games: "Liberty" there isn't the New York Liberty."""
    if (league or "").startswith("ncaa"):
        return None  # no college leagues are indexed, only professional ones of the same sport
    if _index is None:
        _load()
    codes = _codes(league, sport)
    if codes is None:
        return full_name(name)
    found = _match(name, codes)
    if not found and league in LEAGUES and sport:
        # Not in its league now: a retro game ("PL Greatest: Bolton v M'boro 2003") or a cup tie.
        found = _match(name, _codes(None, sport))
    return next(iter(found)) if len(found) == 1 else None


def _match(name: str, codes: list[str]) -> set[str]:
    """Full names in those leagues for the name, or else for its initials."""
    key = espn.norm_name(name)
    found = {f for c in codes for f in _in_league.get(c, {}).get(key, ())}
    return found or {f for c in codes for f in _teams.get(c, ()) if _initials_match(name, f)}


def leagues_of(full: str) -> list[str]:
    """The league codes a team (by its full name) plays in."""
    return [c for c, teams in _teams.items() if full in teams]


def is_misspelled(name: str, league: str) -> bool:
    """Whether the name is one of the league's teams with a slip in it ("Philadephia Phillies")."""
    if _index is None:
        _load()
    key = espn.norm_name(name)
    return len(key) >= 8 and any(fuzz.ratio(key, espn.norm_name(t)) >= 94 for t in _teams.get(league, ()))


def is_full_name(name: str) -> bool:
    """Whether the name is a team's full name as ESPN gives it ("Boston Bruins", "Sydney FC")."""
    if _index is None:
        _load()
    return espn.norm_name(name) in _full


def refresh(force: bool = False) -> bool:
    """Rebuild the index from ESPN if it's a week old (or `force`). A league ESPN doesn't answer
    for keeps its saved teams. Returns whether anything was fetched."""
    if _index is None:
        _load()
    if not force and time.time() - _updated < REFRESH_SECONDS:
        return False
    try:
        file = json.loads(_path().read_text(encoding="utf-8"))
        saved = file.get("leagues", {}) if file.get("format") == FORMAT else {}
    except Exception:  # noqa: BLE001
        saved = {}
    with ThreadPoolExecutor(espn.PARALLEL_REQUESTS, thread_name_prefix="espn") as pool:
        lists = dict(zip(LEAGUES, pool.map(espn.teams, LEAGUES.values())))
    leagues = dict(saved)
    for code, teams in lists.items():
        if teams:
            soccer = LEAGUES[code].startswith("soccer/")
            leagues[code] = sorted(team_names(t, soccer) for t in teams if not t.tbd)
    if not any(lists.values()):
        log.info("ESPN team lists unavailable; keeping the saved team index")
        return False
    now = time.time()
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps({"format": FORMAT, "updated": now, "leagues": leagues}), encoding="utf-8")
    tmp.replace(_path())
    set_index(leagues, now)
    log.info("Team index: %d teams in %d leagues", sum(len(v) for v in leagues.values()), len(leagues))
    return True
