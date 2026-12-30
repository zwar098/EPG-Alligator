"""Checking matchup art with game-thumbs before it goes into the guide.

game-thumbs looks a team up only in the league the URL names (and that league's feeders), and
matches names loosely. So a URL can show a grey placeholder for a team it can't find, or the
wrong team altogether:

- Its FA Cup team list holds this season's entrants so far: in December, before the Premier
  League clubs join, "FA Cup Classics - 2008: Man United vs. Arsenal" can't find Arsenal.
- "Man United" comes out as Carlisle United, even in the Premier League; "Manchester United"
  doesn't.

Each build asks game-thumbs who every team resolves to (`/{league}/{team}/raw`) and whether each
league has a picture of its own (`/{league}/thumb.png`), and keeps the answers in DATA_DIR
(right ones for a week, wrong or missing ones for a day: cups gain teams as they go on). The
formatter then reads only these answers (`art_path`): no network while formatting.

For a matchup it tries, in order, until both teams resolve to themselves: the listing's names
in its league, the teams' full names from the team index, then the teams' own league (one both
play in now; for an English cup, the Premier League, which also searches the divisions below).
A team game-thumbs knows but has no logo for counts
as missing: the A-League Women's Central Coast Mariners get their badge from the men's league.
If game-thumbs would still show a wrong team, the league's own picture is used instead; if a
team is only missing, the matchup stays (a grey placeholder on that side). Without answers
(no address set, game-thumbs down, the Formats preview before a build) the listing's names are
used as before.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import httpx
from rapidfuzz import fuzz

from .. import config
from ..formatting import countries
from . import espn, teamindex

log = logging.getLogger(__name__)

# 2-3: answers from game-thumbs' NCAA.com list are judged by the school it matched (`same_team`), so
# older answers are asked again.
# 4: "College of Charleston" is Charleston; right answers from 3 still hold.
CACHE_VERSION = 4
OK_SECONDS = 7 * 86400
NOT_OK_SECONDS = 86400
WORKERS = 6
TIMEOUT = 20

# Cups and the league whose teams (and feeders) cover theirs.
CUPS = {"engfa": "epl", "engleaguecup": "epl", "engcommunityshield": "epl", "scup": "spfl", "slcup": "spfl",
        "copadelrey": "laliga", "esp.super_cup": "laliga", "ita.super_cup": "seriea", "ksa.super_cup": "ksa.1"}
EFL = {"championship", "league-one", "league-two"}
# Words that don't tell teams apart: "Man United" is no "Carlisle United".
_GENERIC = {"united", "city", "town", "county", "rovers", "athletic", "wanderers", "albion", "fc", "afc", "sc", "cf",
            "the", "of", "state", "university", "college", "club", "st", "saint", "real", "sporting", "football",
            "rugby", "rfc"}
# Leagues whose listings put a sponsor in a team's name ("DHL Stormers", "Hollywoodbets Sharks",
# "Zebre Parma"): game-thumbs knows the team by its plain name and takes the rest for another team
# (Benetton). Each distinctive word of the name is tried on its own too.
SPONSORED_NAMES = {"urc"}

# Clubs it doesn't always find by their present name, taking them for Bath, the first on its list:
# their other names, tried next.
THEIR_NAMES = {"prem": {"bristol bears": "Bristol Rugby", "bristol": "Bristol Rugby", "gloucester": "Gloucester Rugby",
                        "newcastle red bulls": "Newcastle Falcons", "newcastle": "Newcastle Falcons"}}

_lock = threading.Lock()
_answers: dict[str, list] | None = None  # "league|name" (or "league|" for its picture) -> [answer, checked at]
_base = ""


def _path():
    return config.DATA_DIR / "gamethumbs_check.json"


def _load() -> None:
    global _answers, _base
    try:
        saved = json.loads(_path().read_text(encoding="utf-8"))
        if saved.get("version") not in (3, CACHE_VERSION):
            raise ValueError("an older kind of answers")
        _answers, _base = saved.get("answers") or {}, saved.get("base") or ""
        if saved["version"] == 3:
            _answers = {k: v for k, v in _answers.items() if v[0] == "ok"}
    except FileNotFoundError:
        _answers = {}
    except Exception:  # noqa: BLE001 - a damaged file just means asking again
        log.warning("Couldn't read %s; game-thumbs answers will be fetched again", _path())
        _answers = {}


def _save() -> None:
    try:
        _path().write_text(json.dumps({"version": CACHE_VERSION, "base": _base, "answers": _answers}), encoding="utf-8")
    except OSError as exc:
        log.warning("Couldn't save game-thumbs answers: %s", exc)


def set_answers(answers: dict[str, list], base: str = "test") -> None:
    """Use these answers (tests)."""
    global _answers, _base
    with _lock:
        _answers, _base = dict(answers), base


def _answer(key: str) -> str | None:
    if _answers is None:
        _load()
    found = (_answers or {}).get(key)
    if not found:
        return None
    answer, at = found
    if time.time() - at > (OK_SECONDS if answer == "ok" else NOT_OK_SECONDS):
        return None
    return answer


def team_answer(league: str, name: str) -> str | None:
    """"ok", "missing", "wrong" (another team), or None (not asked)."""
    return _answer(f"{league}|{name}")


def league_answer(league: str) -> str | None:
    """"ok" when the league has a picture, "missing" when not, None (not asked)."""
    return _answer(f"{league}|")


_COLLEGE_OF = re.compile(r"^(?:the\s+)?(?:college|university)\s+of\s+", re.I)


def same_team(name: str, found: dict) -> bool:
    """Whether game-thumbs' answer is the team the listing means."""
    ours = espn.norm_name(name)
    if not ours:
        return False
    if found.get("providerId") == "ncaa":
        # A name ESPN's list lacks goes to NCAA.com's, which matches loosely and repeats the name
        # asked as its own: "Texas-San Antonio" (or "Texas Pickles") comes back named so, with
        # Texas's logo. Its school is what counts.
        # Every word on each side has its partner, a slug word standing for a longer one:
        # "southern-miss" is Southern Mississippi; "texas" isn't Texas-San Antonio, nor
        # "southern-ill" Southern Illinois-Edwardsville.
        school = espn.norm_name(str((found.get("metadata") or {}).get("schoolSlug") or ""))
        words, slug = ours.split(), school.split()
        same = lambda w, s: w == s or (len(s) >= 3 and w.startswith(s))  # noqa: E731
        return bool(slug) and all(any(same(w, s) for s in slug) for w in words) and             all(any(same(w, s) for w in words) for s in slug) and bool(set(slug) - _GENERIC)
    theirs = [espn.norm_name(found.get(k) or "") for k in ("fullName", "name", "shortDisplayName", "abbreviation")]
    if ours in theirs:
        return True
    # "College of Charleston" is Charleston, by exactly that name: not Charleston Southern.
    if (school := _COLLEGE_OF.sub("", name)) != name and espn.norm_name(school) in \
            {espn.norm_name(found.get(k) or "") for k in ("city", "name", "shortDisplayName")} - {""}:
        return True
    if len(ours) >= 8 and fuzz.ratio(ours, theirs[0]) >= 94:
        return True  # a slip in the listing: "Philadephia Phillies"
    a, b = set(ours.split()), set(theirs[0].split())
    if b and (a <= b or b <= a) and (a & b) - _GENERIC:
        return True
    # "Union SG" is Union St.-Gilloise: the same first word, then initials.
    words, full = ours.split(), theirs[0].split()
    if len(words) == 2 and len(full) > 2 and words[0] == full[0] and words[1] == "".join(w[0] for w in full[1:]):
        return True
    # "C. Palace" is Crystal Palace, "V. Plzen" Viktoria Plzen: word by word, the same or its initial.
    return len(words) == len(full) and any(len(w) == 1 for w in words) and \
        all(w == f or (len(w) == 1 and f.startswith(w)) for w, f in zip(words, full)) and \
        bool({w for w in words if len(w) > 1} - _GENERIC)


