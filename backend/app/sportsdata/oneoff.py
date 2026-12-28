"""Teams for a one-off event whose listing doesn't name them.

A big game is often on several channels at once, and a source may name its teams on some of them
only: "CFP Quarterfinal at the Chick-fil-A Peach Bowl" is "BYU vs. Georgia" on ESPN and has no
subtitle on ESPN2. A sports listing without a subtitle gets it from a listing with the same title
that starts about when it does. A bowl is played once, so its replays get them too, from the game.

The title must be one event's, or the teams would be a guess: it has a word such as "Bowl" or
"Final", and every listing in the guide with that title that names teams names the same two. "NFL
Football" is many games, and stays as it is.
"""

from __future__ import annotations

import re
from collections import defaultdict

from ..formatting.sports import parse_sports
from . import espn

WINDOW = 30 * 60  # how far apart the two listings may start
WORDS = ("Bowl", "Final", "Quarterfinal", "Semifinal", "Championship", "Playoff", "Cup", "Classic", "Round", "Game")
REPLAY_AFTER = 3 * 3600  # a listing this long after the game started is a replay of it
_ONCE = re.compile(r"\bbowl\b", re.I)
_EVENT = re.compile(r"\b(?:bowl|(?:quarter|semi)?-?finals?|championship|playoffs?|cup|classic|round|game)\b", re.I)


def _key(title: str | None) -> str:
    return " ".join((title or "").lower().split())


def _is_sport(d: dict) -> bool:
    cats = [c.lower() for c in d.get("categories") or []]
    return any(c.startswith("sport") for c in cats) and "sports non-event" not in cats


def find_teams(listings: list[tuple[int, int, dict]]) -> dict[int, tuple[str, list[int]]]:
    """For listings as (start, stop, data): the subtitle each one-off event without teams gets, and
    the listings it's from, by position."""
    titles: dict[str, list[int]] = defaultdict(list)
    for i, (_, _, d) in enumerate(listings):
        if _EVENT.search(d.get("title") or ""):
            titles[_key(d["title"])].append(i)
    out = {}
    for same in titles.values():
        empty = [i for i in same if not listings[i][2].get("sub_title") and _is_sport(listings[i][2])]
        if not empty or len(empty) == len(same):
            continue
        teams: dict[int, frozenset] = {}
        for i in same:
            d = listings[i][2]
            if d.get("sub_title"):
                info = parse_sports(d["title"], d["sub_title"], d.get("categories"))
                if info.home_team and info.away_team:
                    teams[i] = frozenset((espn.norm_name(info.home_team), espn.norm_name(info.away_team)))
        if len(set(teams.values())) != 1:
            continue  # nobody names them, or the title is more than one game's
        for i in empty:
            near = [j for j in teams if abs(listings[j][0] - listings[i][0]) <= WINDOW]
            if not near and _ONCE.search(listings[i][2]["title"]):
                near = [j for j in teams if listings[i][0] - listings[j][0] >= REPLAY_AFTER]
            if near:
                # The plainest: "BYU vs. Georgia" over "SkyCast: BYU vs. Georgia".
                out[i] = (min((listings[j][2]["sub_title"] for j in near), key=lambda t: (len(t), t)), near)
    return out
