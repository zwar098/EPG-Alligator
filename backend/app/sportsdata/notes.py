"""ESPN's note for the game a listing shows, for {event_note}: "Big Ten Championship", "NBA Cup -
Quarterfinals", "ALCS", "1st Leg".

A game filled in from ESPN (a TBA listing), dated as a replay or marked live already carries its ESPN game, and
the note comes from that. Otherwise the listing's two teams are looked for on ESPN's scoreboard
around its time: a game starting during the listing, or up to a few hours before it (joined in
progress). Results, scheduling memos and stray codes are left out (formatting/notetext.py). Only
runs when a format uses {event_note}.
"""

from __future__ import annotations

from ..formatting.notetext import clean
from ..formatting.sports import parse_sports
from . import espn

EARLY_START = 45 * 60  # the game may start this long before the listing does
IN_PROGRESS = 4 * 3600  # or have started this long before, still on when the listing joins it


def _game(d: dict):
    """(away, home, ESPN targets) for a listing of two teams in a league ESPN covers, else None."""
    title, sub, cats = d.get("title"), d.get("sub_title"), d.get("categories") or []
    info = parse_sports(title, sub, cats, d.get("_league"))
    if not (info.home_team and info.away_team):
        return None
    text = " | ".join(x for x in (title, sub, *cats) if x)
    targets = espn.targets_for(text, info.league)
    return (info.away_team, info.home_team, targets) if targets else None


def _days(start: int, stop: int) -> list[str]:
    return espn.espn_days(start - IN_PROGRESS, stop)


class NoteFinder:
    """ESPN's notes for one build's listings."""

    def __init__(self) -> None:
        self.found = 0

    @staticmethod
    def prefetch(listings: list[tuple[dict, int, int]]) -> None:
        jobs = set()
        for d, start, stop in listings:
            if d.get("_espn") or d.get("_espn_replay") or d.get("_espn_live"):
                continue
            game = _game(d)
            if game:
                for path, params in game[2]:
                    for day in _days(start, stop):
                        jobs.add((path, params, day))
        espn.fetch_days(jobs)

    def note(self, d: dict, start: int, stop: int) -> str | None:
        """ESPN's note for the game `d` shows, or None."""
        known = d.get("_espn") or d.get("_espn_replay") or d.get("_espn_live")
        if known:
            note = clean(known.get("note"))
        else:
            note = None
            game = _game(d)
            if game:
                away, home, targets = game
                events = []
                for path, params in targets:
                    for day in _days(start, stop):
                        events.extend(espn.fetch_day(path, params, day) or [])
                playing = [e for e in events if not e.called_off and e.has(away, home)
                           and start - IN_PROGRESS <= e.start < stop]
                # The one starting with the listing, else the one already on (earlier starts lose
                # to "may start 45 minutes early").
                playing.sort(key=lambda e: (e.start < start - EARLY_START, abs(e.start - start)))
                note = clean(playing[0].note) if playing else None
        if note:
            self.found += 1
        return note