# ------------------------------------------------------------------ choosing


_ST = re.compile(r"\bSt\.?$")
# A trailing "State" ESPN's name for the school doesn't have: "Grambling State" is its "Grambling".
_STATE = re.compile(r"\s+St(?:ate|\.)?$", re.I)


# NCAA.com's short forms, which game-thumbs' list of the smaller schools goes by: "Western Ore."
_STATE_SHORT = {
    "Alabama": "Ala.", "Arizona": "Ariz.", "Arkansas": "Ark.", "Colorado": "Colo.", "Connecticut": "Conn.", "Florida": "Fla.",
    "Georgia": "Ga.", "Illinois": "Ill.", "Indiana": "Ind.", "Kentucky": "Ky.", "Louisiana": "La.", "Massachusetts": "Mass.",
    "Michigan": "Mich.", "Minnesota": "Minn.", "Mississippi": "Miss.", "Missouri": "Mo.", "Montana": "Mont.",
    "Nebraska": "Neb.", "Oklahoma": "Okla.", "Oregon": "Ore.", "Pennsylvania": "Pa.", "Tennessee": "Tenn.",
    "Virginia": "Va.", "Washington": "Wash.", "Wisconsin": "Wis.",
}
_DIRECTION_STATE = re.compile(rf"^((?:North|South|East|West|Central)(?:ern)?)\s+({'|'.join(_STATE_SHORT)})$", re.I)
# Whose team list has the schools of a college sport the app has no ESPN list for (men's soccer): the longest.
_ALL_COLLEGES = "basketball/mens-college-basketball"


