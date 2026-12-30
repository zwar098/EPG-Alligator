"""Spot sports replays and date them from ESPN.

Guide sources list encores and classic games like any other game ("UCL: Liverpool v Porto",
"Navy vs. Army"), often without marking them as repeats, and US sources give the day of the
showing as the "original air date". A game listing (two teams, a league ESPN covers) is checked
against ESPN:

- ESPN has those teams playing at that time: it's the live game, marked Live and New (a source's
  Repeat flag comes off: alt-casts of a live game are often flagged as repeats). Nothing changes
  when ESPN has them playing that day at a time it hasn't confirmed, or in a game that may still
  be on.
- They play again within a week and the listing is shorter than a game: probably a preview show,
  nothing changes (unless the source says it's a repeat, or it's the first leg of a two-legged tie
  being shown before the second). A listing named for the next game's home side is about it.
- Otherwise it's a replay of the teams' most recent meeting. With a season in the text ("SPFL
  24/25: Rangers v Celtic") it's their meeting that season, picked out by the clues in the
  listing: a day and month, "Game 7", "Final", the venue, the home team, "of 2017", "first"/"last".
- "Game 1"/"Game 2" picks the game of a doubleheader; in the playoffs, "Game N" picks the Nth
  postseason meeting.

A "Teams TBA" game ESPN filled in (tba.py) is one ESPN has at the listing's time, so the build
marks it live too (`as_live`). A game listing whose title starts with "Live" ("Live EFL: Bolton v Blackburn") is marked Live and
New the same way, for leagues ESPN doesn't cover (`live_in_title`), unless ESPN found it's a replay.

A replay is marked previously shown, with the game's date as its original air date. A listing
the source already marks live, or already gives an earlier original air date, is left as the
source has it. When ESPN can't be reached or can't tell, nothing changes.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from zoneinfo import ZoneInfo

from ..formatting.sports import parse_sports
from ..formatting.sportsort import ARCHIVE as _ARCHIVE, FULL_DATE as _DESC_DATE, MONTHS as _MONTHS, air_date_fits
from . import espn

log = logging.getLogger(__name__)
norm = espn.norm_name

EARLY_START = 45 * 60  # the live game may start this long before the listing does (the default)
RECENT_DAYS = 7  # how far back the scoreboards are searched for a recent meeting
UPCOMING_DAYS = 7  # a meeting this soon after the listing makes it a preview, not a replay
UNCONFIRMED_SPAN = 24 * 3600  # a game at a placeholder time this close to the listing may be it
GAME_SLOT = 2 * 3600  # a listing this long shows a game; preview shows are shorter
# A game this many hours old may still be on, so a listing that starts sooner isn't called a replay.
GAME_HOURS = 3
LONG_GAME_HOURS = 4  # for these sports
LONG_GAMES = ("football", "baseball", "cricket")

# 24/25, 2018/19, 2013/2014, 07/08, and Sky's "P/O 22-23" (consecutive years only, so no score)
_SEASON = re.compile(r"(?<![\d/-])((?:19|20)?\d{2})[/-]((?:19|20)?\d{2})(?![\d/-])")
_YEAR = re.compile(r"(?<!\d)(19[5-9]\d|20[0-3]\d)(?!\d)")
_SHORT_YEAR = re.compile(r"(?<![\w'])'(\d{2})(?![\d/])")  # "PL Greatest: Man City v QPR '12"
# Shows of old games that may not say which: "PL Retro: Leicester v Man United", "Darts Gold". Their
# teams' latest meeting is not the game, so without a season they're only marked as repeats.
# (_ARCHIVE, from sportsort.py.)
# Day and month, as Sky Sports puts them at the end of a description: "(01.09)" is 1 September.
_SLASH_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/((?:19|20)?\d{2})(?![\d/])")  # "12/09/26"
_SHORT_DATE = re.compile(r"\((\d{1,2})\.(\d{1,2})\)")
# "Play-Off Final", "2020 Final", but not "Semi-Final", "Quarterfinal", "Finals" or "Final Four".
_FINAL = re.compile(r"(?<![-\w])final\b(?!\s+four)", re.I)
_GAME_NOUN = r"(?:derby|meeting|match|game|clash|encounter|fixture|showdown|tie)"
_FIRST = re.compile(rf"\b(?:first|opening)\s+(?:[\w'’-]+\s+){{0,3}}?{_GAME_NOUN}\b|\bearly[\s-]season\b", re.I)
_LAST = re.compile(rf"\b(?:final|last|closing)\s+(?:[\w'’-]+\s+){{0,3}}?{_GAME_NOUN}\b|\blate[\s-]season\b"
                   r"|\bfinal day of the season\b", re.I)
_GAME_N = re.compile(r"\bGame\s+([1-9])\b", re.I)  # "ALCS, Game 7", "Doubleheader Game 2"
_OF_YEAR = re.compile(r"\bof\s+((?:19|20)\d{2})\b(?![-/]\d)")  # "the final Old Firm derby of 2017"
_VENUE_WORDS = {"the", "stadium", "stadion", "estadio", "stade", "arena", "park", "field", "ground", "centre",
                "center", "dome", "bowl"}


def desc_date(desc: str | None, before: str) -> str | None:
    """The one full date a description gives (YYYY-MM-DD), if it's before `before`."""
    found = set()
    for m in _DESC_DATE.finditer(desc or ""):
        try:
            found.add(datetime(int(m[3]), _MONTHS.index(m[1][:3].lower()) + 1, int(m[2])).strftime("%Y-%m-%d"))
        except ValueError:
            continue
    return found.pop() if len(found) == 1 and min(found) < before else None


