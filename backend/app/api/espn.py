"""What ESPN did in the last build, for the ESPN page: games it filled in, replays and live games
it marked, college games it recognised, and the games it checked but left alone, with why.

Nothing is fetched here: the build keeps what ESPN decided with each listing (`_espn`,
`_espn_replay`, `_espn_live`, `_espn_league`, `_espn_check`), and this reads the last build's listings.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth
from ..db import get_session
from ..formatting.sports import LEAGUES
from ..models import OutputChannel, OutputProgramme
from ..sportsdata.espn import _BY_CODE, _BY_TEXT, RUGBY_NAMES

router = APIRouter(prefix="/api/espn", dependencies=[Depends(auth.require_user)])

# Why ESPN changed nothing. "tba": a "Teams TBA" game it couldn't fill; "replay": a game it
# checked for being a replay.
REASONS = {
    "tba": {
        "no_game": "ESPN has no game in that league at that time",
        "unsure": "More than one game fits, so ESPN can't tell which",
        "espn_down": "Couldn't reach ESPN",
    },
    "replay": {
        "live": "The live game",
        "time_unset": "ESPN has them playing that day without a set time: probably the live game",
        "in_progress": "The game may still be on",
        "preview": "They play again within a week: probably a preview show",
        "no_meeting": "ESPN has no earlier meeting of these teams",
        "other_ground": "Their recent meetings were at the other team's ground: an older game",
        "source_said": "The source already marks it a repeat",
        "source_dated": "The source already marks it a repeat, with the day it first aired",
        "espn_down": "Couldn't reach ESPN",
    },
}

_GAME_PAGES = {
    **dict.fromkeys(("football", "basketball", "baseball", "hockey", "volleyball", "australian-football"), "{league}/game/_/gameId/{id}"),
    "soccer": "soccer/match/_/gameId/{id}",
    "rugby": "rugby/match/_/gameId/{id}/league/{league}",
    "rugby-league": "nrl/match/_/gameId/{id}/league/{league}",
    "cricket": "cricket/series/{league}/game/{id}",
}
# ESPN has these leagues' scores, but the games' pages don't exist.
_NO_GAME_PAGES = {"football/ufl", "football/cfl", "hockey/pwhl"}


def _league_names() -> dict[str, str]:
    """ESPN league path -> a readable name ("football/college-football" -> "College Football")."""
    by_code = {code: name for code, name, _ in LEAGUES if code}
    out: dict[str, str] = dict(RUGBY_NAMES)
    for code, targets in _BY_CODE.items():
        for path, _ in targets:
            if code in by_code:
                out.setdefault(path, by_code[code])
    for _, targets in _BY_TEXT:
        for path, _ in targets:
            out.setdefault(path, path.split("/")[-1])
    return out


LEAGUE_NAMES = _league_names()


def league_name(path: str | None) -> str | None:
    if not path:
        return None
    if path in LEAGUE_NAMES:
        return LEAGUE_NAMES[path]
    return path.split("/")[-1].replace("-", " ").title()


def game_url(event_id: str | None, path: str | None) -> str | None:
    """The game's page on ESPN.com; None for a sport without one. Each was opened to check, with games
    past and to come (January 2027)."""
    if not event_id or not path or "/" not in path or path in _NO_GAME_PAGES:
        return None
    sport, league = path.split("/", 1)
    if sport not in _GAME_PAGES:
        return None
    return "https://www.espn.com/" + _GAME_PAGES[sport].format(league=league, id=event_id)


def _game(e: dict | None) -> dict | None:
    if not e:
        return None
    return {
        "id": e.get("id"), "league": league_name(e.get("league")), "home": e.get("home"), "away": e.get("away"),
        "start": e.get("start"), "note": e.get("note") or None, "url": game_url(e.get("id"), e.get("league")),
    }


def item(p: OutputProgramme, ch: OutputChannel) -> dict | None:
    """What ESPN did with one listing, or None when it had nothing to do with it."""
    d = p.data or {}
    prov = d.get("_prov") or {}
    out = d.get("_out") or {}
    filled, replay, college, check = d.get("_espn"), d.get("_espn_replay"), d.get("_espn_league"), d.get("_espn_check")
    live = d.get("_espn_live")
    changed = sorted(k for k, v in prov.items() if v == "espn")
    if not (filled or replay or live or college or check or changed):
        return None
    if filled:
        kind = "encore" if filled.get("encore_of") else "teams"
    elif live:
        kind = "live"
    elif replay or "previously_shown" in changed:
        kind = "replay"
    elif check:
        kind = "unchanged"
    else:
        kind = "college"
    reasons = [{"check": c, "code": r, "text": REASONS.get(c, {}).get(r, r)} for c, r in (check or {}).items()]
    original = (filled or {}).get("original") or {}
    return {
        "id": p.id,
        "channel": ch.name,
        "number": ch.number,
        "start": p.start,
        "stop": p.stop,
        "kind": kind,
        "college": (league_name(_BY_CODE[college][0][0]) if college in _BY_CODE else college) if college else None,
        "title": out.get("title") or d.get("title"),
        "sub_title": out.get("sub_title") if out else d.get("sub_title"),
        "before": {"title": original.get("title"), "sub_title": original.get("sub_title")} if filled else None,
        "after": {"title": d.get("title"), "sub_title": d.get("sub_title")} if filled else None,
        "changed": changed,
        "original_air_date": d.get("original_air_date") if kind == "replay" else None,
        "year": d.get("year") if kind == "replay" else None,
        "game": _game(filled or replay or live),
        "encore_of": filled.get("encore_of") if filled else None,
        "reasons": reasons,
    }


@router.get("/listings")
def listings(s: Session = Depends(get_session)):
    rows = s.execute(
        select(OutputProgramme, OutputChannel)
        .join(OutputChannel, OutputChannel.id == OutputProgramme.channel_id)
        .order_by(OutputProgramme.start, OutputChannel.number, OutputChannel.name)
    ).all()
    items = [x for p, ch in rows if (x := item(p, ch))]
    return {"listings": items}
