"""How each rule decides, for the Rules page: the groups, and each rule's full explanation.

history.RULES says what a rule is; this says exactly how it works. Numbers and word lists are read
from the code that uses them, so the page can't fall behind; where a rule matches patterns, its
examples are checked against the pattern by the tests (`EXAMPLES`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import fixes
from .formatting import flags, guessing, lists, notetext, sports, sportsort
from .formatting.formats import SAME_GAME_WITHIN, normalize_formats
from .merge import engine
from .metadata import tmdb
from .settings_store import DEFAULTS
from .sportsdata import college, encores, espn, oneoff, ranks, replays, tba, thumbs


@dataclass(frozen=True)
class Group:
    id: str
    name: str
    about: str
    rules: tuple[str, ...]


# In the order the build runs them.
GROUPS = (
    Group("merging", "Merging the sources", "Each channel's sources become one schedule.",
          ("merged", "desc_tags", "desc_matchup", "left_out", "stale", "tba_sources", "same_event")),
    Group("espn", "ESPN and live games", "Games are checked against ESPN's public schedules and results.",
          ("college_league", "espn_teams", "espn_encore", "espn_live", "espn_replay", "espn_joined", "live_title")),
    Group("guessing", "Guessing the category",
          "For listings whose own categories don't say what they are. The clues are tried in this order, and the "
          "first that works is used.",
          ("guess_ad", "guess_slot", "guess_title", "guess_known", "guess_sports_channel", "guess_news_channel",
           "guess_sports_title", "guess_news_title")),
    Group("tmdb", "TMDB", "Shows and films are looked up on The Movie Database.", ("tmdb_split", "tmdb_fill")),
    Group("flags", "New, Live, Premiere and Repeat", "Flags and dates, beyond what the sources say.",
          ("previous_showing", "repeat_date", "same_episode", "placeholder_repeat", "timed_news", "aired_live",
           "desc_dated", "first_aired", "live_news", "simulcast", "dated_game", "aired_earlier", "classic")),
    Group("formatting", "Names, artwork and formats", "Each listing gets a content type and is written with its format.",
          ("ranks", "sorted", "read_game", "event_note", "template", "sponsors", "art", "format_category", "hidden",
           "live_replaces_new", "old_film", "premiere_replaces_new")),
)

# The settings that switch a rule on, where there are any: one of them is enough.
SWITCHES = {
    "tmdb_split": ("tmdb_enabled",), "tmdb_fill": ("tmdb_enabled",),
}

# Rules switched on the Rules page itself -> what happens with it off. Kept as `rules_off`.
OFF = {
    "same_event": "These listings go without their teams, so they may not be treated as games.",
    "college_league": "These listings go without a league, so they may not be treated as games.",
    "espn_teams": "These games stay “Teams TBA” or without teams, unless another source or an earlier airing names them.",
    "espn_encore": "These repeats stay “Teams TBA”.",
    "espn_live": "These listings keep the flags their source gives.",
    "espn_replay": "These listings keep the flags and date their source gives.",
    "espn_joined": "These listings keep the flags their source gives.",
    "live_title": "These listings keep the flags their source gives.",
    "previous_showing": "The source's date is trusted, even when it's only an earlier showing's.",
    "repeat_date": "These repeats say they first aired that day.",
    "placeholder_repeat": "These listings keep the Repeat and date their source gives.",
    "timed_news": "These newscasts keep the flags their source gives.",
    "same_episode": "Missing details stay empty.",
    "aired_live": "These listings stay New. Newscasts among them then count as new, so they're marked Live.",
    "desc_dated": "These listings keep the flags and date their source gives.",
    "first_aired": "No Repeat is added.",
    "live_news": "These listings show New instead of Live.",
    "simulcast": "Listings without a flag stay without one.",
    "dated_game": "No Repeat is added.",
    "aired_earlier": "No Repeat is added.",
    "classic": "No Repeat is added.",
    "ranks": "Formats that show a ranking leave it out.",
    "sponsors": "Sports listings keep their sponsors' names.",
    "live_replaces_new": "These listings are marked both Live and New.",
    "old_film": "Films keep Premiere whenever a source gives it.",
    "premiere_replaces_new": "These listings are marked both Premiere and New.",
}
# The rules that look something up at ESPN: with all of them off, there's no ESPN page.
ESPN = ("college_league", "espn_teams", "espn_encore", "espn_live", "espn_replay", "espn_joined", "ranks")
# Limits edited on the Rules page: setting -> (rule, label, lowest, highest).
NUMBERS = {
    "tba_minutes": ("espn_teams", "Minutes from the listing", 5, 180),
    "live_early_minutes": ("espn_live", "Minutes before the listing", 0, 180),
    "game_hours": ("espn_replay", "Hours a game may last", 1, 12),
    "long_game_hours": ("espn_replay", "Hours a football or baseball game may last", 1, 12),
    "aired_earlier_hours": ("aired_earlier", "Hours to look back", 1, 48),
    "simulcast_minutes": ("simulcast", "Minutes apart", 1, 60),
    "new_film_years": ("old_film", "Years a film keeps Premiere", 0, 100),
}
# Choices made there: setting -> (rule, label, ((value, words), ...)).
CHOICES = {
    "event_note_source": ("event_note", "Where event notes come from first", (("listing", "the listing"), ("espn", "ESPN"))),
}
# Lists edited there as text, one entry per line: rule -> ((key, label, what one entry is, hint, example), ...).
TEXTS = {
    "live_news": ((
        "taped_shows", "Taped shows", "taped show",
        "A news title with any of these in it isn't marked Live. Shows added to the built-in list "
        "in later updates appear on their own, unless you removed them.", ""),),
    "sponsors": ((
        "sponsors_to_drop", "Sponsors to drop", "sponsor",
        "Taken out when it comes before an event's own name. Type it as listings write it, capitals and all. Sponsors "
        "added to the built-in list in later updates appear on their own, unless you removed them.", ""),),
    "guess_known": ((
        "known_shows", "Well-known shows", "well-known show",
        "Separate a show's categories with commas. Use categories your Formats page sorts by, or the "
        "listing stays in Other. Shows added to the built-in list in later updates appear on their own, unless you "
        "removed them.", ""),),
    "read_game": (
        ("added_leagues", "Added leagues", "added league",
         "For leagues the app doesn't know, with the words that mean each one, separated by commas. They're looked for "
         "in the title, subtitle and categories, after the built-in leagues' own words. These leagues have no "
         "ESPN results or league artwork.", "Super League = Super League Rugby, Betfred Super League"),
        ("own_team_names", "Team names", "team name",
         "A team as your listings write it, and its full name. The |fullteams filter in your formats shows the "
         "full name, and ESPN's games are matched by it too. These come before ESPN's names.",
         "Plymouth P. = Plymouth Parkway"),
    ),
}
# And ones edited as a table: (key, label, one of them, hint).
TABLES = {
    "read_game": (
        ("league_names", "League names", "league name",
         "What {league_name} and {league_title} show in your formats. Leave your name empty to keep the league's own. "
         "Untick the sport to leave it out of {league_title}. A tournament keeps its year. ESPN results, artwork and "
         "sorting don't change."),
    ),
}
# Their rules' sentences on the page, with the box to edit where {the setting} is.
SENTENCES = {
    "espn_teams": "Exactly one game fits the listing's league and network, and starts within {tba_minutes} minutes of it.",
    "espn_replay": "ESPN doesn't have the game on at the listing's time, and it started at least {game_hours} hours before "
                   "({long_game_hours} for football and baseball).",
    "espn_live": "ESPN has the game starting during the listing, or up to {live_early_minutes} minutes before it.",
    "aired_earlier": "The same teams were on in the last {aired_earlier_hours} hours.",
    "simulcast": "The same broadcast starts within {simulcast_minutes} minutes on another channel, which marks it.",
    "live_news": "News marked New is live, except {taped_shows}.",
    "guess_known": "The show is one of {known_shows}, which some sources send with no category.",
    "read_game": "The league and teams are read from the listing's text, using {league_names}, {added_leagues} and "
                 "{own_team_names}.",
    "event_note": "What the game is, such as a round or a bowl. Taken from {event_note_source} first, then {other_event_note_source}.",
    "sponsors": "Takes {sponsors_to_drop} out of sports listings.",
    "old_film": "A film loses Premiere when it's older than this many years: {new_film_years}",
}
PAIRS = {k: label for k, label, *_ in TEXTS["read_game"]}  # lists saved as their text
CHANGES = {"taped_changes": "taped shows", "sponsor_changes": "sponsors", "known_changes": "well-known shows"}
SETTING_KEYS = ("rules_off", "fixes", *NUMBERS, *CHOICES, *CHANGES, *PAIRS, "league_names")
TEXT_LIMIT = 20000  # characters in a list
ROW_LIMIT, NAME_LIMIT = 500, 120  # leagues in a table, characters in a name


class Choices:
    """What the Rules page's settings mean to a build."""

    def __init__(self, values: dict):
        self.off = set(values.get("rules_off") or [])
        early = values.get("live_early_minutes")
        self.live_early_start = replays.EARLY_START if early is None else int(early) * 60  # 0 is a choice too
        self.tba_window = int(values.get("tba_minutes") or 30) * 60
        self.game_hours = (int(values.get("game_hours") or 3), int(values.get("long_game_hours") or 4))
        self.aired_earlier_within = int(values.get("aired_earlier_hours") or 12) * 3600
        self.simulcast_within = int(values.get("simulcast_minutes") or 15) * 60
        self.known = lists.known_shows(values.get("known_changes"))
        self.taped = flags.taped_pattern(flags.taped_shows(values.get("taped_changes")))

    def on(self, rule: str) -> bool:
        assert rule in OFF, rule
        return rule not in self.off