def short_date(desc: str | None, hint: tuple[list[int], int | None]) -> str | None:
    """A "(01.09)" day and month in the description, as a date in the season the listing names:
    from July on it's the year the season starts, before July the year it ends."""
    found = set()
    for m in _SHORT_DATE.finditer(desc or ""):
        day, month = int(m[1]), int(m[2])
        starts, year = hint
        y = year or (starts[0] if month >= 7 else starts[0] + 1)
        try:
            found.add(date(y, month, day).isoformat())
        except ValueError:
            continue
    return found.pop() if len(found) == 1 else None


def slash_dates(desc: str | None) -> set[str]:
    """Every date a "12/09/26" in the description could be: month first (US) or day first."""
    found = set()
    for m in _SLASH_DATE.finditer(desc or ""):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        year = y if y >= 100 else 2000 + y if y < 70 else 1900 + y
        for month, day in ((a, b), (b, a)):
            try:
                found.add(date(year, month, day).isoformat())
            except ValueError:
                continue
    return found


def order_word(desc: str | None) -> str | None:
    """"first" or "last" when the description says which meeting of the season it is."""
    first, last = bool(_FIRST.search(desc or "")), bool(_LAST.search(desc or ""))
    return "first" if first and not last else "last" if last and not first else None


def venue_named(desc: str | None, venue: str, teams: tuple[str, str]) -> bool:
    """Whether the description names the game's venue: in full ("Celtic Park"), or by its
    distinctive part ("Wembley"), unless that part is just a team's name."""
    if not desc or not venue:
        return False
    text = f" {espn.norm_name(desc)} "
    full = espn.norm_name(venue)
    if len(full) >= 4 and f" {full} " in text:
        return True
    core = " ".join(w for w in full.split() if w not in _VENUE_WORDS)
    in_team = any(core in espn.norm_name(t) for t in teams)
    return len(core) >= 4 and not in_team and f" {core} " in text


def _season_param_kind(path: str) -> str:
    """How ESPN numbers a league's seasons: soccer by the year it starts ("2024" is 2024-25; rugby
    and cricket are asked for the same way, `espn.season_games`), basketball and hockey by the year it ends ("2027" is 2026-27), the rest by calendar year."""
    sport = path.split("/", 1)[0]
    return "start" if sport in ("soccer", "rugby", "cricket") else "end" if sport in ("basketball", "hockey") else "calendar"


def _earlier_seasons(path: str, when: datetime) -> list[int]:
    """ESPN's numbers for the seasons to look back on when the current one has no meeting. For
    calendar-year leagues, this year's too: in the off-season ESPN's current MLB season is
    already next year's, with nothing played."""
    kind = _season_param_kind(path)
    if kind == "calendar":
        return [when.year, when.year - 1]
    started = when.year if when.month >= 7 else when.year - 1  # seasons that span years start mid-year
    return [started - 1 + (1 if kind == "end" else 0)]


