"""Sort sports listings into Games, Events, Game Replays, Event Replays, Classics and Sports Shows.

A listing is sport when it has a category of any of the sports types, matches the Games title
pattern, or names two teams and a league. It then goes, first match wins, to:

1. Sports Shows: a Sports Shows word in the title or subtitle ("Highlights", "Postgame",
   "Review"), a documentary, or one of its categories ("Sports non-event", "Sports talk").
2. Classics: a game or event (two sides, a fight, or an Events word or category) played at least
   N seasons ago (a setting on Classics, 2: before last season), by the date the replay check
   found (or the source gave, unless the listing's own words say otherwise). When no date is known: a Classics word ("All-Time", "Retro") or
   category; "Classic sport event" only with a description that speaks of an old game too, since
   some sources give it to any replay (this week's Test cricket).
3. Events: a fight (UFC, PFL, boxing): a card is many fights, not one matchup.
4. Games: two sides named ("Texans at Steelers", "Hull KR v St Helens").
5. Events: an Events word ("Grand Prix", "Qualifying") or category ("Sports event", "Golf").
6. Sports Shows: anything else (SportsCenter, NFL Live, Total Football).

A Game or Event that is too short to be the whole thing (Games 60 minutes or less, Events 20,
each a setting on its type) is highlights or a condensed replay: a Sports Show. A listing
marked live or new never is. Classics keep their short packages ("PL Greatest", 15 minutes).

A Game or Event marked Repeat (by its source, the ESPN replay check or its first-aired date), or
with the category "Classic sport event", and not Live or New is a Game Replay or an Event Replay. With Classics switched off (a setting on
Classics), classics are replays too, flagged or not.

"Last season" follows the league: leagues playing within a calendar year (MLB, MLS, WNBA, CFL,
and events without a league) count seasons by year; the rest (NFL, NBA, NHL, college, European
soccer) by seasons starting in July, so in December 2026 the current NFL season is 2026 and the
current Premier League season 2026/27.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone, tzinfo

from .sports import _COMBAT, TOURNAMENT_LEAGUES, _find_league, parse_sports

GAMES, EVENTS, CLASSICS, SHOWS = "sports", "sports_events", "sports_classics", "sports_shows"
GAME_REPLAYS, EVENT_REPLAYS = "sports_game_replays", "sports_event_replays"
REPLAYS = (GAME_REPLAYS, EVENT_REPLAYS)
SPORTS_TYPES = (GAMES, EVENTS, GAME_REPLAYS, EVENT_REPLAYS, CLASSICS, SHOWS)  # as the Formats page lists them
CLASSIC_SEASONS = 2  # a classic was played at least this many seasons ago: before last season

# Leagues whose season is a calendar year; everything else with a league runs from July to June.
CALENDAR_LEAGUES = {"mlb", "milb", "mls", "usa.nwsl", "wnba", "cfl", "ufl", "ncaabb", "aus.w", "the100m", "the100w",
                    "afl", "nrl", "ipl", "psl", "cpl", "t20blast", "mlc", "ksa.1", "country", *TOURNAMENT_LEAGUES} - {"iihf"}  # the World Juniors: December 26 to January 5

SHOW_WORDS = [
    "highlights", "hlts", "highlight", "review", "preview", "recap", "pregame", "pre-game", "pre game", "postgame",
    "post-game", "post game", "pre-match", "post-match", "magazine", "podcast", "countdown", "scoreboard", "tonight",
    "today", "now", "central", "center", "centre", "sportscenter", "news", "report", "show", "talk", "insider", "inside",
    "studio", "hub", "extra", "best of", "best bowling", "best batting", "top 5", "top 10", "top 20", "top 25",
    "top 50", "top 100", "plays of", "of the week", "weekly", "analysis", "breakdown", "film room", "mailbag",
    "roundtable", "debate", "first take", "around the horn", "pardon the interruption", "the herd", "unfiltered",
    "gameday", "kickoff show", "draft", "awards", "documentary", "condensed", "uncut", "behind the", "moments",
    "a history of", "notebook", "journey to", "story", "grand prix sunday", "chequered flag", "pre qualifying",
    "pre-qualifying", "qualifying draw", "cup draw", "final draw", "draw ceremony", "speedfreaks", "all access",
]
CLASSIC_WORDS = [
    "all-time", "all time", "retro", "classics", "classic games", "greatest", "vault", "rewind", "reloaded", "flashback",
    "throwback", "archive", "archives", "legends", "memorable", "remember when", "instant classic",
]
EVENT_WORDS = [
    "grand prix", "qualifying", "practice", "race", "sprint", "final round", "first round", "second round",
    "third round", "tournament", "championship", "championships", "open", "masters", "world cup", "tour",
    "fight night", "main card", "prelims", "card", "bout", "rodeo", "marathon", "regatta", "rally",
    "slalom", "downhill", "super-g", "pursuit", "relay", "heats", "invitational", "grand slam", "darts",
    "snooker", "poker", "500", "400", "nascar", "indycar", "formula 1", "f1", "motogp", "pga", "lpga", "liv golf",
    "races", "racing", "horse racing", "cup", "trophy", "challenge", "pbr", "bull riding", "x games",
]
# Added to the list since 0.7.0. A saved list that still has all the older words gets them too
# (`with_new_words`).
NEW_SHOW_WORDS = ["wrap-up", "lookahead", "curtain call", "motogp films", "racing on the edge", "chasing the dream",
                  "all in: indycar", "greatest solheim cup"]
_OLD_SHOW_WORDS = SHOW_WORDS
SHOW_WORDS = [*_OLD_SHOW_WORDS, *NEW_SHOW_WORDS]
# Shows whose titles read like an event's or a game's: "Open Mike - Dane Swan", "Test Wrap - AUS v NZ".
_SHOW_TITLES = re.compile(r"\bopen mi(?:ke|c)\b|\bnfl films\b|\b(?:test|match) wrap\b|\bcricket daily\b|\bpre[- ]show\b", re.I)
# "BBL - Post Game Scorchers v Thunder": the show around a game, not the game.
_AROUND = re.compile(r"\b(?:pre|post)[- ]?(?:game|match)\b", re.I)
# Films about sport, whatever their title says: "Keep Calm and Slalom", "30 for 30".
DOCUMENTARY = ("documentary", "biography", "docudrama")
# Sport whose sources file it as something else ("Exercise").
_SPORT_TITLES = re.compile(r"\bcrossfit games\b|\brogue invitational\b", re.I)
# "Anthology": what Gracenote calls highlight packages ("Plays of the Month", "SC").
# Not sport on its own: the BBC's "Top of the Pops" and "Saturday Kitchen" are anthologies too.
NOT_ALONE = {"anthology"}
SHOW_CATEGORIES = ["sports non-event", "sports talk", "anthology"]
CLASSIC_CATEGORIES = ["classic sport event", "classic sports event"]
# What a description says of an old game: "Relive Man City and Tottenham's quarter-final", "a classic
# match from years gone by", "the 2019 play-off final".
_OLD_GAME = re.compile(
    r"\b(?:reliv(?:e|ing)|revisit(?:s|ing)?|look(?:s|ing)? back (?:at|on)|(?:years|days) gone by|from the archives?|"
    r"(?:it )?was a classic|classic (?:match|game|encounter|clash|contest|final|bout|fight|race|meeting|tie|test))\b", re.I)
_YEARS_GAME = re.compile(
    r"\bthe ((?:19[5-9]|20[0-3])\d) (?:[\w'’-]+ ){0,4}(?:final|semi-?final|quarter-?final|match|game|race|grand prix|tournament)s?\b", re.I)
EVENT_CATEGORIES = [
    "sports event", "golf", "motorsports", "motorsport", "racing", "auto racing", "horse racing", "boxing", "mma",
    "wrestling", "cycling", "athletics", "track and field", "skiing", "biathlon", "darts", "snooker", "poker",
    "rodeo", "swimming", "gymnastics", "figure skating", "triathlon", "sailing", "rowing", "motorcycle racing",
    "motorcycle", "curling", "bull riding", "pro wrestling", "surfing", "action sports", "multi-sport event",
]


_YEAR = re.compile(r"(?<![\d/])((?:19[5-9]|20[0-3])\d)(?![\d/]|['’]?s\b)")  # not a decade, "1990's"
# "A look back at UFC 204 from 2016", "UFC Fight Night in Dublin from October 2015".
_FROM_YEAR = re.compile(r"\bfrom (?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* )?((?:19[5-9]|20[0-3])\d)\b", re.I)
# "EFL 15/16: Huddersfield v Reading", "SPFL 2017/18", "EFL P/O 99-00": a season, by its two years.
_SEASON = re.compile(r"(?<![\d/-])((?:19|20)?\d\d)[/-](\d\d)(?![\d/-])")
# Shows of old games, whose air date is often the episode's: "MotoGP Classics", "Darts Gold".
ARCHIVE = re.compile(r"\b(?:retro|classics|greatest|reloaded|revisited|rewind|vault|archives?|flashback|games of the year|"
                     r"throwback|all-time games|gold(?! cup| medal))\b", re.I)
# A full date in a description: "From April 15, 2007.", "From Feb. 16, 2008."
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FULL_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),\s+((?:19|20)\d{2})\b", re.I)
_NO_DATE = ("1969-12-31", "1970-01-01")  # an empty date, read as the computer's day zero
# "Quarterfinal: Teams TBA", "TBA vs. TBA": a game whose teams aren't known yet.
_TEAMS_TBA = re.compile(r"\bteams? (?:TBA|TBD)\b|\b(?:TBA|TBD) (?:vs\.?|v|at|@) (?:TBA|TBD)\b", re.I)
# "NBA Basketball", "Premier League Soccer", "College Football": a league's game broadcast.
_BROADCAST = re.compile(r"\b(?:football|basketball|baseball|hockey|soccer|softball|volleyball|lacrosse|rugby)\s*$", re.I)
# What may come before the league in such a title: "Live: FA Cup Football", "2026 Men's College
# Basketball". Anything else makes it a show's name: "Always College Football".
_BROADCAST_LEAD = re.compile(r"^(?:(?:live|new|the|men'?s|women'?s|(?:19|20)\d\d(?:[/-]\d\d)?)\b[\s:,.-]*)*$", re.I)


def is_broadcast(title: str | None) -> bool:
    """"NBA Basketball", "College Football", or just the league's name ("Premier League", "Live:
    EFL Championship"): a league's game broadcast, teams not listed."""
    title = (title or "").strip()
    league = _find_league(title)
    m = league[2].search(title) if league else None
    if m and _BROADCAST_LEAD.match(title[:m.start()]) and not title[m.end():].strip(" :-–|"):
        return True  # the league's name and nothing else
    if not _BROADCAST.search(title):
        return False
    return not m or bool(_BROADCAST_LEAD.match(title[:m.start()]))


