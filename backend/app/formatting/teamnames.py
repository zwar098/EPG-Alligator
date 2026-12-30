"""Full team names for the |fullteams filter: "Nott'm Forest v Brighton" -> "Nottingham Forest v
Brighton & Hove Albion".

Each listing's two teams (as the sports parser found them) are looked up: first in the user's own
list (Rules page, "Plymouth P. = Plymouth Parkway", for clubs ESPN doesn't list), then in ESPN's team
lists in the listing's league (sportsdata/teamindex.py), so "Spurs" in a Premier League game is
Tottenham Hotspur. ESPN's club tags (FC, AFC, ...) are dropped unless they're part of how the club
is known ("Sydney FC", "AFC Wimbledon"). The filter swaps those names wherever they appear in the text it's given, and
leaves anything it doesn't know as it is.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ..sportsdata import espn, teamindex


# A club tag at the start or end of ESPN's name ("AFC Bournemouth", "Adelaide United FC").
_TAG = re.compile(r"^(?:1\. FC|AFC|FC|CF|SC|AC|AS|SV)\s+(?P<a>.+)$|^(?P<b>.+?)\s+(?:AFC|FC|CF|SC|AC|SV)$")
# Clubs the tag tells apart from another club or a city: AFC Wimbledon (not Wimbledon FC), Paris
# FC (not Paris Saint-Germain), AC Milan (not Inter), New York City FC and San Diego FC.
KEEP_TAG = {"afc wimbledon", "paris fc", "ac milan", "new york city fc", "san diego fc"}
# Leagues where a club named for its city alone is known with its tag: Sydney FC, Toronto FC, FC Dallas.
CITY_CLUB_LEAGUES = {"mls", "usa.nwsl", "aus.1", "aus.w.1", "ind.1"}


def club_name(full: str, leagues: list[str] = ()) -> str:
    """ESPN's name for a club without its FC, AFC, SC, ... unless that's part of how the club is
    known: "Adelaide United FC" -> "Adelaide United", "AFC Bournemouth" -> "Bournemouth", but
    "Sydney FC" and "AFC Wimbledon" stay."""
    m = _TAG.match(full)
    if not m or espn.norm_name(full) in KEEP_TAG:
        return full
    rest = m["a"] or m["b"]
    if len(rest.split()) == 1 and CITY_CLUB_LEAGUES.intersection(leagues):
        return full
    return rest


def parse_own(text: str | None) -> dict[str, str]:
    """ "Plymouth P. = Plymouth Parkway" lines (one per line) -> normalized short name: full name."""
    own = {}
    for line in (text or "").splitlines():
        short, sep, full = line.partition("=")
        if sep and short.strip() and full.strip():
            own[espn.norm_name(short.strip())] = full.strip()
    return own


class TeamNames:
    """Full names from the user's own list, then ESPN's."""

    def __init__(self, own: str | None = ""):
        self.own = parse_own(own)

    def full(self, name: str | None, league: str | None = None, sport: str | None = None) -> str | None:
        if not name:
            return None
        own = self.own.get(espn.norm_name(name))
        if own:
            return own
        full = teamindex.full_name_in(name, league, sport)
        return club_name(full, teamindex.leagues_of(full)) if full else None

    def replacer(self, home: str | None, away: str | None, league: str | None = None,
                 sport: str | None = None) -> Callable[[str], str] | None:
        """What |fullteams does for one listing: its teams' names in a text made full. None when
        neither team has a different full name."""
        names = {}
        for team in (home, away):
            full = self.full(team, league, sport)
            if team and full and full != team:
                names[team] = full
        if not names:
            return None
        # A full name already in the text stays as it is ("Brighton & Hove Albion" isn't "Brighton").
        names.update({full: full for full in list(names.values())})
        pattern = re.compile(r"(?<![\w'])(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
                             + r")(?![\w'])")
        return lambda text: pattern.sub(lambda m: names[m[1]], text)