def season_hint(text: str, now_year: int) -> tuple[list[int], int | None] | None:
    """The past season a listing names, as (seasons to ask ESPN for, calendar year to keep or None),
    with the seasons given as start years. None when the listing names no past season."""
    for m in _SEASON.finditer(text):
        first, second = m[1], int(m[2]) % 100
        start = int(first) if len(first) == 4 else (2000 + int(first) if int(first) <= now_year % 100 else 1900 + int(first))
        if (start + 1) % 100 == second and start < now_year:
            return [start], None
    years = [int(m[1]) for m in _YEAR.finditer(text)]
    years += [2000 + int(m[1]) if int(m[1]) <= now_year % 100 else 1900 + int(m[1]) for m in _SHORT_YEAR.finditer(text)]
    for year in years:
        if year < now_year:
            return [year - 1, year], year  # a calendar year spans the end of one season and the start of the next
    return None


def this_season_named(text: str, when: datetime) -> datetime | None:
    """When the listing names the season now under way ("EFL 26/27: Cardiff City v Lincoln" in
    December 2026), the day it began (1 July): the game it shows was played since, not last season."""
    started = when.year if when.month >= 7 else when.year - 1
    for m in _SEASON.finditer(text):
        first, second = m[1], int(m[2]) % 100
        start = int(first) if len(first) == 4 else 2000 + int(first)
        if start == started and (start + 1) % 100 == second:
            return datetime(start, 7, 1, tzinfo=when.tzinfo)
    return None


def _espn_seasons(path: str, starts: list[int], year: int | None) -> list[int]:
    kind = _season_param_kind(path)
    if kind == "calendar":
        return sorted({year} if year else set(starts))
    return sorted({s + 1 if kind == "end" else s for s in starts})


def numbered(meetings: list[espn.Event], n: int, same_day=None) -> espn.Event | None:
    """The game a "Game N" listing shows, from the teams' meetings. With `same_day` (a function
    giving the games on a game's day), a doubleheader first: the Nth game on the day of their
    latest meeting. Then a playoff series: the postseason meeting ESPN's note numbers ("ALCS -
    Game 7"), else the Nth of their postseason meetings ("2004 ALCS, Game 7")."""
    ordered = sorted(meetings, key=lambda e: e.start)
    if same_day is not None and ordered:
        day = same_day(ordered, ordered[-1])
        if len(day) >= 2:
            return day[n - 1] if n <= len(day) else None
    post = [e for e in ordered if e.postseason]
    named = [e for e in post if re.search(rf"\bGame\s+{n}\b", e.note, re.I)]
    if len(named) == 1:
        return named[0]
    return post[n - 1] if 0 < n <= len(post) else None


_ROUND_N = re.compile(r"\b(?:round|rnd|r)\s?(\d{1,2})\b", re.I)  # "Round 7", "RND2", "R10"
_LIVE_TITLE = re.compile(r"^\s*live\b", re.I)  # "Live EFL: …", "LIVE: …", "Live Bundesliga …"


def as_live(d: dict) -> tuple[dict, list[str]]:
    """A copy of `d` marked Live and New and no longer a repeat, and the fields that changed."""
    out = {**d, "is_live": True, "is_new": True}
    changed = ["is_live"] + ([] if d.get("is_new") else ["is_new"])
    if out.pop("previously_shown", None):
        changed.append("previously_shown")
    out.pop("previously_shown_date", None)
    return out, changed


def dated_before(d: dict, local_day: str) -> bool:
    """The source gives an original air date before `local_day`, the day it's shown."""
    aired = d.get("original_air_date")
    return bool(aired) and aired < local_day