def check(values: dict[str, Any]) -> dict[str, Any]:
    """The Rules page's settings among `values`, as they'll be saved. ValueError for a bad one."""
    out: dict[str, Any] = {}
    if "rules_off" in values:
        off = values["rules_off"]
        if not isinstance(off, list) or not all(isinstance(r, str) for r in off):
            raise ValueError("The rules switched off must be a list")
        out["rules_off"] = [r for r in OFF if r in off]  # not one a newer version had
    if "fixes" in values:
        out["fixes"] = fixes.check(values["fixes"], OFF)
    for key, (_, label, low, high) in NUMBERS.items():
        if key in values:
            n = values[key]
            if isinstance(n, bool) or not isinstance(n, (int, float)) or n != int(n) or not low <= n <= high:
                raise ValueError(f"{label} must be a whole number from {low} to {high}")
            out[key] = int(n)
    for key, (_, label, options) in CHOICES.items():
        if key in values:
            if values[key] not in [v for v, _ in options]:
                raise ValueError(f"{label} must be one of: {', '.join(v for v, _ in options)}")
            out[key] = values[key]
    for key, name in CHANGES.items():
        if key not in values:
            continue
        c = values[key]
        if c is not None and not (isinstance(c, dict) and all(
                isinstance(c.get(k, []), list) and all(isinstance(x, str) for x in c.get(k, [])) for k in ("removed", "added"))):
            raise ValueError(f"The list of {name} is damaged")
        out[key] = c
    if "league_names" in values:
        rows = values["league_names"]
        if not isinstance(rows, str) and not (isinstance(rows, list) and all(
                isinstance(r, dict) and isinstance(r.get("league"), str) and isinstance(r.get("name") or "", str) for r in rows)):
            raise ValueError("The list of league names is damaged")
        if len(rows) > (TEXT_LIMIT if isinstance(rows, str) else ROW_LIMIT) or not isinstance(rows, str) and any(
                len(r["league"]) > NAME_LIMIT or len(r.get("name") or "") > NAME_LIMIT for r in rows):
            raise ValueError(f"League names can have up to {ROW_LIMIT} leagues, with names of up to {NAME_LIMIT} characters")
        out["league_names"] = lists.league_rows(rows)
    for key, label in PAIRS.items():
        if key in values:
            if not isinstance(values[key], str) or len(values[key]) > TEXT_LIMIT:
                raise ValueError(f"{label} must be text of up to {TEXT_LIMIT:,} characters")
            out[key] = lists.tidy(values[key])
    return out


