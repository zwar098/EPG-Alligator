"""College games whose listing doesn't say "college".

US sources often list a college game as just "Drake at Michigan State" or "UConn vs. Illinois",
with no category and no league word. College names can't go in the team index: "Washington",
"Arizona" and "Indiana" are pro cities too, and the same schools play football, basketball and
hockey. So these are checked against ESPN instead: when exactly one college league (men's or
women's basketball, FBS/FCS football, men's hockey) has those two teams playing within a day of
the listing, that's its league. The listing is then a sports one (format, artwork) and goes on to
the TBA and replay checks like any game.

Only listings with two plausible team names, no league found any other way, and no category
making them something else are checked (a "Series" called "Army-Navy Express" stays a series:
ESPN has no game at that time). Categories naming a sport limit the leagues checked.
"""

from __future__ import annotations

from ..formatting.sports import _NOT_SPORT, category_sports, parse_sports
from . import espn

WINDOW = 24 * 3600  # a game this close to the listing may be it (live, joined late, or replayed next day)
# College leagues checked: league code -> sport.
LEAGUES = {"ncaam": "basketball", "ncaaw": "basketball", "ncaaf": "football", "ncaah": "hockey"}


class CollegeFinder:
    def __init__(self) -> None:
        self.found = 0

    @staticmethod
    def _candidate(d: dict) -> tuple[str, str, list[str]] | None:
        """(away, home, league codes to check) for a game listing with no league, else None."""
        if d.get("_league"):
            return None
        cats = d.get("categories") or []
        if any(_NOT_SPORT.search(c) for c in cats):
            return None
        info = parse_sports(d.get("title"), d.get("sub_title"), cats)
        if not (info.home_team and info.away_team) or info.league is not None:
            return None
        named = category_sports(cats)
        codes = [c for c, sport in LEAGUES.items() if not named or sport in named]
        return (info.away_team, info.home_team, codes) if codes else None

    @staticmethod
    def _days(start: int, stop: int) -> list[str]:
        return espn.espn_days(start - WINDOW, stop + WINDOW)

    def prefetch(self, listings: list[tuple[dict, int, int]]) -> None:
        jobs = set()
        for d, start, stop in listings:
            found = self._candidate(d)
            if not found:
                continue
            for code in found[2]:
                for path, params in espn.targets_for("", code):
                    for day in self._days(start, stop):
                        jobs.add((path, params, day))
        espn.fetch_days(jobs)

    def league(self, d: dict, start: int, stop: int) -> str | None:
        """The college league ESPN has these teams playing in around the listing, if exactly one."""
        found = self._candidate(d)
        if not found:
            return None
        away, home, codes = found
        playing = set()
        for code in codes:
            for path, params in espn.targets_for("", code):
                for day in self._days(start, stop):
                    for e in espn.fetch_day(path, params, day) or []:
                        if not e.called_off and abs(e.start - start) <= WINDOW and e.has(away, home):
                            playing.add(code)
        if len(playing) != 1:
            return None
        self.found += 1
        return playing.pop()
