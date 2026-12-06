"""Fill in encores of TBA games from the channel's earlier airing.

When "MLS Soccer: TBA at FC Dallas" is filled for the live game (see tba.py), the channel's encore
the next morning still says "TBA at FC Dallas": ESPN has no game at that time, and the replay
check needs teams to work with. But the encore shows a game the channel already aired, and the
filler worked out which one. So every "Teams TBA" airing is remembered for a week, filled or not,
and a later TBA listing on the same channel takes the teams of the earlier airing it repeats.

The protections, since several games may fit:
- Only the same channel's earlier airings count, with the same wording ("Last 16: Teams TBA" is
  not "Quarterfinal: Teams TBA"), within the last week. Sister networks don't count: FS2 re-airs
  games that were on FOX.
- If the listing names a team ("TBA at FC Dallas"), the game must have it on that side.
- If either listing has a description, they must agree, unless the description is boilerplate
  (seen on airings of different games: "All the action from college football").
- Every airing that fits must be of one and the same game. An airing that couldn't be filled
  counts as an unknown game, so it blocks: FS2's encore of "Last 16: Teams TBA" isn't
  necessarily of the one Last 16 game FS2 aired that could be filled.
- With both teams TBA and no description to go on, there must be just one earlier airing.
- Only a listing that looks like an encore is filled: not one marked live, and either marked
  as a repeat or at a time when ESPN has no game in that league.

The encore gets the teams, is marked previously shown, and gets the game's date as its
original air date.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, insert, or_, select

from ..db import session_scope
from ..models import TbaAiring
from . import espn, tba

log = logging.getLogger(__name__)

MEMORY_DAYS = 7

# Some sources end descriptions with the airing's own date: "... in Doha, Qatar. (sports) - 2026-12-07".
_DATE_TAIL = re.compile(r"\s*(?:\([^)]*\)\s*)?-\s*\d{4}-\d{2}-\d{2}\s*$")


def wording_key(d: dict) -> str:
    return re.sub(r"\s+", " ", " | ".join(x for x in (d.get("title"), d.get("sub_title")) if x)).strip().lower()


def desc_key(desc: str | None) -> str:
    return re.sub(r"\s+", " ", _DATE_TAIL.sub("", desc or "")).strip().lower()


@dataclass
class Airing:
    channel_id: int
    start: int
    stop: int
    wording: str
    desc: str
    event: dict | None  # tba.py's "_espn" record: id, league, home, away, start, soccer


class EncoreFiller:
    """Fills encores during one build, from the airings remembered by earlier builds plus the ones
    this build has gone through so far (each channel's listings come in time order)."""

    def __init__(self, remembered: list[Airing], tz_name: str | None = None) -> None:
        try:
            self.tz = ZoneInfo(tz_name or "UTC")
        except Exception:  # noqa: BLE001 - a bad setting shouldn't stop the build
            self.tz = ZoneInfo("UTC")
        self.by_channel: dict[int, list[Airing]] = defaultdict(list)
        self.games_by_desc: dict[str, set[str]] = defaultdict(set)
        self.recorded: list[Airing] = []
        self.filled = 0
        for a in remembered:
            self._add(a)

    def _add(self, a: Airing) -> None:
        self.by_channel[a.channel_id].append(a)
        if a.desc and a.event:
            self.games_by_desc[a.desc].add(a.event["id"])

    def record(self, channel_id: int, start: int, stop: int, original: dict, event: dict | None) -> None:
        """Remember a TBA airing (as the source listed it) and the game it turned out to be, if known."""
        a = Airing(channel_id, start, stop, wording_key(original), desc_key(original.get("desc")),
                   {k: v for k, v in event.items() if k != "original"} if event else None)
        self._add(a)
        self.recorded.append(a)

    def _boilerplate(self, desc: str) -> bool:
        return len(self.games_by_desc.get(desc, ())) >= 2

    def fill(self, d: dict, start: int, stop: int, channel_id: int, reason: str | None) -> tuple[dict, list[str]] | None:
        """`d` filled in from the earlier airing it repeats, and the fields that changed; or None."""
        if d.get("is_live") or reason in (None, "filled", "espn_down"):
            return None
        if not (d.get("previously_shown") or (reason == "no_game" and not d.get("is_new"))):
            return None  # at a time ESPN has games, or marked new: probably live, not an encore
        spot = tba._tba_spot(d)
        if not spot:
            return None
        known, side = tba.known_side(spot[2])
        wording, desc = wording_key(d), desc_key(d.get("desc"))
        use_desc = bool(desc) and not self._boilerplate(desc)

        fits = []
        for a in self.by_channel.get(channel_id, []):
            if a.wording != wording or not 0 < start - a.start <= MEMORY_DAYS * 86400:
                continue
            if use_desc and a.desc and a.desc != desc and not self._boilerplate(a.desc):
                continue  # described as a different game
            fits.append(a)
        if not fits or any(a.event is None for a in fits):
            return None  # nothing aired before, or an airing nobody could identify
        if len({a.event["id"] for a in fits}) != 1:
            return None  # more than one game fits
        described = use_desc and all(a.desc == desc for a in fits)
        if known is None and not described and len(fits) != 1:
            return None  # both teams TBA and nothing but the wording to go on
        game = max(fits, key=lambda a: a.start).event
        if known and not espn.Team(display=game[side]).is_named(known):
            return None
        if game.get("start") and game["start"] >= start:
            return None

        out = tba.apply_matchup(d, spot, game["home"], game["away"], bool(game.get("soccer")))
        day = datetime.fromtimestamp(game["start"], self.tz).strftime("%Y-%m-%d") if game.get("start") else None
        out.update(previously_shown=True, _espn={**game, "encore_of": max(a.start for a in fits),
                                                 "original": {k: d.get(k) for k in ("title", "sub_title")}})
        changed = [spot[0], "previously_shown"]
        if out.pop("is_new", None):
            changed.append("is_new")
        if day:
            out.update(original_air_date=day, previously_shown_date=day, year=None)
            changed.append("original_air_date")
        self.filled += 1
        log.debug("Encore filled %r -> %r", d.get(spot[0]), out[spot[0]])
        return out, changed


# ------------------------------------------------------------------ memory


def load(window_start: int, now: int | None = None) -> list[Airing]:
    """Airings remembered from earlier builds that have left the guide window. Ones still in the
    window are left out: this build lists them again, as they are now."""
    since = (now or int(time.time())) - MEMORY_DAYS * 86400
    with session_scope() as s:
        rows = s.scalars(select(TbaAiring).where(TbaAiring.start >= since, TbaAiring.stop <= window_start)).all()
        return [Airing(r.channel_id, r.start, r.stop, r.wording, r.desc or "", r.event) for r in rows]


def save(recorded: list[Airing], window_start: int, now: int | None = None) -> None:
    """Replace the remembered airings in the guide window with this build's, and forget old ones."""
    since = (now or int(time.time())) - MEMORY_DAYS * 86400
    with session_scope() as s:
        s.execute(delete(TbaAiring).where(or_(TbaAiring.stop > window_start, TbaAiring.start < since)))
        rows = [{"channel_id": a.channel_id, "start": a.start, "stop": a.stop, "wording": a.wording,
                 "desc": a.desc, "event": a.event} for a in recorded]
        if rows:
            s.execute(insert(TbaAiring), rows)