def ncaa_short_name(team: str) -> str | None:
    """"Western Oregon" -> "Western Ore."; None for any other kind of name."""
    m = _DIRECTION_STATE.match(team.strip())
    return f"{m[1]} {_STATE_SHORT[m[2].title()]}" if m else None


_college: dict[tuple[str, str], str | None] = {}


def college_full_name(team: str, league: str) -> str | None:
    """ESPN's full name for a college team ("Georgia Southern" -> "Georgia Southern Eagles"), when
    exactly one of the league's teams fits. game-thumbs takes a school's short name for another
    school ("Georgia Southern" is its "Southern Jaguars"), but not the full one. The team index
    leaves colleges out (their short names say no league), so this asks ESPN's team list. A
    school listed with a "State" that ESPN leaves out ("Grambling State", "Austin Peay State") is
    looked for without it, but only when no team in ESPN's list fits the name with it: Kansas
    State is in the list, so it's never Kansas."""
    path = (espn.team_list_path(league) or _ALL_COLLEGES) if league.startswith("ncaa") else None
    if not path:
        return None
    key = (path, espn.norm_name(team))
    if key not in _college:
        if espn.teams(path) is None:
            return None  # ESPN unreachable: ask again next time
        found = espn.find_team(path, team)
        short = _STATE.sub("", team)
        if not found and short != team and not any(t.score(team) >= espn.MATCH_SCORE for t in espn.teams(path) or []):
            found = espn.find_team(path, short)
        _college[key] = found.display if found else None
    return _college[key]


def _names(team: str, league: str) -> list[str]:
    """Names to try for a team in a league: the listing's, the team index's full name in a league
    the team plays in or a cup ("Man United" -> "Manchester United"; a college "Miami" isn't
    Inter Miami), "State" in full ("Ohio St" is no "Ohio Bobcats"), a college's full name from
    ESPN ("Georgia Southern Eagles") or, for a school ESPN lacks, NCAA.com's short one, and in a league whose teams carry sponsors, each distinctive
    word of the name ("DHL Stormers" -> "Stormers")."""
    full = teamindex.full_name(team)
    if full and not (league in CUPS or league in CUPS.values() or league in teamindex.leagues_for(team)):
        full = None
    if league in ("country", "iihf"):
        team = countries.senior(team)  # "Canada U20"
    names = [team, THEIR_NAMES.get(league, {}).get(team.lower()), espn.nrl_club(team) if league == "nrl" else None, full, _ST.sub("State", team)]
    if league in SPONSORED_NAMES and len(words := team.split()) > 1:
        names += [w for w in words if len(w) >= 4 and w.isalpha() and w.lower() not in _GENERIC]
    try:
        names.append(college_full_name(team, league) or (ncaa_short_name(team) if league.startswith("ncaa") else None))
    except Exception:  # noqa: BLE001 - a lookup that fails just isn't tried
        log.debug("ESPN college lookup failed for %r", team, exc_info=True)
    return list(dict.fromkeys(n for n in names if n))


def _leagues(league: str, away: str, home: str) -> list[str]:
    out = [league]
    out += sorted(teamindex.leagues_for(away) & teamindex.leagues_for(home))
    if league in CUPS:
        out.append(CUPS[league])
    if league in EFL:  # an old game between teams of other divisions now
        out.append("epl")
    if countries.country(away) and countries.country(home):
        out.append("country")  # national teams a tournament's list lacks: their flags
    return list(dict.fromkeys(out))