def season_label(text: str | None) -> tuple[int, str] | None:
    """A season named in the text, as (its starting year, "2015/16"); None unless exactly one."""
    found = set()
    for a, b in _SEASON.findall(text or ""):
        first = int(a) if len(a) == 4 else (1900 if int(a) >= 50 else 2000) + int(a)
        if (first + 1) % 100 == int(b):  # "15/16" yes, "12/09" (a date) no
            found.add(first)
    if len(found) != 1:
        return None
    first = found.pop()
    return first, f"{first}/{(first + 1) % 100:02d}"


def with_new_words(words: list[str]) -> list[str]:
    """A saved Sports Shows list with the words added since, unless older ones were taken out of it
    or it has been saved with any of the new ones."""
    have = {w.lower() for w in words if isinstance(w, str)}
    if have >= set(_OLD_SHOW_WORDS) and not have & set(NEW_SHOW_WORDS):
        return [*words, *NEW_SHOW_WORDS]
    return words


def words_pattern(words: list[str]) -> re.Pattern | None:
    """Whole words or phrases, not case sensitive: "now" matches "NHL Now", not "Snow"."""
    words = [w.strip() for w in words or [] if w and w.strip()]
    if not words:
        return None
    alts = sorted((re.escape(w) for w in words), key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(alts) + r")(?!\w)", re.I)