def taped_text(changes: dict | None = None) -> str:
    """The taped shows for the page's box, one per line."""
    built_in = [t for t in flags.taped_shows(changes) if t in flags.TAPED_SHOWS]
    return "\n".join([*_shows(built_in), *((changes or {}).get("added") or [])])


def texts(values: dict) -> dict[str, str]:
    """The lists edited on the page, as their boxes' text; the built-in ones for {}."""
    return {"taped_shows": taped_text(values.get("taped_changes")),
            "sponsors_to_drop": "\n".join(notetext.sponsor_lines(values)),
            "known_shows": lists.known_text(values.get("known_changes")),
            **{k: values.get(k) or "" for k in PAIRS}}


def from_text(key: str, text: str) -> tuple[str, Any]:
    """A list's box -> (setting, its value). ValueError for a line that can't be used."""
    label = next(t[1] for boxes in TEXTS.values() for t in boxes if t[0] == key)
    if len(text) > TEXT_LIMIT:
        raise ValueError(f"{label}: that list is too long")
    if key == "taped_shows":
        return "taped_changes", flags.taped_changes(text)
    if key == "sponsors_to_drop":
        if bad := notetext.bad_lines(text):
            raise ValueError(f"{label}: “{bad[0].strip(" =")}” needs both a sponsor and what replaces it")
        return "sponsor_changes", notetext.changes_from_text(text)
    if bad := lists.problem(text, words=key == "added_leagues"):
        raise ValueError(f"{label}: {bad}")
    return ("known_changes", lists.known_changes(text)) if key == "known_shows" else (key, lists.tidy(text))


