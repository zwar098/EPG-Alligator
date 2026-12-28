"""College teams' poll ranks for a listing: {away_rank}, {home_rank} and the ranked names.

Each sport's ranks come from one poll (`espn.choose_poll`: football's Playoff rankings when
they're out, else AP; basketball AP; hockey, volleyball and lacrosse their only poll), so two
teams never share a rank. For one game, both ranks come from the same place:

1. ESPN's scoreboard, when the build matched the listing to its game (live, a replay, a filled-in
   TBA): the ranks at the time of the game, under the same rule. A replay or classic whose source
   already dates it was never looked up, so its game is found here, on that day's scoreboard.
2. Otherwise the current poll, for games now and replays played within the last week. A classic,
   or an older replay ESPN couldn't match, gets none: this week's rank would be wrong for it.
"""

from __future__ import annotations

import logging
from datetime import date, tzinfo

from ..formatting import sportsort
from ..formatting.sports import parse_sports
from . import espn

log = logging.getLogger(__name__)

RECENT_DAYS = 7  # a replay this recent can use the current poll
KINDS = (sportsort.GAMES, sportsort.GAME_REPLAYS, sportsort.CLASSICS)


def college_path(league: str | None) -> str | None:
    """ESPN's path for a college league ("ncaaf" -> "football/college-football"), else None."""
    path = espn.team_list_path(league) if league else None
    return path if path and "college" in path else None


def _swapped(game: dict, away: str, home: str, away_t: espn.Team | None, home_t: espn.Team | None) -> bool:
    """Whether the listing names ESPN's home team first ("Wake Forest vs. Miami" for a game at
    Wake Forest's opponent's ground, or a neutral site ESPN files the other way)."""
    if away_t and home_t and game.get("home_id"):
        return away_t.id == game["home_id"] or home_t.id == game.get("away_id")
    as_is = espn.Team(display=game.get("away") or "").score(away) + espn.Team(display=game.get("home") or "").score(home)
    other = espn.Team(display=game.get("home") or "").score(away) + espn.Team(display=game.get("away") or "").score(home)
    return other > as_is


class Ranker:
    """Ranks for one build's listings; ESPN's answers are cached by the espn module."""

    def __init__(self, tz: tzinfo | None = None) -> None:
        self.tz = tz
        self.from_games = self.from_polls = 0

    @staticmethod
    def _on_day(d: dict, info, played: date, away_t: espn.Team | None, home_t: espn.Team | None) -> dict | None:
        """ESPN's game between the listing's teams on the day it was played, if there's exactly one."""
        ids = {away_t.id, home_t.id} if away_t and home_t else None
        found = {}
        for path, params in espn.targets_for(d.get("title") or "", info.league):
            for e in espn.fetch_day(path, params, played.strftime("%Y%m%d")) or []:
                if not e.called_off and (e.has(info.away_team, info.home_team) or {e.away.id, e.home.id} == ids):
                    found[e.id] = e
        if len(found) != 1:
            return None
        game = next(iter(found.values()))
        return {"home": game.home.display, "away": game.away.display, **espn.game_ranks(game)}

    def ranks(self, d: dict, start: int, kind: str) -> dict | None:
        """{"away": 7, "home": None, "from": "game" | "poll"} for a college game with a ranked team."""
        if kind not in KINDS:
            return None
        info = parse_sports(d.get("title"), d.get("sub_title"), d.get("categories") or [], d.get("_league"))
        path = college_path(info.league)
        if not (path and info.away_team and info.home_team):
            return None
        away_t, home_t = espn.find_team(path, info.away_team), espn.find_team(path, info.home_team)

        game = next((g for g in (d.get("_espn_live"), d.get("_espn_replay"), d.get("_espn"))
                     if isinstance(g, dict) and "home_rank" in g), None)
        played = None
        if not game and kind != sportsort.GAMES:
            day = sportsort.showing_day(start, self.tz)
            played, _ = sportsort.played_on(d, day)
            if played:
                game = self._on_day(d, info, played, away_t, home_t)
        if game:
            a, h = game.get("away_rank"), game.get("home_rank")
            if _swapped(game, info.away_team, info.home_team, away_t, home_t):
                a, h = h, a
            if not (a or h):
                return None  # neither was ranked at the time
            self.from_games += 1
            return {"away": a, "home": h, "from": "game"}

        if kind == sportsort.CLASSICS:
            return None
        if kind == sportsort.GAME_REPLAYS:
            if played is None or (day - played).days > RECENT_DAYS:
                return None
        teams = espn.poll(path)
        if not teams:
            return None
        by_id = {t.id: t.rank for t in teams if t.id}
        a = by_id.get(away_t.id) if away_t else None
        h = by_id.get(home_t.id) if home_t else None
        if not (a or h):
            return None
        self.from_polls += 1
        return {"away": a, "home": h, "from": "poll"}