def season_of(day: date, league: str | None) -> int:
    """The season a day belongs to, as its starting year."""
    if not league or league in CALENDAR_LEAGUES:
        return day.year
    return day.year if day.month >= 7 else day.year - 1


def showing_day(start: int | None, tz: tzinfo | None = None) -> date:
    """The day of the showing where the viewer is (Settings' time zone)."""
    return datetime.fromtimestamp(start, tz or timezone.utc).date() if start else date.today()


def _told_when(d: dict) -> tuple[date, date, int, date | None] | None:
    """When a listing's own words say its game was played: (first day, last day, year, and the day
    itself when the description gives it). From a season or single year in the title or subtitle
    ("2007/08: Fulham v Manchester United", "1994: British GP"), or for a show of old games in the
    description ("2001 FA Cup."). A year may start in December ("2016 World Darts Championship")
    and end in February (the 2007 NFL season's Super Bowl)."""
    text = " ".join(x for x in (d.get("title"), d.get("sub_title")) if x)
    desc = d.get("desc") or ""
    archive = bool(ARCHIVE.search(text))
    found = None
    for source in (text, desc) if archive else (text,):
        if season := season_label(source):
            found = date(season[0], 7, 1), date(season[0] + 1, 7, 31), season[0]
        elif len(years := {int(y) for y in _YEAR.findall(source)}) == 1:
            year = years.pop()
            found = date(year - 1, 12, 1), date(year + 1, 2, 28), year
        if found:
            break
    if not found:
        return None
    days = set()
    for month, day, year in FULL_DATE.findall(desc):
        try:
            days.add(date(int(year), MONTHS.index(month[:3].lower()) + 1, int(day)))
        except ValueError:
            continue
    day = days.pop() if len(days) == 1 else None
    return *found, day if day and found[0] <= day <= found[1] else None