def switch(rule: str) -> dict | None:
    """A rule's controls on the page: {"off": what happens without it (None: it has no switch),
    "sentence", "numbers", "choices", "tables", "texts"}. None for a rule that isn't changed there."""
    if rule not in OFF and rule not in SENTENCES:
        return None
    built_in = texts({})
    return {
        "off": OFF.get(rule),
        "sentence": SENTENCES.get(rule),
        "numbers": [{"key": k, "label": label, "min": low, "max": high, "default": DEFAULTS[k]}
                    for k, (r, label, low, high) in NUMBERS.items() if r == rule],
        "choices": [{"key": k, "label": name, "options": [{"value": v, "label": words} for v, words in options]}
                    for k, (r, name, options) in CHOICES.items() if r == rule],
        "tables": [{"key": key, "label": label, "noun": noun, "hint": hint} for key, label, noun, hint in TABLES.get(rule, ())],
        "texts": [{"key": key, "label": label, "noun": noun, "hint": hint, "example": example, "default": built_in[key]}
                  for key, label, noun, hint, example in TEXTS.get(rule, ())],
    }


# Titles the pattern rules match, checked by the tests.
EXAMPLES = {
    "guess_news_title": ["Eyewitness News", "NewsChannel 8 at 6PM", "Good Morning America", "Meet the Press",
                         "Face the Nation", "NBC Nightly News", "10 Tampa Bay at 11pm", "Politics Nation"],
    "guess_sports_title": ["Front Office Sports Tonight", "Patriots All Access", "Bruins Pregame", "Postgame Live",
                           "Week 12 Highlights", "Titans Game Plan"],
    "placeholder": ["Paid Programming", "To Be Announced", "Sign Off", "Off Air", "Goal Rush is not live right now"],
}


def _time(seconds: int) -> str:
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds % size == 0:
            n = seconds // size
            return f"{n} {name}{'' if n == 1 else 's'}"
    return f"{seconds} seconds"


def _pct(share: float) -> str:
    return f"{share:.0%}"


def _list(label: str, items) -> dict:
    return {"label": label, "items": list(items)}