def live_in_title(d: dict, local_day: str, is_sport=None) -> tuple[dict, list[str]] | None:
    """A copy of `d` marked Live and New, and the fields that changed, when its title starts with
    "Live" and it's a game (two teams in the title) or, by `is_sport()`, any other sports listing
    ("Live Abu Dhabi F1 GP: Qualifying", "Live Bobsleigh"); None when it isn't, or is marked live already,
    or the source dates it before `local_day` (the day it's shown)."""
    if d.get("is_live") or not _LIVE_TITLE.match(d.get("title") or "") or dated_before(d, local_day):
        return None
    # Teams from the title only: a talk show's subtitle can read like a game ("Live with Kelly and
    # Mark", "Shopping Day at Live").
    info = parse_sports(d.get("title"), None, d.get("categories") or [], d.get("_league"))
    if not (info.home_team and info.away_team) and not (is_sport and is_sport()):
        return None
    return as_live(d)


class ReplayFinder:
    """Marks replays during one build. ESPN data is cached across builds by the espn module."""

    def __init__(self, tz_name: str | None = None, early_start: int = EARLY_START,
                 game_hours: int = GAME_HOURS, long_game_hours: int = LONG_GAME_HOURS) -> None:
        try:
            self.tz = ZoneInfo(tz_name or "UTC")
        except Exception:  # noqa: BLE001 - a bad setting shouldn't stop the build
            self.tz = ZoneInfo("UTC")
        self.early_start = early_start
        self.game_hours, self.long_game_hours = game_hours, long_game_hours
        self.checked = 0
        self.marked = 0
        self.dated = 0
        self.live = 0
        # Why the last check changed nothing (shown on the ESPN page), or "marked".
        self.last_reason: str | None = None

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _game(d: dict):
        """(away, home, ESPN targets, text) for a game listing ESPN covers, else None."""
        if d.get("is_live") or d.get("_espn"):
            return None
        title, sub, cats = d.get("title"), d.get("sub_title"), d.get("categories") or []
        info = parse_sports(title, sub, cats, d.get("_league"))
        if not (info.home_team and info.away_team):
            return None
        text = " | ".join(x for x in (title, sub, *cats) if x)
        targets = espn.targets_for(text, info.league)
        return (info.away_team, info.home_team, targets, text) if targets else None

    def _local_date(self, ts: int) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%Y-%m-%d")

    def _source_knows(self, d: dict, start: int) -> bool:
        """The source gives an original air date before the day it's shown, so trust it (unless it
        can't be the game's: an archive show's episode date)."""
        aired = d.get("original_air_date")
        return bool(aired) and aired < self._local_date(start) and air_date_fits(d)

    @staticmethod
    def _days_around(start: int, stop: int) -> list[str]:
        return espn.espn_days(start - UNCONFIRMED_SPAN, stop + UNCONFIRMED_SPAN)

    @staticmethod
    def _days_before(start: int) -> list[str]:
        return espn.espn_days(start - RECENT_DAYS * 86400, start)

    @staticmethod
    def _days_after(stop: int) -> list[str]:
        return espn.espn_days(stop, stop + UPCOMING_DAYS * 86400)

    def prefetch(self, listings: list[tuple[dict, int, int]]) -> None:
        """Load what the listings will need from ESPN, many requests at a time: first the
        scoreboard days, then the rest (team lists, schedules, the week after a likely replay)
        through a dry run of the checks."""
        jobs, games = set(), []
        for d, start, stop in listings:
            game = self._game(d)
            if not game or self._source_knows(d, start):
                continue
            games.append((d, start, stop))
            for path, params in game[2]:
                for day in self._days_around(start, stop) + self._days_before(start):
                    jobs.add((path, params, day))
        espn.fetch_days(jobs)
        if games:
            scratch = ReplayFinder(str(self.tz), self.early_start, self.game_hours, self.long_game_hours)
            with ThreadPoolExecutor(espn.PARALLEL_REQUESTS, thread_name_prefix="espn") as pool:
                list(pool.map(lambda g: scratch.check(*g), games))

    # ------------------------------------------------------------------ the check

    def check(self, d: dict, start: int, stop: int) -> tuple[dict, list[str]] | None:
        """A copy of `d` marked as a replay and the fields that changed, or None."""
        self.last_reason = None
        game = self._game(d)
        if not game:
            return None
        if self._source_knows(d, start):
            self.last_reason = "source_dated"
            return None
        away, home, targets, text = game
        self.checked += 1
        now_year = datetime.fromtimestamp(start, self.tz).year
        archive = _ARCHIVE.search(" | ".join(x for x in (d.get("title"), d.get("sub_title")) if x))
        # An archive show naming this year ("Games of the Year | 2026") shows a game already played.
        hint = season_hint(text, now_year) or (season_hint(text, now_year + 1) if archive else None)
        title = " | ".join(x for x in (d.get("title"), d.get("sub_title")) if x)
        number = int(m[1]) if (m := _GAME_N.search(title)) else None
        round_no = int(m[1]) if espn.has_rounds(targets[0][0]) and (m := _ROUND_N.search(title)) else None
        if hint:
            meetings, year = self._season_meetings(targets, away, home, hint)
            if round_no is not None:
                meetings = [e for e in meetings if e.round == round_no]
            chosen, day, left = self._pick_in_season(meetings, d.get("desc"), title, home, away, hint, number)
            return self._mark(d, chosen, day, left, year, away, home)

        if archive:
            return self._mark(d, None, None, [], None, away, home)  # an old game, but not which one
        around = self._scoreboards(targets, self._days_around(start, stop))
        if around is None:
            self.last_reason = "espn_down"
            return None  # ESPN unreachable: can't tell
        games = [e for e in around if e.has(away, home)]
        on = [e for e in games if start - self.early_start <= e.start < stop]
        if on:
            self.last_reason = "live"
            return self._mark_live(d, min(on, key=lambda e: abs(e.start - start)))
        if any(not e.time_valid and abs(e.start - start) < UNCONFIRMED_SPAN for e in games):
            self.last_reason = "time_unset"
            return None  # ESPN has them playing around then but hasn't set the time: likely this game
        long = targets[0][0].split("/")[0] in LONG_GAMES
        cutoff = start - (self.long_game_hours if long else self.game_hours) * 3600
        if any(cutoff < e.start < start - self.early_start for e in games):
            self.last_reason = "in_progress"
            return None  # the game may still be on: joined in progress, not a replay

        # Soccer and rugby listings name the home side first ("Sheff Weds v Sheff Utd" is at Hillsborough), so
        # only a meeting at that ground counts. When their recent meetings were all at the other
        # one, it's an older game: left alone.
        home_first = espn.home_first(targets[0][0])
        other_ground = False

        def played(events):
            nonlocal other_ground
            found = [e for e in events if e.start <= cutoff and e.time_valid and not e.called_off and e.has(away, home)]
            if home_first and found:
                here = [e for e in found if e.home.is_named(home)]
                other_ground = other_ground or not here
                return here
            return found

        meetings = played(self._scoreboards(targets, self._days_before(start)) or [])
        if round_no is not None:
            # That round's game, not a final since: this season's, else last season's.
            when = datetime.fromtimestamp(start, espn.DAY_TZ)
            for season in (None, *_earlier_seasons(targets[0][0], when)):
                meetings += played(self._schedule_meetings(targets, away, home, season, start))
            meetings = [e for e in meetings if e.round == round_no]
            if not meetings:
                self.last_reason = "no_meeting"
                return None
        if not meetings:
            meetings = played(self._schedule_meetings(targets, away, home, None, start))
        since = this_season_named(text, datetime.fromtimestamp(start, espn.DAY_TZ))
        if since:
            meetings = [e for e in meetings if e.start >= since.timestamp()]  # not last season's
        for season in [] if since else _earlier_seasons(targets[0][0], datetime.fromtimestamp(start, espn.DAY_TZ)):
            if meetings:
                break
            meetings = played(self._schedule_meetings(targets, away, home, season))
        if not meetings:
            self.last_reason = "other_ground" if other_ground else "no_meeting"
            return None
        latest = max(meetings, key=lambda e: e.start)
        if number:
            if number > 2 or len(self._same_day(meetings, latest)) < 2:
                # Not a doubleheader: a playoff game, perhaps from weeks ago, so add the season's games.
                pool = {e.id: e for e in meetings + played(self._schedule_meetings(targets, away, home, None, start))}
                meetings = list(pool.values())
            latest = numbered(meetings, number, self._same_day) or latest
        if not d.get("previously_shown") and self._preview(targets, away, home, start, stop, latest):
            self.last_reason = "preview"
            return None
        return self._mark(d, latest, None, [], None, away, home)

    @staticmethod
    def _same_day(meetings: list[espn.Event], game: espn.Event) -> list[espn.Event]:
        day = espn.espn_day(game.start)
        return sorted((e for e in meetings if espn.espn_day(e.start) == day), key=lambda e: e.start)

    def _preview(self, targets, away: str, home: str, start: int, stop: int, latest: espn.Event) -> bool:
        """Whether the teams play again within a week, making the listing a preview. Not when it's
        the first leg of a two-legged tie, shown in the week before the second: the listing names
        the first leg's home team first, and the second leg is at the other ground."""
        ahead = [e for e in self._scoreboards(targets, self._days_after(stop)) or []
                 if e.has(away, home) and stop <= e.start <= stop + UPCOMING_DAYS * 86400]
        if not ahead:
            return False
        if not latest.home.is_named(home) and any(e.home.is_named(home) for e in ahead):
            return True  # named for the next game's home side: it's about that game
        if stop - start >= GAME_SLOT:
            return False  # a whole game's slot: a replay, not a preview show (a series' day-after encore)
        first_leg = (start - latest.start <= RECENT_DAYS * 86400 and latest.home.is_named(home)
                     and not any(e.home.is_named(home) for e in ahead))
        return not first_leg

    def _pick_in_season(self, meetings: list[espn.Event], desc: str | None, title: str, home: str, away: str,
                        hint, number: int | None = None) -> tuple[espn.Event | None, str | None, list[espn.Event]]:
        """Which of the season's meetings the listing shows: (the game, or else a date from the
        description, and the meetings still in the running when neither could be told)."""
        left = sorted(meetings, key=lambda e: e.start)
        if day := short_date(desc, hint):  # Sky's "(01.09)"
            on_day = [e for e in left if abs((date.fromisoformat(self._local_date(e.start)) -
                                             date.fromisoformat(day)).days) <= 1]
            return (on_day[0] if len(on_day) == 1 else None), day, []
        if not left:
            return None, None, []
        if days := slash_dates(desc):
            # "12/09/26" is 9 December or 12 September; the season's meetings tell which (and a
            # reading that matches none is likely the airing date, so it's no help).
            on_day = [e for e in left if any(abs((date.fromisoformat(self._local_date(e.start)) -
                                                  date.fromisoformat(day)).days) <= 1 for day in days)]
            if len(on_day) == 1:
                return on_day[0], None, []
        if number and (game := numbered(left, number, None)):
            return game, None, []  # "2004 ALCS, Game 7"
        if _FINAL.search(title):
            return left[-1], None, []  # a final is the season's last meeting (play-off final, cup final)
        named = [e for e in left if venue_named(desc, e.venue, (home, away))]
        if named and len(named) < len(left):
            left = named  # "at Wembley", "at Easter Road"
        left = [e for e in left if e.home.is_named(home)] or left  # "Rangers v Celtic" is at Ibrox
        if m := _OF_YEAR.search(desc or ""):
            left = [e for e in left if datetime.fromtimestamp(e.start, self.tz).year == int(m[1])] or left
        if len(left) == 1:
            return left[0], None, []
        order = order_word(desc)
        if order:
            return (left[0] if order == "first" else left[-1]), None, []
        return None, None, left

    # ------------------------------------------------------------------ ESPN lookups

    @staticmethod
    def _scoreboards(targets, days: list[str]):
        events, reached = [], False
        for path, params in targets:
            for day in days:
                got = espn.fetch_day(path, params, day)
                if got is not None:
                    reached = True
                    events.extend(got)
        return events if reached else None

    @staticmethod
    def _schedule_meetings(targets, away: str, home: str, season: int | None, now: int | None = None) -> list[espn.Event]:
        """The two teams' games in one ESPN season (None = the current one), playoffs included,
        from either team's schedule: one team's may be missing a cup tie the other's has. Teams
        not in the competition's own list are looked for in other leagues' lists. Rugby and cricket have no
        team schedules, so the whole competition's season is read (the current one as of `now`)."""
        for path in dict.fromkeys(p for p, _ in targets):
            if espn.by_season(path):
                if season is None:
                    when = datetime.fromtimestamp(now or datetime.now().timestamp(), espn.DAY_TZ)
                    year = when.year if when.month >= 7 or espn.by_year(path) else when.year - 1
                else:
                    year = season
                meetings = [e for e in espn.season_games(path, year) or [] if e.has(away, home)]
                if meetings:
                    return meetings
                continue
            # Soccer has no separate postseason: its cups and playoffs are competitions of their own.
            parts = (False,) if path.startswith("soccer/") else (False, True)
            for find in (espn.find_team, espn.find_team_anywhere):
                for name in (home, away):
                    team = find(path, name)
                    if team and team.id:
                        meetings = [e for post in parts for e in espn.schedule(path, team.id, season, post) or []
                                    if e.has(away, home)]
                        if meetings:
                            # ESPN sometimes lists a game twice (the 2001 World Series has Games 4
                            # and 5 again, with notes "2635" and "2636"), which would throw off
                            # counting "Game 7".
                            unique: dict[tuple, espn.Event] = {}
                            for e in sorted(meetings, key=lambda e: (e.note or "").isdigit()):
                                unique.setdefault((e.start, norm(e.home.display), norm(e.away.display)), e)
                            return list({e.id: e for e in unique.values()}.values())
        return []

    def _season_meetings(self, targets, away, home, hint) -> tuple[list[espn.Event], int | None]:
        starts, year = hint
        found: dict[str, espn.Event] = {}
        for path in dict.fromkeys(p for p, _ in targets):
            for season in _espn_seasons(path, starts, year):
                for e in self._schedule_meetings([(path, ())], away, home, season):
                    found[e.id] = e
        meetings = [e for e in found.values() if not e.called_off]
        if year:
            meetings = [e for e in meetings if datetime.fromtimestamp(e.start, self.tz).year == year]
        return meetings, year

    # ------------------------------------------------------------------ marking

    def _mark_live(self, d: dict, game: espn.Event) -> tuple[dict, list[str]]:
        """Mark `d` as the live airing of `game`: Live and New, not a repeat."""
        out, changed = as_live(d)
        out["_espn_live"] = {"id": game.id, "league": game.path, "home": game.home.display,
                             "away": game.away.display, "start": game.start, "note": game.note,
                             **espn.game_ranks(game)}
        self.live += 1
        return out, changed

    def _mark(self, d: dict, game: espn.Event | None, day: str | None, left: list[espn.Event],
              year: int | None, away: str, home: str) -> tuple[dict, list[str]] | None:
        """Mark `d` as a replay of `game` (or of `day`). Failing both, a full date in the
        description, else the year if every meeting still in the running shares one."""
        out = {**d, "previously_shown": True}
        changed = ["previously_shown"]
        if out.pop("is_new", None):
            changed.append("is_new")
        if game:
            day = self._local_date(game.start)
            out["_espn_replay"] = {"id": game.id, "league": game.path, "home": game.home.display,
                                   "away": game.away.display, "start": game.start, "note": game.note,
                                   **espn.game_ranks(game)}
        day = day or desc_date(d.get("desc"), self._local_date(int(datetime.now().timestamp())))
        if day:
            # _espn_dated: a date to trust even on the day of the showing (a replay that evening)
            out.update(original_air_date=day, previously_shown_date=day, year=None, _espn_dated=True)
            changed.append("original_air_date")
            self.dated += 1
        else:
            years = {datetime.fromtimestamp(e.start, self.tz).year for e in left} or ({year} if year else set())
            if len(years) == 1:
                out.update(year=str(years.pop()), original_air_date=None, previously_shown_date=None)
                changed.append("original_air_date")
        if d.get("previously_shown") and changed == ["previously_shown"]:
            self.last_reason = "source_said"
            return None  # the source said as much already
        self.last_reason = "marked"
        self.marked += 1
        log.debug("ESPN replay: %r %s -> %s", d.get("sub_title") or d.get("title"), away + " / " + home,
                  out.get("original_air_date") or out.get("year"))
        return out, changed