def air_date_fits(d: dict, today: date | None = None) -> bool:
    """Whether the source's original air date can be the day the game shown was played. Not an empty
    date (Dec 31, 1969); nor, with no episode named, the day a series began ("NFL Football", 2002);
    nor one after the year the listing itself gives ("MotoGP Classics | 1994: British GP", 2013);
    nor an old-games show's from over a year before `today` when it gives no year, as it's likely the
    episode's ("MotoGP Rewind" shows this season's races days after them)."""
    aired = d.get("original_air_date")
    if not isinstance(aired, str) or len(aired) < 10 or d.get("_espn_dated"):
        return True
    if aired[:10] in _NO_DATE:
        return False
    cats = {c.lower() for c in d.get("categories") or []}
    if not d.get("sub_title") and (is_broadcast(d.get("title")) or ("series" in cats and "special" not in cats)):
        return False
    if told := _told_when(d):
        return aired[:10] <= told[1].isoformat()
    if not ARCHIVE.search(" ".join(x for x in (d.get("title"), d.get("sub_title")) if x)):
        return True
    return aired[:10] >= ((today or date.today()) - timedelta(days=365)).isoformat()


def played_on(d: dict, today: date | None = None) -> tuple[date | None, int | None]:
    """When the game shown was played: (the date, or None; else the year, or None).

    `today` is the showing's own day, where the viewer is. US sources often give that day as the
    original air date: that says nothing, so a date on or after it is ignored, and a year in the
    title ("MotoGP Rewind: Valencia 2026") is used instead. A replay ESPN dated (`_espn_dated`)
    may be from that same day. The build may set `_played` (`mark_previous_showings`): the date
    another showing of the programme gives, or "" when the air date is only a previous showing's.
    A date that can't be the game's (`air_date_fits`) gives way to what the listing says.
    """
    fits = air_date_fits(d, today)
    known = d.get("_played")
    aired = d.get("original_air_date") if known is None else known
    trusted = bool(known) or bool(d.get("_espn_dated"))
    if not fits and not known:
        aired = None
    if known == "" and str(d.get("year") or "")[:4] == str(d.get("original_air_date") or "")[:4]:
        fits = False  # the year is of the date set aside
    if isinstance(aired, str) and len(aired) >= 10:
        try:
            played = date.fromisoformat(aired[:10])
            if today is None or played < today or (trusted and played == today):
                return played, None
        except ValueError:
            pass
        else:
            aired = "today"
    try:
        year = int(str(d["year"])[:4]) if d.get("year") and fits else None  # it goes with the date
    except ValueError:
        year = None
    told = _told_when(d)
    if year and told and told[2] < year:
        year = told[2]  # "Test Classic - 2024 NZL v AUS", from a guide that says 2025
    if told and told[3] and (today is None or told[3] < today):
        return told[3], None  # "From Sept. 17, 1996."
    # The year of the showing, from a source that also gave the showing as the air date: no help.
    if year and not (aired == "today" and today and year == today.year):
        return None, year
    text = " ".join(x for x in (d.get("title"), d.get("sub_title")) if x)
    if season := season_label(text):
        return None, season[0]
    years = {int(y) for y in _YEAR.findall(text)}
    if len(years) == 1:
        return None, years.pop()
    if told:
        return None, told[2]
    years = {int(y) for y in _FROM_YEAR.findall(d.get("desc") or "")}
    return (None, years.pop()) if len(years) == 1 else (None, None)