def _leagues() -> dict:
    """The built-in leagues by sport: soccer's in two, and sports with only a few together."""
    by: dict[str, set[str]] = {}
    for code, name, _ in sports.LEAGUES:
        sport = sports.sport_of(code, name, [name]) or ""
        if sport == "Soccer":
            nations = name != "FIFA Club World Cup" and (name in sports.TOURNAMENTS or "Friendly" in name)
            sport = "Soccer: national teams" if nations else "Soccer: leagues and cups"
        by.setdefault(sport, set()).add(name)
    groups = {k: v for k, v in by.items() if k and len(v) >= 3}
    other = set().union(*(v for k, v in by.items() if k not in groups))
    groups = [{"label": k, "items": sorted(groups[k], key=str.lower)} for k in sorted(groups)]
    groups.append({"label": "Other sports", "items": sorted(other, key=str.lower)})
    return {**_list("Known leagues", [n for g in groups for n in g["items"]]), "groups": groups}


def _shows(titles) -> list[str]:
    return [lists.pretty(t) for t in titles]


def explain(values: dict) -> dict[str, dict]:
    """rule -> {"points": [sentences], "lists": [{"label", "items"}, maybe with "groups" of them], "steps": [sentences, numbered
    after the points]}, with the settings' values."""
    types = {t["id"]: t for t in normalize_formats(values.get("formats"))["types"]}
    seasons = (types.get(sportsort.CLASSICS) or {}).get("rules", {}).get("seasons", sportsort.CLASSIC_SEASONS)
    classics_on, seasons_ago = sportsort.classic_rules((types.get(sportsort.CLASSICS) or {}).get("rules"))
    ago = f"{seasons_ago} or more seasons ago" if seasons_ago != 1 else "last season or earlier"
    sorting = [
        "Sports Shows, by its words or categories, or as a documentary.",
        f"Classics: a game or event played {ago}, or without a date, by its words or categories. The category "
        "“Classic sport event” needs a description of an old game too. A year in the title, or in an old-games show's description, counts over the source's date."
        + ("" if classics_on else " Classics is off, so these go to Game Replays or Event Replays."),
        "Events, for a fight card.",
        "Games: two sides, teams not known yet, or a league's broadcast.",
        "Events, by its words or categories.",
        "Sports Shows, for anything left.",
        "Then a Game or Event no longer than its type's highlights limit becomes a Sports Show, unless it's marked Live or New.",
        "Last, a Game or Event marked Repeat or with the category “Classic sport event”, and not Live or New, becomes a Game "
        "Replay or Event Replay.",
    ]
    ads = (types.get("other") or {}).get("rules", {}).get("categories") or []
    majority = values.get("merge_mode") == "majority"
    use = Choices(values)
    unflagged = "Only for a game or event with no New, Live, Premiere or Repeat flag."
    out: dict[str, tuple] = {
        # ---- merging
        "merged": ([
            "Merge mode now: " + ("majority vote. At least two sources, and more than half of those covering the slot, must "
                                  "agree on what's on; otherwise the best source decides." if majority else
                                  "priority order. The channel's first source sets the schedule and the others fill its gaps."),
            f"Two listings are the same show when their titles are at least {values.get('title_similarity', 80)}% alike "
            f"and they overlap by at least {_pct(float(values.get('min_overlap') or 0.5))} of the shorter one.",
            "A gap is filled only if at least half of the listing fits in it, and at least "
            f"{values.get('min_gap_fill_minutes', 5)} minutes.",
            "Details the best source leaves empty come from the next source that has them. Categories are combined from all of them.",
        ],),
        "desc_tags": ([
            "Some sources end a description with its genres and a date, like “(Crime drama, Action) - 2026-11-28”.",
            "Brackets count only when every item reads like a genre and at least one is a known genre, so “(Part 2)” stays.",
            "The genres become the categories and the date the original air date, but only where the source gives none.",
        ], [_list("Known genres", sorted(guessing.GENRES))]),
        "desc_matchup": ([
            "Some sources run the matchup into the description: “Tottenham Hotspur v ArsenalBitter north London rivals…”.",
            "Only when the listing has no subtitle, its title names no teams, and ESPN knows both teams.",
        ],),
        "left_out": ([
            f"A source is left out of a channel when it agrees with every other source less than {_pct(engine.OUTLIER_BELOW)} "
            f"of the time, while two others agree with each other at least {_pct(engine.PEERS_ABOVE)}.",
            f"Two sources are compared only over at least {_time(engine.MIN_COMPARED_SECONDS)} of shared schedule, and at "
            "least three sources are needed: with two, there's no telling which is wrong.",
            "It usually means a wrong mapping or time correction. The Dashboard shows a warning too.",
        ],),
        "stale": ([
            "Each source has its own “Consider outdated after” time.",
            "If every source of a channel is outdated, they're used anyway, with a warning.",
        ],),
        "tba_sources": (["Every source that names the teams must name the same ones, and a team the listing already names must match."],),
        "same_event": ([
            "For a sports listing without a subtitle, whose title has a word such as " + ", ".join(f"“{w}”" for w in oneoff.WORDS) + ".",
            "Every listing in the guide with that title that names teams must name the same two, so “NFL Football” is never filled in.",
            f"The other channel's listing must start within {_time(oneoff.WINDOW)} of it. A bowl's replays take them from the "
            f"game, at least {_time(oneoff.REPLAY_AFTER)} earlier.",
        ],),
        # ---- ESPN
        "college_league": ([
            "For a listing with two teams, no league, and no category that rules sport out.",
            f"Exactly one college league must have those teams playing within {_time(college.WINDOW)} of the listing.",
        ], [_list("Leagues checked", [sports_name(c) for c in college.LEAGUES])]),
        "espn_teams": ([
            "The network counts only when ESPN names one. If the listing names a round, the game must be in it.",
            f"If several games fit, the closest must be at least {_time(tba.CLEAR_LEAD)} closer than the next. Otherwise "
            "nothing changes.",
            "A live listing with only a league for a title, such as “College Basketball”, and no subtitle is filled in too, "
            "but only when ESPN names the channel's network for the game.",
        ],),
        "espn_encore": ([
            f"Looks at the same channel's TBA games of the last {encores.MEMORY_DAYS} days with the same wording.",
            "Every earlier airing that fits must be of the same game, or nothing changes.",
            "The listing must be marked Repeat, or be at a time when ESPN has no game in that league and not marked New.",
        ],),
        "espn_live": ([
            "A game that started earlier than that but could still be on is left alone, unless the source calls the listing New: "
            "see “Marked Live by ESPN: already under way”.",
            "The listing becomes Live and New, and a source's Repeat comes off.",
            "A “Teams TBA” game ESPN fills in is live too, unless the source dates it before that day.",
        ],),
        "espn_replay": ([
            "For a listing of two teams in a league ESPN covers. It becomes a Repeat, New comes off, and the day the game was "
            "played becomes its air date.",
            f"The game shown is the teams' latest meeting: first in the last {replays.RECENT_DAYS} days, then earlier this "
            "season, then past seasons. A season, date, “Game 7” or venue in the listing picks a particular one.",
            "A game that started more recently could still be on, so its listing is left alone, unless the source calls it New: see "
            "“Marked Live by ESPN: already under way”.",
            f"Not when the listing is shorter than {_time(replays.GAME_SLOT)} and they play again within "
            f"{replays.UPCOMING_DAYS} days: that's probably a preview.",
            "Listings the source already marks Live, or gives an earlier air date, are left alone.",
        ],),
        "espn_joined": ([
            "For coverage that joins a game after it started.",
        ],),
        "live_title": ([
            "For games and other sports listings, such as “Live EFL: Bolton v Blackburn”.",
            "Not when ESPN found it's a replay, or the source dates it before that day.",
            "This runs even with the ESPN rules off.",
        ],),
        # ---- guessing
        "guess_ad": ([
            "Once any airing of a title is paid programming, every airing of it is.",
        ], [_list("Paid programming categories now", ads)]),
        "guess_slot": ([
            f"The two listings must cover the same time: at least {_pct(engine.ALIGNED)} of the longer one.",
        ],),
        "guess_title": ([
            f"Uses the title's most common categories, when at least {_pct(guessing.MIN_SHARE)} of its listings that have any agree.",
            "“FBI - Perdition” also counts as “FBI”.",
        ],),
        "guess_known": (["The whole title must match, capitals and “!” aside. “Family Feud - Smith vs. Jones” also counts as “Family Feud”."],),
        "guess_sports_channel": ([
            f"A channel counts as a sports channel when at least {_pct(guessing.SPORTS_SHARE)} of its listings with a clear type "
            f"are sport, and there are at least {guessing.SPORTS_MIN} of those.",
            "On such a channel, listings with no useful category become sport, and so do shows filed only under a general one.",
        ], [_list("General categories", sorted(guessing.GENERIC))]),
        "guess_news_channel": (["For channels with “News” in the name, and others known for it, such as CNN, Al Jazeera and Aaj Tak."],),
        "guess_sports_title": ([], [_list("Titles it matches, for example", EXAMPLES["guess_sports_title"])]),
        "guess_news_title": ([], [_list("Titles it matches, for example", EXAMPLES["guess_news_title"])]),
        # ---- TMDB
        "tmdb_split": ([
            "“9-1-1 - Holy Mother of God” becomes the title “9-1-1” and the subtitle “Holy Mother of God”.",
            "Only when TMDB knows the show, and the listing has no subtitle or one that says the same.",
        ],),
        "tmdb_fill": ([
            "The title must be the same as TMDB's. Between shows with the same name, one from the listing's or your language "
            "setting's country wins, then the more popular one. A show must have been on the air when its episode first aired.",
            "A title that isn't found is also tried without a year or “32nd Annual”, without accents, and by the show's other "
            "names on TMDB. Kids' shows may be made in another language.",
            *(["TMDB's details replace the sources' for a matched episode."]
              if values.get("tmdb_prefer_details") else []),
            f"Up to {tmdb.CAST} cast members are kept. A score needs at least 20 votes.",
            "Episode names that are only a number or a date are ignored.",
        ],),
        # ---- flags
        "previous_showing": ([
            "Some sources date a rerun with the day of its last showing. A date is taken for that when it's the day of an "
            "earlier, non-live showing of the same show or game that doesn't give that date itself.",
            "When most dates of a show of old games (“Darts Gold”) are clearly its episodes', none of them are used.",
            "The earliest date another showing gives is used instead. This decides when a game was played, and whether it's a classic.",
        ],),
        "repeat_date": ([
            "Some sources date a repeat with the day it airs. The date they give for an earlier showing is used instead. "
            "Without one the date is dropped, so TMDB can fill it in if it's on.",
            "Not for sports, where a game can be replayed the day it was played.",
        ],),
        "placeholder_repeat": ([
            "For “To Be Announced” and similar titles, and for paid programming. The date goes too.",
        ],),
        "timed_news": ([
            "Some sources call every edition of a newscast a repeat, since the program began long ago.",
            f"For listings in the News type that no source marks New, Live or Premiere, on within {flags.ON_TIME} minutes of the "
            "time in their title: “News at 6PM”, “News at Noon”, “The Ten O'Clock News”.",
            "It becomes Live and New, and Repeat and its date come off. “Best of” and the taped shows are left alone.",
            "For a channel from another time zone, the difference is worked out from its newscasts that are marked New.",
        ],),
        "same_episode": ([
            "Matches the Gracenote episode id, or the title with the season and episode, or the title and subtitle.",
            "Fills in the subtitle, season, episode and first air date where they're empty.",
            f"New or Repeat is taken only from an airing within {_time(flags.SAME_TIME)}. A later airing of a new episode is a repeat.",
            "Not for sports or news, whose subtitles aren't episodes.",
        ],),
        "aired_live": ([
            f"For sports shows and news: the same episode was Live at least {_time(flags.SAME_TIME)} earlier.",
            "New is removed, and Repeat isn't added.",
        ],),
        "desc_dated": ([
            "For descriptions that start like “From Dec. 7, 2019; host Jennifer Lopez”, when that's before the day it airs.",
            "This wins over a source's New. Listings marked Live or Premiere are left alone.",
        ],),
        "first_aired": ([
            "For episodes only, when no source marks them New, Live, Premiere or Repeat. On a daily show the date can be when "
            "the show began, so a listing needs a subtitle, an episode number or an episode id.",
        ],),
        "live_news": (["For listings in the News type that are marked New.",
                       "The words on the taped list count anywhere in the title."],),
        "simulcast": ([
            unflagged,
            f"Another channel has the same title and subtitle within {_time(use.simulcast_within)}, marked Live or New.",
        ],),
        "dated_game": ([unflagged],),
        "aired_earlier": ([
            unflagged,
            f"The same two teams were on any channel between 30 minutes and {_time(use.aired_earlier_within)} earlier. The first "
            "showing stays as it is, and a game the next day is a new one.",
            "A day's play that carries on after a break, such as Test cricket after lunch, isn't a repeat.",
        ],),
        "classic": ([
            unflagged,
            f"A classic is a game from at least {seasons} seasons ago, or one with a Classics word or category. All of that is "
            "on the Formats page.",
            "A Game Replay or Event Replay with the category “Classic sport event” is marked too.",
        ],),
        # ---- formatting
        "ranks": ([
            "Football uses the Playoff rankings once they're out and the AP poll before. Basketball uses the AP poll; hockey, "
            "volleyball and lacrosse their only poll.",
            "When ESPN has the listing's game, the ranks are the ones from that day, for replays and classics too. "
            "Otherwise it's the current poll, "
            f"for replays up to {ranks.RECENT_DAYS} days old.",
            f"A poll older than {espn.POLL_MAX_AGE_DAYS} days isn't used.",
            "They show only where a format uses them.",
        ],),
        "sorted": ([
            "Paid programming comes first, then a listing with two teams of one league, then the types in the order they're "
            "listed on the Formats page.",
            "It's sport with a category of any sports type, a title that matches the Games pattern, or two teams of one league. "
            "Sport is then sorted in this order, and the first that fits is used:",
        ], [], sorting),
        "read_game": ([
            "The league comes from the title, subtitle and categories: a built-in league's words first, then those of "
            "leagues you added. If they don't say, it's the league both teams play in, "
            f"or the one at least {_pct(sports.SHOW_MIN_SHARE)} of the show's other listings name.",
            "“A vs. B” is read as A at home, and “A at B” as B at home.",
            "A college team takes ESPN's name when that's no longer: “Texas-San Antonio” becomes “UTSA”.",
        ], [_leagues()]),
        "event_note": ([
            f"If neither has one, another channel's listing of the same game within {_time(SAME_GAME_WITHIN)} can lend its note.",
            "Results and scheduling memos are left out, “College Football Playoff” is shortened to “CFP”, and the current year is dropped.",
        ],),
        "template": (["Each type has its own set of templates, with a preview."],),
        "sponsors": ([
            "For the sports types only: “Edward Jones Big 12 Championship” becomes “Big 12 Championship”, and “… presented by "
            "AT&T” is cut.",
            "A sponsored league gets its own name: “Sky Bet Championship” becomes “EFL Championship”.",
            "A name that is only its sponsor stays whole, such as “ReliaQuest Bowl”, and so do venues, such as “Capital One Arena”.",
        ],),
        "art": ([
            "For games and events, game-thumbs is asked about each team first, under a few versions of its name.",
            "If it would show a different team, the league's picture is used. If it only lacks a team, the matchup is still used.",
            f"Good answers are kept {_time(thumbs.OK_SECONDS)}, and others {_time(thumbs.NOT_OK_SECONDS)} before asking again.",
        ],),
        "format_category": (["Each type can add one category, which helps players like Plex and Jellyfin."],),
        "hidden": (["Each type has switches for what goes in the guide, such as episode numbers, cast and ratings."],),
        "live_replaces_new": ([],),
        "old_film": ([
            "Sources call a film's first showing on a channel a premiere, even a decades-old one.",
        ],),
        "premiere_replaces_new": (["Runs after the older-film check, so a Premiere that's removed doesn't take New with it."],),
    }
    return {r: {"points": x[0], "lists": x[1] if len(x) > 1 else [], "steps": x[2] if len(x) > 2 else []} for r, x in out.items()}


def sports_name(code: str) -> str:
    return next((name for c, name, _ in sports.LEAGUES if c == code), code)


def is_on(rule: str, values: dict) -> bool | None:
    """Whether the rule's own switch is on; None for a rule without one."""
    if rule in OFF:
        return Choices(values).on(rule)
    keys = SWITCHES.get(rule)
    return any(values.get(k) for k in keys) if keys else None