def _best(league: str, team: str) -> tuple[str, str | None]:
    """The name to send for the team in this league, and game-thumbs' answer for it."""
    answers = [(n, team_answer(league, n)) for n in _names(team, league)]
    for want in ("ok", None, "missing"):
        for n, a in answers:
            if a == want:
                return n, a
    return team, "wrong"


def pick(league: str, away: str, home: str) -> tuple[str, str, str] | None:
    """(league, away name, home name) for the matchup picture, or None when game-thumbs would
    show a wrong team whatever is tried."""
    first = None
    for lg in _leagues(league, away, home):
        (a, sa), (h, sh) = _best(lg, away), _best(lg, home)
        if sa == "ok" and sh == "ok":
            return lg, a, h
        if first is None:
            first = (lg, a, sa, h, sh)
    lg, a, sa, h, sh = first
    if "wrong" in (sa, sh):
        return None
    return lg, a, h  # missing or not asked: as the listing says


def art_path(league: str | None, away: str | None, home: str | None) -> str | None:
    """The game-thumbs path for a listing: "league/away/home", or "league" for its own picture
    when there's no matchup to show; None when there's nothing to show."""
    if not league:
        return None
    if away and home:
        chosen = pick(league, away, home)
        if chosen:
            lg, a, h = chosen
            return f"{lg}/{quote(a, safe='')}/{quote(h, safe='')}"
    return league if league_answer(league) == "ok" else None


def tried(league: str | None, away: str | None, home: str | None) -> list[list[str | None]]:
    """What `art_path` went by, for the listing's history: [league, team, name asked for, answer]
    for each name tried, up to the league that worked. Empty when the listing's own names worked."""
    if not (league and away and home):
        return []
    out = []
    for lg in _leagues(league, away, home):
        for team in (away, home):
            for name in _names(team, lg):
                answer = team_answer(lg, name)
                out.append([lg, team, name, answer])
                if answer == "ok":
                    break
        if all(any(o[:2] == [lg, team] and o[3] == "ok" for o in out) for team in (away, home)):
            break
    return [] if all(o[0] == league and o[1] == o[2] and o[3] == "ok" for o in out) else out


# ------------------------------------------------------------------ asking


def wanted(league: str | None, away: str | None, home: str | None) -> set[str]:
    """The answers `art_path` may read for this listing."""
    if not league:
        return set()
    keys = {f"{league}|"}
    if away and home:
        for lg in _leagues(league, away, home):
            keys |= {f"{lg}|{n}" for t in (away, home) for n in _names(t, lg)}
    return keys


def unknown(keys: set[str]) -> set[str]:
    """Those game-thumbs hasn't answered (or not lately)."""
    return {k for k in keys if _answer(k) is None}


def _ask(client: httpx.Client, base: str, key: str) -> str | None:
    league, name = key.split("|", 1)
    try:
        if not name:
            r = client.get(f"{base}/{quote(league, safe='.')}/thumb.png")
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                return "ok"
            return "missing" if r.status_code in (400, 404) else None
        r = client.get(f"{base}/{quote(league, safe='.')}/{quote(name, safe='')}/raw")
        if r.status_code == 200:
            found = r.json()
            if not same_team(name, found):
                return "wrong"
            return "ok" if found.get("logo") else "missing"  # known, but drawn as a placeholder
        if r.status_code in (400, 404):
            return "missing"
    except (httpx.HTTPError, ValueError):
        pass
    return None


def prefetch(base: str, keys: set[str]) -> int:
    """Ask game-thumbs whatever isn't known yet. Returns how many answers were fetched."""
    global _base
    base = (base or "").rstrip("/")
    if not base or not keys:
        return 0
    with _lock:
        if _answers is None:
            _load()
        if _base != base:  # another game-thumbs: start over
            _answers.clear()
            _base = base
    todo = sorted(k for k in keys if _answer(k) is None)
    if not todo:
        return 0
    now = time.time()
    with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client, ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda k: (k, _ask(client, base, k)), todo))
    with _lock:
        for k, answer in results:
            if answer is not None:
                _answers[k] = [answer, now]
        _save()
    asked = sum(1 for _, a in results if a is not None)
    if asked < len(todo):
        log.info("game-thumbs didn't answer %d of %d checks", len(todo) - asked, len(todo))
    return asked