def played_text(d: dict, start: int | None, tz: tzinfo | None = None) -> str | None:
    """When the game shown was played, for a template: "Nov 4, 2001", or "2001" when only the
    year is known; None when nothing better than the showing's own day is known. This year counts
    only when the title says it ("Games of the Year | 2026: ..."): sources fill in the showing's
    year as the programme's."""
    today = showing_day(start, tz)
    played, year = played_on(d, today)
    if played:
        return f"{played:%b} {played.day}, {played.year}"
    text = " ".join(x for x in (d.get("title"), d.get("sub_title")) if x)
    season = season_label(text)
    if season and season[0] == year:
        return season[1]  # "2015/16"
    return str(year) if year and (year != today.year or str(year) in text) else None


def is_old(d: dict, start: int | None, league: str | None, seasons: int = CLASSIC_SEASONS,
           tz: tzinfo | None = None) -> bool | None:
    """Whether the game shown was played at least `seasons` seasons ago (2: before last season);
    None when no date is known."""
    today = showing_day(start, tz)
    played, year = played_on(d, today)
    if played is None and year is None:
        return None
    current = season_of(today, league)
    if played is not None:
        return season_of(played, league) <= current - seasons
    # Only a year: for a July-June league it could be either season that touches it.
    return year <= current - seasons


def says_old(desc: str | None, newest: int) -> bool:
    """Whether a description speaks of an old game, and of no year after `newest`."""
    desc = desc or ""
    if any(int(y) > newest for y in _YEAR.findall(desc)):
        return False
    return bool(_OLD_GAME.search(desc) or _YEARS_GAME.search(desc))


def replay_category(d: dict) -> str | None:
    """The category that says a listing is a replay, of an old game or only of last night's."""
    return next((c for x in d.get("categories") or [] if (c := x.lower()) in CLASSIC_CATEGORIES), None)


