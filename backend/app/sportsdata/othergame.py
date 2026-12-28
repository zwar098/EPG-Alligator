"""Tell two sources' listings of different games apart when their titles are alike.

"College Football" over "Fenway Bowl: James Madison vs. Pittsburgh" and "College Football - Miami at
North Carolina" match by title, so the merge took the one's details for the other. Sources also
spell the same game many ways ("Man Utd v A.Villa", "Dallas at Philadelphia"), so two listings are
only different games when that's certain: whichever way round their teams are paired, one pair is
two teams known in the listings' own league, and known as different ones. Only there: "Miami" in an
NFL listing isn't the one team the index has by that name, Inter Miami.
"""

from __future__ import annotations

from ..formatting.sports import parse_sports
from . import espn, teamindex


def _known(name: str, league: str | None, sport: str | None) -> set[str]:
    """The teams of the league, or else the sport, that the name may mean; empty when unknown."""
    path = espn.team_list_path(league) if league else None
    if path and "college" in path:  # not in the index, which goes by names alone
        team = espn.find_team(path, name)
        return {team.display} if team else set()
    return teamindex.full_names_in(name, league, sport)


def _other_team(a: str, b: str, league: str | None, sport: str | None) -> bool:
    """Whether the names are certainly two teams' (unknown names could be anyone's)."""
    x, y = set(espn.norm_name(a).split()), set(espn.norm_name(b).split())
    if x <= y or y <= x:
        return False  # "Bradford" and "Bradford City"
    known, others = _known(a, league, sport), _known(b, league, sport)
    return bool(known and others) and not known & others


def other_game(a: dict, b: dict) -> bool:
    """Whether two listings (as their sources give them) are certainly of different games."""
    one, two = (parse_sports(d.get("title"), d.get("sub_title"), d.get("categories") or []) for d in (a, b))
    if not all((one.away_team, one.home_team, two.away_team, two.home_team)):
        return False
    if one.league and two.league and one.league != two.league:
        return False  # read differently: no one list of teams to go by
    where = (one.league or two.league, one.sport or two.sport)
    return all(_other_team(one.away_team, x, *where) or _other_team(one.home_team, y, *where)
               for x, y in ((two.away_team, two.home_team), (two.home_team, two.away_team)))