def classic_rules(rules: dict | None) -> tuple[bool, int]:
    """Classics' switch and age from its rules: (on, seasons)."""
    rules = rules or {}
    try:
        seasons = min(50, max(1, int(rules.get("seasons") or CLASSIC_SEASONS)))
    except (TypeError, ValueError):
        seasons = CLASSIC_SEASONS
    return rules.get("enabled", True) is not False, seasons


class SportsSorter:
    """Built from the sports types' rules (categories and words, and Classics' switch and age)."""

    def __init__(self, types: dict[str, dict], tz: tzinfo | None = None) -> None:
        self.types = types
        self.tz = tz  # for the showing's own day

        def cats(tid):
            return {c.strip().lower() for c in ((types.get(tid) or {}).get("rules") or {}).get("categories") or [] if c.strip()}

        def words(tid):
            return words_pattern(((types.get(tid) or {}).get("rules") or {}).get("words") or [])

        self.cats = {tid: cats(tid) for tid in SPORTS_TYPES}  # any of them makes a listing sport
        self.classics_on, self.classic_seasons = classic_rules((types.get(CLASSICS) or {}).get("rules"))
        self.words = {tid: words(tid) for tid in (EVENTS, CLASSICS, SHOWS)}
        self.all_cats = set().union(*self.cats.values())
        self.sport_cats = self.all_cats - NOT_ALONE

        def short(tid):
            try:
                return max(0, int(((types.get(tid) or {}).get("rules") or {}).get("short_minutes") or 0))
            except (TypeError, ValueError):
                return 0

        # Games and Events this short (in minutes) are highlights or condensed replays; 0 = off.
        self.short = {GAMES: short(GAMES), EVENTS: short(EVENTS)}
        games = types.get(GAMES) or {}
        pat = (games.get("rules") or {}).get("title_pattern") or ""
        self.title_pattern = re.compile(pat, re.I) if pat else None

    def is_sports(self, d: dict, cats: set[str]) -> bool:
        if cats & self.sport_cats or _SPORT_TITLES.search(d.get("title") or ""):
            return True
        return bool(self.title_pattern and d.get("title") and self.title_pattern.search(d["title"]))

    def sort(self, d: dict, start: int | None = None, stop: int | None = None, want: str | None = None) -> tuple[str, str]:
        """(type id, why) for a sports listing. `want`: Games or Events when a fix says it's always
        one, so only whether it's a replay or a classic is worked out."""
        minutes = (stop - start) // 60 if start and stop else 0
        tid, why, game = self._sort(d, start, minutes, want)
        replays = GAME_REPLAYS if game else EVENT_REPLAYS
        if tid == CLASSICS:
            return (tid, why) if self.classics_on else (replays, f"{why}; Classics is off")
        limit = self.short.get(tid)
        # Live or New: coverage joined in progress, or a game the source split in two. Highlights
        # and condensed replays are never marked New.
        fresh = d.get("is_live") or d.get("is_new")
        if limit and 0 < minutes <= limit and not fresh and not want:
            what = "highlights or a condensed replay" if tid == GAMES else "highlights"
            return SHOWS, f"{minutes} min: {what}, not the whole {'game' if tid == GAMES else 'event'}"
        if tid in (GAMES, EVENTS) and not fresh:
            if d.get("previously_shown"):
                return replays, f"marked Repeat; {why}"
            if c := replay_category(d):
                return replays, f"a replay by its category “{c}”; {why}"
        return tid, why

    def _sort(self, d: dict, start: int | None, minutes: int = 0, want: str | None = None) -> tuple[str, str, bool]:
        """(type id, why, whether it's a game rather than an event) before the length, replay
        and Classics switch checks. `minutes`: how long the listing runs, 0 when not known."""
        cats = {c.lower() for c in d.get("categories") or []}
        text = " | ".join(x for x in (d.get("title"), d.get("sub_title")) if x)
        info = parse_sports(d.get("title"), d.get("sub_title"), d.get("categories"), d.get("_league"))
        teams = bool(info.home_team and info.away_team)
        # Words count outside the team names: "North Carolina Central" is a team, not a show. And
        # outside a game's alternate broadcast: "Command Center: Indiana at BYU" is the game.
        feeds = (info.broadcast_note or "").split(" - ") if teams else []
        for name in [info.away_team, info.home_team, *feeds] if teams else ():
            if name:
                text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " · ", text, flags=re.I)

        def word(tid):
            rx = self.words[tid]
            m = rx.search(text) if rx else None
            return m.group(0) if m else None

        def cat(tid):
            found = sorted(cats & self.cats[tid])
            return found[0] if found else None

        # "NBA Basketball"; a league without art or ESPN only with its sport ("League One Volleyball").
        named_only = bool(info.league or info.league_name and not d.get("sub_title")
                          and _BROADCAST.search(d.get("title") or "")) and \
            is_broadcast(d.get("title"))
        # A game (two sides, or a league's game with the teams not named) or else an event: which
        # replays type it goes to.
        game = info.league not in _COMBAT and (
            teams or bool(_TEAMS_TBA.search(text)) or named_only)
        if want:
            game = want == GAMES
        said = " | ".join(x for x in (d.get("title"), d.get("sub_title")) if x)
        if not want and (m := _SHOW_TITLES.search(said) or _AROUND.search(said)) and (
                m.re is _SHOW_TITLES or self.words[SHOWS] and self.words[SHOWS].search(m.group(0))):
            return SHOWS, f"“{m.group(0)}” in the title", game
        if not want and (w := word(SHOWS)):
            return SHOWS, f"“{w}” in the title", game
        if not want and not d.get("is_live") and (c := next((c for c in DOCUMENTARY if c in cats), None)):
            return SHOWS, f"category “{c}”", game
        # The category gives way to an Events word (a downhill race the source files as
        # "non-event") and to two sides playing longer than highlights run (Sky's 130-minute
        # "Int Rugby U: AUS v NZ 2nd Test").
        whole_game = teams and minutes > (self.short[GAMES] or 60)
        if not want and (c := cat(SHOWS)) and not word(EVENTS) and not whole_game:
            return SHOWS, f"category “{c}”", game
        event_word, event_cat = word(EVENTS), cat(EVENTS)
        # A date only says "classic" for a game or event: a show's first air date says nothing.
        competition = want or teams or info.league in _COMBAT or event_word or event_cat
        # Nor does it for a live one ("College Basketball", dated the day the series began).
        old = is_old(d, start, info.league, self.classic_seasons, self.tz) if competition and not d.get("is_live") else None
        if old:
            played, year = played_on(d, showing_day(start, self.tz))
            ago = "before last season" if self.classic_seasons == 2 else f"{self.classic_seasons} or more seasons ago"
            return CLASSICS, f"played {played.isoformat() if played else played_text(d, start, self.tz) or year}, {ago}", game
        if old is None:
            if w := word(CLASSICS):
                return CLASSICS, f"“{w}” in the title", game
            newest = season_of(showing_day(start, self.tz), info.league) - self.classic_seasons
            told = says_old(d.get("desc"), newest)
            for c in sorted(cats & self.cats[CLASSICS]):
                if told or c not in CLASSIC_CATEGORIES:
                    return CLASSICS, f"category “{c}”" + (", and its description is of an old game" if told else ""), game
        if want:
            return want, "your fix", game
        if info.league in _COMBAT:
            return EVENTS, f"a {info.league_name} fight card", game
        if teams:
            return GAMES, f"two sides: {info.away_team} and {info.home_team}", game
        if _TEAMS_TBA.search(text):
            return GAMES, "a game, teams not known yet", game
        if named_only:
            return GAMES, f"a {info.league_name} game broadcast", game  # "NBA Basketball", teams not listed (yet)
        if event_word:
            return EVENTS, f"“{event_word}” in the title", game
        if event_cat:
            return EVENTS, f"category “{event_cat}”", game
        return SHOWS, "sport, but no game or event named", game

