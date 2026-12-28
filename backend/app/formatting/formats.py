"""Content types and per-type output formats.

Each programme is put in the first content type whose rules match (Other catches the
rest), then that type's templates and options shape what goes into the XMLTV file.
"""

from __future__ import annotations

import copy
import json
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from dataclasses import replace

from . import artwork, notetext, sportsort
from .. import history
from .lists import LeagueNames
from .teamnames import TeamNames
from .sports import _COMBAT, SPORT_NAMINGS, SPORTS_CATEGORIES, desc_note, is_game, parse_sports
from .sportsort import CLASSICS, EVENT_REPLAYS, EVENTS, GAME_REPLAYS, GAMES, SHOWS, SPORTS_TYPES, SportsSorter
from ..sportsdata import espn, thumbs

# game-thumbs artwork: the matchup, or the league's own picture when the teams aren't known.
THUMB_ICON = "[{thumb_path}/thumb.png?logo=true&fallback=true]"
# How {matchup} puts the teams (Formats › Format settings): as the listing does, or one style per sport.
MATCHUP_STYLES = ("listing", "sport")
RANK_STYLES = ("hash", "no")  # "#7 Wake Forest", "No. 7 Wake Forest"
RANK_VARS = ("away_rank", "home_rank", "left_rank", "right_rank", "away_team_ranked", "home_team_ranked", "matchup_ranked")
# Where {event_note} comes from first (the Rules page): the listing's own words, or ESPN's note.
NOTE_SOURCES = ("listing", "espn")
# Listings of one game on other channels start within this of each other (seconds).
SAME_GAME_WITHIN = 15 * 60
# Series and Kids subtitles: "S01E05 · The Rains of Castamere". The default before
# {season_episode} said {se}; saved formats still holding it get the new one.
SE_SUBTITLE = "[{season_episode} · ]{sub_title}"
OLD_SE_SUBTITLE = "[{se} · ]{sub_title}"
# The types with a game-thumbs URL builder (artwork.py) in place of an Artwork URL template.
ART_TYPES = (GAMES, EVENTS, GAME_REPLAYS, EVENT_REPLAYS, CLASSICS)
# The default before {thumb_path}: saved formats still holding it get the new one.
OLD_THUMB_ICON = "[{league}/{away_team|url}/{home_team|url}/thumb.png?logo=true&fallback=true]"
from .template import RenderContext, parse, render, validate

OPTION_KEYS = {
    "include_episode_num": "Episode numbers",
    "include_original_air_date": "Original air date",
    "include_categories": "Categories",
    "include_new": "New flag",
    "include_live": "Live flag",
    "include_premiere": "Premiere flag",
    "include_previously_shown": "Repeat flag",
    "include_credits": "Cast and crew",
    "include_rating": "Ratings",
    "include_icon": "Artwork",
    "icon_fallback": "Use the source's artwork when the template gives none",
}

ALL_ON = {k: True for k in OPTION_KEYS}
# Each flag's option. One "include_flags" option used to cover all three: saved formats still
# holding it get its value for each.
FLAG_OPTIONS = {"is_new": "include_new", "is_live": "include_live", "is_premiere": "include_premiere"}

# Categories that mean paid programming: the Other type's list, checked before every type.
AD_CATEGORIES = ["consumer", "shopping", "infomercial", "paid programming"]

DEFAULT_FORMATS: dict[str, Any] = {
    "types": [
        # The sports types: a sports listing (a category of any of them, the Games title pattern,
        # or two teams and a league) is sorted among them by sportsort.py.
        {
            "id": GAMES, "name": "Games",
            "rules": {"categories": [c for c in SPORTS_CATEGORIES if c not in ("sports event", "sports talk")],
                      "title_pattern": r"\b(NFL|NBA|WNBA|MLB|NHL|MLS|UFC|NCAA|Football|Basketball|Baseball|Hockey|Soccer)\b",
                      "short_minutes": 60},
            "templates": {
                "title": "{title}",
                "sub_title": "{sub_title}",
                "desc": "{desc}",
                "icon": THUMB_ICON,
            },
            "art": artwork.default_art(),
            "thumbs": True,
            "options": {**ALL_ON, "include_episode_num": False},
            "extra_category": "Sports",
        },
        {
            "id": EVENTS, "name": "Events",
            "rules": {"categories": sportsort.EVENT_CATEGORIES, "words": sportsort.EVENT_WORDS, "short_minutes": 20},
            "templates": {
                "title": "{title}",
                "sub_title": "{sub_title}",
                "desc": "{desc}",
                "icon": THUMB_ICON,
            },
            "art": artwork.default_art(),
            "thumbs": True,
            "options": {**ALL_ON, "include_episode_num": False},
            "extra_category": "Sports",
        },
        # Games and Events marked Repeat. No rules of their own: the Repeat flag decides. Saved
        # formats from before them start as a copy of the user's Games and Events (normalize_formats).
        {
            "id": GAME_REPLAYS, "name": "Game Replays",
            "rules": {},
            "templates": {
                "title": "{title}",
                "sub_title": "{sub_title}",
                "desc": "{desc}",
                "icon": THUMB_ICON,
            },
            "art": artwork.default_art(),
            "thumbs": True,
            "options": {**ALL_ON, "include_episode_num": False},
            "extra_category": "Sports",
        },
        {
            "id": EVENT_REPLAYS, "name": "Event Replays",
            "rules": {},
            "templates": {
                "title": "{title}",
                "sub_title": "{sub_title}",
                "desc": "{desc}",
                "icon": THUMB_ICON,
            },
            "art": artwork.default_art(),
            "thumbs": True,
            "options": {**ALL_ON, "include_episode_num": False},
            "extra_category": "Sports",
        },
        {
            "id": CLASSICS, "name": "Classics",
            "rules": {"categories": sportsort.CLASSIC_CATEGORIES, "words": sportsort.CLASSIC_WORDS,
                      "enabled": True, "seasons": sportsort.CLASSIC_SEASONS},
            "templates": {
                "title": "{title}",
                "sub_title": "{sub_title}",
                "desc": "{desc}[ (Played {played})]",
                "icon": THUMB_ICON,
            },
            "art": artwork.default_art(),
            "thumbs": True,
            "options": {**ALL_ON, "include_episode_num": False},
            "extra_category": "Sports",
        },
        {
            "id": SHOWS, "name": "Sports Shows",
            "rules": {"categories": sportsort.SHOW_CATEGORIES, "words": sportsort.SHOW_WORDS},
            "templates": {"title": "{title}", "sub_title": "{sub_title}", "desc": "{desc}", "icon": ""},
            "options": dict(ALL_ON),
            "extra_category": "Sports",
        },
        {
            "id": "movie", "name": "Movies",
            "rules": {"categories": ["movie", "movies", "film", "feature film"], "title_pattern": "", "has_episode": False},
            "templates": {"title": "{title}", "sub_title": "{year}", "desc": "{desc}", "icon": ""},
            "options": {**ALL_ON, "include_episode_num": False},
            "extra_category": "Movie",
        },
        {
            "id": "news", "name": "News",
            "rules": {"categories": ["news", "newsmagazine", "public affairs", "weather", "politics", "bus./financial"],
                      "title_pattern": "", "has_episode": False},
            "templates": {"title": "{title}", "sub_title": "{sub_title}", "desc": "{desc}", "icon": ""},
            "options": {**ALL_ON, "include_episode_num": False, "include_original_air_date": False},
            "extra_category": "News",
        },
        {
            "id": "kids", "name": "Kids",
            # Not "animated" (The Simpsons) or "educational" (travel and how-to shows): Gracenote's
            # children's genre is "Children"; EPGenius's lowercase kind is "(family)".
            "rules": {"categories": ["children", "kids", "family", "children's"], "title_pattern": "", "has_episode": False},
            "templates": {"title": "{title}", "sub_title": SE_SUBTITLE, "desc": "{desc}", "icon": ""},
            "options": dict(ALL_ON),
            "extra_category": "Children",
        },
        {
            "id": "series", "name": "Series",
            "rules": {"categories": ["series", "sitcom", "drama", "comedy", "reality", "documentary", "talk", "talk show",
                                     "game show", "soap", "crime drama", "competition reality", "animated", "animation",
                                     "educational", "science", "nature", "animals", "pets", "travel", "cooking", "how-to",
                                     "home improvement", "house/garden", "health", "self improvement", "religious",
                                     "music", "variety", "interview", "history", "biography", "outdoors", "exercise", "fitness"],
                      "title_pattern": "", "has_episode": True},
            "templates": {
                "title": "{title}",
                "sub_title": SE_SUBTITLE,
                "desc": "{desc}[ (First aired {original_air_date|date:%b %d, %Y})]",
                "icon": "",
            },
            "options": dict(ALL_ON),
            "extra_category": "Series",
        },
        {
            "id": "other", "name": "Other",
            # Paid programming: these categories send a listing here before any other type.
            "rules": {"categories": AD_CATEGORIES},
            "templates": {"title": "{title}", "sub_title": "{sub_title}", "desc": "{desc}", "icon": ""},
            "options": dict(ALL_ON),
            "extra_category": "",
        },
    ],
}

# The rules each type uses (anything else a saved format holds is dropped). The sports types are
# sorted among themselves by sportsort.py: Games' title pattern makes a listing sport, Events,
# Classics and Sports Shows have words; only Games and Events have a highlights length; Classics
# can be switched off and has its age in seasons; the replays types have no rules (the Repeat
# flag decides). Other's categories are
# paid programming. Every other type, built-in or added, has categories, a title pattern and
# "has episode information".
_SPORTS_RULES = {
    GAMES: ("categories", "title_pattern", "short_minutes"),
    EVENTS: ("categories", "words", "short_minutes"),
    GAME_REPLAYS: (),
    EVENT_REPLAYS: (),
    CLASSICS: ("categories", "words", "enabled", "seasons"),
    SHOWS: ("categories", "words"),
    "other": ("categories",),
}
_RULES = ("categories", "title_pattern", "has_episode")
_RULE_DEFAULTS = {"categories": [], "title_pattern": "", "has_episode": False, "words": [], "enabled": True,
                  "seasons": sportsort.CLASSIC_SEASONS}
# The replays types, saved formats from before them start as a copy of these.
_REPLAYS_FROM = {GAME_REPLAYS: GAMES, EVENT_REPLAYS: EVENTS}


def rule_keys(type_id: str) -> tuple[str, ...]:
    return _SPORTS_RULES.get(type_id, _RULES)

# The template variables, grouped as the Formats page lists them. The artwork ones are URLs, so
# they're only for the Artwork URL: players show the title, subtitle and description as text.
VARIABLE_GROUPS: list[tuple[str, dict[str, str]]] = [
    ("The listing", {
        "title": "Title", "sub_title": "Episode title / subtitle", "desc": "Description",
        "category": "First category", "categories": "All categories, comma separated",
        "type": "Content type name, e.g. Movies", "age_rating": "Age rating, e.g. TV-14 or PG-13",
        "star_rating": "The sources' star rating", "tmdb_rating": "TMDB score out of 10, e.g. 8.4",
    }),
    ("Episode and dates", {
        "season": "Season number", "episode": "Episode number",
        "season_episode": "S01E05 (or E05 / S01); empty for daily shows numbered by date. {se} for short",
        "year": "Year (a film's release year)", "original_air_date": "First air date (YYYY-MM-DD; use |date)",
    }),
    ("Flags", {
        "new": "“New” when new", "live": "“Live” when live", "premiere": "“Premiere” when a premiere",
        "repeat": "“Repeat” when previously shown",
    }),
    ("Time", {
        "start": "Start time (use |time or |date)", "stop": "End time", "duration": "Length in minutes",
    }),
    ("Sports", {
        "sport": "The sport, e.g. Football, Soccer, Tennis (Soccer or Football per Format settings)",
        "league": "League code, e.g. nba", "league_name": "League name, e.g. NBA",
        "league_title": "The league as a game's title: NFL Football, College Football, 2026 FIFA World Cup. Change a league's, or leave out its sport, on the Rules page (League and teams identified)",
        "away_team": "Away team", "home_team": "Home team",
        "matchup": "Both teams, as Format settings says: by default as the listing writes them (“Lakers at Celtics”, “Arsenal v Chelsea”)",
        "matchup_ranked": "{matchup} with college poll ranks: “#7 Wake Forest vs. #6 Miami” (as Format settings has them; the same as {matchup} when neither team is ranked)",
        "away_team_ranked": "Away team with its rank: “#7 Wake Forest”, or just the name when unranked",
        "home_team_ranked": "Home team with its rank: “#6 Miami”, or just the name when unranked",
        "away_rank": "Away team's college poll rank: “7” (empty when unranked). Football: the Playoff rankings when out, else AP; basketball: AP",
        "home_rank": "Home team's college poll rank: “6” (empty when unranked)",
        "left_rank": "Rank of the team on the artwork's left, the one {matchup} names first: for badges, #{left_rank}@tl",
        "right_rank": "Rank of the team on the artwork's right, the one {matchup} names second: #{right_rank}@tr",
        "event_note": "What the game is: “Sun Belt Championship”, “World Series, Game 7”, “2nd Test” (from the listing or ESPN, as set on the Rules page)",
        "broadcast_note": "Which broadcast it is: “Prime Vision Alt Cast”, “SkyCast”, “Spanish” (from the listing)",
        "played": "When the game was played: “Nov 4, 2001”, or “2001” (empty when only the showing's own day is known)",
    }),
    ("Artwork (Artwork URL only)", {
        "icon": "Artwork from the sources (or TMDB's, as set in Settings › TMDB)",
        "poster": "TMDB poster (portrait)", "backdrop": "TMDB backdrop (landscape)",
        "still": "TMDB picture from the episode (landscape)",
        "thumb_path": "game-thumbs path: “league/team/team”, the teams in the order {matchup} names them (game-thumbs puts the first on the left), checked with game-thumbs (the right team, else the teams' own league), or just the league when the teams aren't known (Games, Events, Classics)",
    }),
]
VARIABLES: dict[str, str] = {k: v for _, group in VARIABLE_GROUPS for k, v in group.items()}
ART_VARS = frozenset(VARIABLE_GROUPS[-1][1])
ALIASES = {"se": "season_episode"}  # short names that work too
KNOWN_VARS = set(VARIABLES) | set(ALIASES)
# Variables renamed since: saved templates get the new name.
RENAMED = {"rating": "age_rating", "team1": "away_team", "team2": "home_team",
           "league_sport": "league_title"}
_RENAMED_RE = re.compile(r"(?<=[{|])(" + "|".join(RENAMED) + r")(?=[}|])")
# Filters since removed: |nosponsor (the Rules page's sponsor rule covers all sports text now).
_GONE_FILTERS = re.compile(r"\s*\|\s*nosponsor\s*(?=[}|])")


def rename_vars(template: str) -> str:
    """'{team1|url}' -> '{away_team|url}', '{rating}' -> '{age_rating}', '{desc|nosponsor}' -> '{desc}'."""
    return _RENAMED_RE.sub(lambda m: RENAMED[m.group(1)], _GONE_FILTERS.sub("", template or ""))
TEMPLATE_FIELDS = ("title", "sub_title", "desc", "icon")
_ABSOLUTE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.I)


# ------------------------------------------------------------------ config


def _split_flags(options: dict) -> dict:
    """Saved options with the one old flags option get its value for each flag's own option."""
    options = dict(options)
    old = options.pop("include_flags", None)
    if old is not None:
        for key in FLAG_OPTIONS.values():
            options.setdefault(key, old)
    return options


def normalize_formats(stored: dict | None) -> dict:
    """Stored formats merged over the defaults, so new defaults appear after upgrades."""
    result = copy.deepcopy(DEFAULT_FORMATS)
    if not stored or not isinstance(stored.get("types"), list):
        return result
    defaults = {t["id"]: t for t in result["types"]}
    types = []
    for t in stored["types"]:
        base = copy.deepcopy(defaults.get(t.get("id"), defaults["other"]))
        merged = {
            **base, **{k: v for k, v in t.items() if k not in ("rules", "templates", "options")},
            "rules": {**base["rules"], **(t.get("rules") or {})},
            "templates": {**base["templates"], **(t.get("templates") or {})},
            "options": {**base["options"], **_split_flags(t.get("options") or {})},
        }
        if merged["id"] in SPORTS_TYPES:
            merged["name"] = base["name"]  # theirs are fixed: the help and reasons go by them
        if merged["templates"].get("icon") == OLD_THUMB_ICON and base["templates"].get("icon") == THUMB_ICON:
            merged["templates"]["icon"] = THUMB_ICON
        if merged["templates"].get("sub_title") == OLD_SE_SUBTITLE:
            merged["templates"]["sub_title"] = SE_SUBTITLE
        merged["templates"] = {k: rename_vars(v) for k, v in merged["templates"].items()}
        if merged["id"] in ART_TYPES:
            # Saved before the URL builder: the default template becomes the builder's default
            # setup; a template of the user's own stays theirs.
            if "art" not in t:
                merged["art"] = artwork.default_art() if merged["templates"].get("icon") == THUMB_ICON else None
            merged["art"] = artwork.normalize(merged["art"])
            # Saved before the switch: off when it had neither a setup nor a template.
            on = t["thumbs"] if "thumbs" in t else merged["art"] or merged["templates"].get("icon", "").strip()
            merged["thumbs"] = bool(on)
            if art := merged["art"]:
                for k in artwork.PART_KEYS:
                    art[k] = rename_vars(art[k])
                if isinstance(art["params"].get("badge"), str):
                    art["params"]["badge"] = rename_vars(art["params"]["badge"])
        else:
            merged.pop("art", None)
            merged.pop("thumbs", None)
        rules = merged["rules"]
        merged["rules"] = {k: rules.get(k, copy.deepcopy(_RULE_DEFAULTS.get(k))) for k in rule_keys(merged["id"])}
        if "words" in merged["rules"] and not isinstance(merged["rules"]["words"], list):
            merged["rules"]["words"] = []
        if merged["id"] == SHOWS and "words" in (t.get("rules") or {}):
            merged["rules"]["words"] = sportsort.with_new_words(merged["rules"]["words"])
        if merged["id"] == CLASSICS:
            on, seasons = sportsort.classic_rules(merged["rules"])
            merged["rules"].update({"enabled": on, "seasons": seasons})
        if "short_minutes" in base["rules"]:  # Games and Events: highlights are this short or shorter
            try:
                merged["rules"]["short_minutes"] = max(0, int(merged["rules"]["short_minutes"]))
            except (TypeError, ValueError):
                merged["rules"]["short_minutes"] = base["rules"]["short_minutes"]
        types.append(merged)
    ids = {t["id"] for t in types}
    for d in result["types"]:
        if d["id"] not in ids and (src := _REPLAYS_FROM.get(d["id"])) in ids:
            # New replays types start as a copy of the user's Games or Events: templates, artwork
            # and options (rules aren't theirs: the Repeat flag decides).
            copy_of = copy.deepcopy(next(t for t in types if t["id"] == src))
            d = {**copy_of, "id": d["id"], "name": d["name"], "rules": {}}
        if d["id"] not in ids:
            sports_at = [i for i, t in enumerate(types) if t["id"] in SPORTS_TYPES]
            if d["id"] in SPORTS_TYPES and sports_at:
                types.insert(sports_at[-1] + 1, d)
            else:
                types.insert(len(types) - 1 if types and types[-1]["id"] == "other" else len(types), d)
            ids.add(d["id"])
    # The sports types are one block where the first of them stands: a sports listing is sorted
    # among them, so their order among themselves means nothing.
    at = next((i for i, t in enumerate(types) if t["id"] in SPORTS_TYPES), None)
    if at is not None:
        block = sorted((t for t in types if t["id"] in SPORTS_TYPES), key=lambda t: SPORTS_TYPES.index(t["id"]))
        rest = [t for t in types if t["id"] not in SPORTS_TYPES]
        types = rest[:at] + block + rest[at:]
    other = [t for t in types if t["id"] == "other"]
    result["types"] = [t for t in types if t["id"] != "other"] + (other or [defaults["other"]])
    return result


def uses_thumbs(t: dict) -> bool:
    """Whether the type makes its own artwork. Only the types with game-thumbs artwork can turn it off."""
    return t.get("thumbs", True)


def checks_thumbs(t: dict) -> bool:
    """Whether the type's artwork goes by {thumb_path}, so by asking game-thumbs about its teams."""
    if t.get("id") not in ART_TYPES or not uses_thumbs(t) or not t["options"].get("include_icon"):
        return False
    art = t.get("art")
    return bool(art.get("auto") if art else "thumb_path" in (t["templates"].get("icon") or ""))


def format_problems(formats: dict) -> list[dict]:
    """Every problem in the formats, with the type it's in: `type_id`, `type`, `field` (None for
    the type itself) and `message`; `text` is the one-line form, "Games › artwork: …"."""
    problems = []
    seen = set()

    def add(t: dict, field: str | None, message: str) -> None:
        name = t.get("name") or t.get("id") or "A type"
        text = f"{name} › {field}: {message}" if field else f"{name}: {message}"
        problems.append({"type_id": t.get("id"), "type": name, "field": field, "message": message, "text": text})

    for t in formats.get("types", []):
        if not t.get("id") or t["id"] in seen:
            add(t, None, "missing or duplicate id")
        seen.add(t.get("id"))
        thumbs_on = uses_thumbs(t)  # off: its artwork setup is kept, but not used
        for f in TEMPLATE_FIELDS:
            if f == "icon" and not thumbs_on:
                continue
            # Artwork variables are URLs: only the Artwork URL can use them.
            known = KNOWN_VARS if f == "icon" else KNOWN_VARS - ART_VARS
            for p in validate(t.get("templates", {}).get(f, ""), known):
                for v in ART_VARS:
                    if p == f"Unknown variable {{{v}}}":
                        p = f"{{{v}}} is artwork, for the Artwork URL only"
                add(t, f.replace("_", " "), p)
        for p in artwork.problems(t.get("art") if thumbs_on else None, KNOWN_VARS - ART_VARS):
            add(t, "artwork", p)
        pat = (t.get("rules") or {}).get("title_pattern")
        if pat:
            try:
                re.compile(pat)
            except re.error as exc:
                add(t, "title pattern", str(exc))
    return problems


def validate_formats(formats: dict) -> list[str]:
    return [p["text"] for p in format_problems(formats)]


# ------------------------------------------------------------------ classify + format


_LOOSE_ENDS = re.compile(r"^[\s·•|:,;–—-]+|[\s·•|:,;–—-]+$")


def _tidy(text: str | None) -> str | None:
    """Drop separators left dangling by an empty value: 'S01E08 · ' -> 'S01E08'."""
    return _LOOSE_ENDS.sub("", text) if text else text


class Formatter:
    """Compiled formats, reused for every programme in a build."""

    def __init__(self, formats: dict, tz_name: str = "UTC", art_base_url: str = "", new_film_years: int = 1,
                 matchup_style: str = "listing", rank_style: str = "hash", sport_naming: str = "viewer", event_note_source: str = "listing",
                 drop_sponsors: bool = True, sponsor_lines: list[str] | None = None, live_replaces_new: bool = True,
                 own_team_names: str = "", premiere_replaces_new: bool = True, league_names: list | str | None = None):
        from zoneinfo import ZoneInfo

        try:
            tz = ZoneInfo(tz_name or "UTC")
        except Exception:  # noqa: BLE001 - bad tz name falls back to UTC
            tz = ZoneInfo("UTC")
        # Sponsors come out of {event_note} and the sports types' text, unless the Rules page keeps them.
        self.sponsors = notetext.Sponsors(sponsor_lines) if drop_sponsors else None
        self.ctx = RenderContext(tz=tz)
        self.art_base = (art_base_url or "").rstrip("/")
        self.live_replaces_new = live_replaces_new  # a live listing shows only Live, not New too
        self.premiere_replaces_new = premiere_replaces_new  # and a premiere only Premiere
        self.team_names = TeamNames(own_team_names)  # for |fullteams
        self.league_names = LeagueNames(league_names)  # for {league_name} and {league_title}
        try:
            self.new_film_years = max(0, int(new_film_years))
        except (TypeError, ValueError):
            self.new_film_years = 1
        self.matchup_style = matchup_style if matchup_style in MATCHUP_STYLES else "listing"
        self.rank_style = rank_style if rank_style in RANK_STYLES else "hash"
        self.sport_naming = sport_naming if sport_naming in SPORT_NAMINGS else "viewer"
        self.event_note_source = event_note_source if event_note_source in NOTE_SOURCES else "listing"
        # Every template and artwork setup as text, for uses().
        self._all_templates = json.dumps([[t.get("templates"), t.get("art")] for t in formats["types"]])
        self.types = []
        for t in formats["types"]:
            rules = t.get("rules") or {}
            cats = {c.strip().lower() for c in rules.get("categories") or [] if c.strip()}
            pat = rules.get("title_pattern") or ""
            self.types.append({
                **t,
                "_cats": cats,
                "_pat": re.compile(pat, re.I) if pat else None,
                "_tpl": {f: parse(t["templates"].get(f, "") if f != "icon" or uses_thumbs(t) else "") for f in TEMPLATE_FIELDS},
            })
        self.by_id = {t["id"]: t for t in self.types}
        self.sorter = SportsSorter(self.by_id, tz)

    def uses(self, variable: str) -> bool:
        """Whether any format's templates (or artwork setup) use `variable`."""
        return re.search(r"[{|]" + re.escape(variable) + r"[}|]", self._all_templates) is not None

    def classify(self, d: dict, start: int | None = None, stop: int | None = None) -> dict:
        return self.classify_why(d, start, stop)[0]

    def _sports(self, d: dict, start: int | None, stop: int | None) -> tuple[dict, str]:
        tid, why = self.sorter.sort(d, start, stop)
        return (self.by_id.get(tid) or self.by_id[GAMES]), why

    def is_ad(self, d: dict) -> bool:
        """Whether a category puts the listing in Other before anything else (paid programming)."""
        other = self.by_id.get("other")
        return bool(other and not d.get("_sort_as") and other["_cats"] & {c.lower() for c in d.get("categories") or []})

    def classify_why(self, d: dict, start: int | None = None, stop: int | None = None) -> tuple[dict, str]:
        """The content type for a programme, and why (shown on the Guide page)."""
        want = d.get("_sort_as")  # a fix (fixes.py)
        if want in (GAMES, EVENTS) and want in self.by_id:
            tid, why = self.sorter.sort(d, start, stop, want)
            return self.by_id.get(tid) or self.by_id[want], why
        if want in self.by_id:
            return self.by_id[want], "your fix"
        cats = {c.lower() for c in d.get("categories") or []}
        other = self.by_id.get("other")
        if other and cats & other["_cats"]:
            return other, f"category “{sorted(cats & other['_cats'])[0]}”: paid programming"
        has_sports = GAMES in self.by_id
        if has_sports and not self.sorter.is_sports(d, cats) and \
                is_game(d.get("title"), d.get("sub_title"), d.get("categories"), d.get("_league")):
            return self._sports(d, start, stop)  # "Boston Bruins vs. Florida Panthers", with no category to say it's sport
        for t in self.types:
            if t["id"] == "other":
                continue
            if t["id"] in SPORTS_TYPES:
                if has_sports and self.sorter.is_sports(d, cats):
                    return self._sports(d, start, stop)
                continue
            if t["_cats"] and cats & t["_cats"]:
                return t, f"category “{sorted(cats & t['_cats'])[0]}”"
            if t["_pat"] and d.get("title") and t["_pat"].search(d["title"]):
                return t, "title matches its pattern"
            if t["rules"].get("has_episode") and (d.get("episode") or d.get("season") or d.get("sub_title")):
                return t, "has episode information"
        return self.types[-1], "no other type matched"

    def variables(self, d: dict, t: dict, start: int, stop: int) -> dict:
        season, episode = d.get("season"), d.get("episode")
        skip = d.get("_skip") or ()
        if season and season >= 1000:
            se = ""  # daily shows numbered by date (season 2026, episode 1203) read better without it
        else:
            se = (f"S{season:02d}" if season else "") + (f"E{episode:02d}" if episode else "")
        cats = d.get("categories") or []
        values = {
            **{k: d.get(k) for k in ("title", "sub_title", "desc", "season", "episode", "year", "original_air_date",
                                     "star_rating", "icon")},
            "age_rating": d.get("rating"),
            "season_episode": se, "se": se, "categories": cats, "category": cats[0] if cats else None,
            "new": "New" if d.get("is_new") else None, "live": "Live" if d.get("is_live") else None,
            "premiere": "Premiere" if d.get("is_premiere") else None,
            "repeat": "Repeat" if d.get("previously_shown") else None,
            "start": start, "stop": stop,
            "duration": (stop - start) // 60 if stop and start else None, "type": t.get("name"),
        }
        tmdb = d.get("_tmdb") or {}
        values.update({"poster": tmdb.get("poster"), "backdrop": tmdb.get("backdrop"), "still": tmdb.get("still"),
                       "tmdb_rating": tmdb.get("rating")})
        if t["id"] in SPORTS_TYPES or t.get("_cats", set()) & {"sports", "sport"}:
            info = parse_sports(d.get("title"), d.get("sub_title"), cats, d.get("_league"))
            listed = (info.away_team, info.home_team)
            info = espn.with_school_names(info)  # "Texas-San Antonio" -> "UTSA"
            league_name, league_title = self.league_names.of(info, self.sport_naming)
            values["_read"] = {  # for the listing's history
                "league": league_title or league_name,
                "name": LeagueNames.called(info),  # as the Rules page's League names takes it
                "own": league_name != info.league_name,  # the user's name for it
                "plain": bool(league_name and league_title == league_name and info.sport_to_add(self.sport_naming)),
                "how": "added" if info.league_added else "teams" if info.league_from_teams else
                       "show" if info.league_from_show else None,
                "away": info.away_team, "home": info.home_team,
                "fight": info.league in _COMBAT or None,  # competitors, not teams
                "renamed": [n for n, now in zip(listed, (info.away_team, info.home_team)) if n != now],
            }
            values.update(info.as_vars(self.matchup_style, self.sport_naming))
            values.update(league_name=league_name, league_title=league_title)
            values.update(self.rank_vars(info, d.get("_ranks") or {}))
            # |fullteams, through the render context (_ctx): not a variable.
            values["_fullteams"] = self.team_names.replacer(info.home_team, info.away_team, info.league, info.sport)
            espn_note = notetext.clean(d.get("_espn_note"))  # ESPN's, kept by the build
            # The listing's, or the one the same game's listings on other channels give (share_notes).
            own_note = self.listing_note(d, info)
            listing_note = own_note or notetext.clean(d.get("_shared_note"))
            note = (espn_note or listing_note) if self.event_note_source == "espn" else (listing_note or espn_note)
            whole = note
            note = self.this_years(note, start)
            values["event_note"] = self.sponsors.note(note) if self.sponsors and "sponsors" not in skip else note
            by = "espn" if whole and whole == espn_note else "listing" if own_note else "shared"
            was = d.get("_espn_note") if by == "espn" else whole
            values["_note"] = {"note": note, "was": was if was != note else None, "by": by}
            if t["id"] == SHOWS:  # "Bills vs. Patriots Postgame" is a show about a game, not the game
                values.update({k: None for k in ("home_team", "away_team", "matchup", *RANK_VARS)})
                values["_read"].update(away=None, home=None, renamed=None)
            else:
                # The teams in the order {matchup} names them: game-thumbs puts the first on the left.
                first, second = values.get("away_team"), values.get("home_team")
                if info.home_named_first(self.matchup_style, self.sport_naming):
                    first, second = second, first
                values["thumb_path"] = thumbs.art_path(values.get("league"), first, second)
            values["played"] = sportsort.played_text(d, start, self.ctx.tz)
        return values

    @staticmethod
    def listing_note(d: dict, info) -> str | None:
        """What the game is, as the listing says ({event_note} before ESPN's): around its matchup,
        else for a game the description's first sentence ("Last 16."), else a title over the teams
        ("2026 MLS Cup"). Not a title when the league isn't known: the guide shows that title as
        it is already."""
        note = info.event_note
        if not note and info.home_team:
            note = desc_note(d.get("desc"))
        if not note and info.title_note and info.league_title_name():
            note = info.title_note
        return notetext.clean(note)

    def share_notes(self, listings: list[tuple[dict, int]], eligible: list[bool],
                    lenders: dict[int, set[int]] | None = None) -> dict[int, str]:
        """Eligible games (data, start) whose listing doesn't say what the game is, when another
        listing of the same game (its league and teams, starting within 15 minutes) does: index ->
        that note. An alternate broadcast's listing often doesn't ("Command Center: Indiana at
        BYU" beside ESPN's "CFP First Round: Indiana at BYU"); the main broadcast's note comes
        first, so a channel's own words are never replaced."""
        def team(name: str) -> str:
            return re.sub(r"[^a-z0-9]+", "", name.lower())

        games: dict[tuple, list[tuple[int, int, str | None, bool]]] = defaultdict(list)
        for i, ((d, start), ok) in enumerate(zip(listings, eligible)):
            if not ok:
                continue
            info = espn.with_school_names(parse_sports(d.get("title"), d.get("sub_title"), d.get("categories"),
                                                       d.get("_league")))
            if info.home_team and info.away_team:
                key = (info.league or "", frozenset((team(info.home_team), team(info.away_team))))
                games[key].append((i, start, self.listing_note(d, info), bool(info.broadcast_note)))
        out = {}
        for same in games.values():
            for i, start, note, _ in same:
                near = [(alt, n, j) for j, s, n, alt in same if j != i and n and abs(s - start) <= SAME_GAME_WITHIN]
                if not note and near:
                    _, out[i], lender = min(near, key=lambda x: x[0])  # the main broadcast's, else the first
                    if lenders is not None:
                        lenders[i] = {lender}
        return out

    def rank_vars(self, info, ranks: dict) -> dict:
        """{away_rank}, {home_rank}, {left_rank} and {right_rank} (as the artwork shows the teams,
        in {matchup}'s order), the ranked names and {matchup_ranked}, from the build's `_ranks`
        (sportsdata/ranks.py)."""
        def named(name: str | None, rank) -> str | None:
            if not (name and rank):
                return name
            return f"#{rank} {name}" if self.rank_style == "hash" else f"No. {rank} {name}"

        a, h = ranks.get("away"), ranks.get("home")
        ranked = replace(info, away_team=named(info.away_team, a), home_team=named(info.home_team, h))
        left, right = (h, a) if info.home_named_first(self.matchup_style, self.sport_naming) else (a, h)
        return {
            "away_rank": str(a) if a else None, "home_rank": str(h) if h else None,
            "left_rank": str(left) if left else None, "right_rank": str(right) if right else None,
            "away_team_ranked": named(info.away_team, a), "home_team_ranked": named(info.home_team, h),
            "matchup_ranked": ranked.matchup(self.matchup_style, self.sport_naming),
        }

    def this_years(self, note: str | None, start: int | None) -> str | None:
        """The note without its year when that's the year it airs: "2026 MLS Cup" -> "MLS Cup" in
        2026; a classic's "2001 World Series, Game 7" keeps it."""
        if not note or not start:
            return note
        year = str(datetime.fromtimestamp(start, self.ctx.tz).year)
        m = re.match(rf"{year}(?:[/-]\d\d)?\s+(?=\S)", note)
        return note[m.end():] if m else note

    def old_film(self, d: dict, start: int) -> bool:
        """Whether a film is too old to call its showing a premiere. Sources mark a film's first
        showing on a channel as one (TNT's first "Remember the Titans", from 2000); only a film
        released within `new_film_years` of the showing's year keeps it. No year: it keeps it."""
        year = d.get("year") or (d.get("original_air_date") or "")[:4]
        try:
            year = int(year)
        except (TypeError, ValueError):
            return False
        shown = datetime.fromtimestamp(start, self.ctx.tz).year
        return year < shown - self.new_film_years

    def art_link(self, t: dict, values: dict) -> str | None:
        """The game-thumbs URL a type's URL builder makes for this listing (None without one)."""
        art = t.get("art") if uses_thumbs(t) else None
        path = artwork.build(art, values, self._ctx(values)) if art else None
        return self.art_url(path) if path else None

    def _ctx(self, values: dict) -> RenderContext:
        """The render context for one listing: |fullteams knows its teams."""
        teams = values.get("_fullteams")
        return replace(self.ctx, fullteams=teams) if teams else self.ctx

    def art_url(self, value: str) -> str | None:
        """Relative art paths get the game-thumbs base URL; without one they are unusable."""
        if not value:
            return None
        stripped = value.lstrip("/")
        if _ABSOLUTE.match(stripped):
            return stripped
        if not self.art_base:
            return None
        return f"{self.art_base}/{stripped}"

    def _record_text(self, steps: list, t: dict, values: dict, ctx: RenderContext, d: dict, out: dict) -> None:
        """The steps that wrote `out`'s title, subtitle and description: what was read from the
        listing, the templates, then the sponsors taken out (rendered again with them in)."""
        if read := values.get("_read"):
            history.record(steps, "read_game", force=bool(read["league"] or read["home"]), **read)
        note = values.get("_note") or {}
        if note.get("note") and any(re.search(r"[{|]event_note[}|]", t["templates"].get(f) or "") for f in TEMPLATE_FIELDS):
            history.record(steps, "event_note", force=True, **note,
                           **({"from": d.get("_shared_from")} if note["by"] == "shared" else {}))
        written = out
        if self.sponsors and t["id"] in SPORTS_TYPES and "sponsors" not in (d.get("_skip") or ()):
            whole = {**values, "event_note": note.get("note")}
            written = {
                "title": _tidy(render(t["_tpl"]["title"], whole, ctx)) or d.get("title") or "To Be Announced",
                "sub_title": _tidy(render(t["_tpl"]["sub_title"], whole, ctx)) or None,
                "desc": render(t["_tpl"]["desc"], whole, ctx) or None,
            }
        text = ("title", "sub_title", "desc")
        history.record(steps, "template", {f: d.get(f) for f in text}, {f: written.get(f) for f in text})
        history.record(steps, "sponsors", {f: written.get(f) for f in text}, {f: out.get(f) for f in text})

    def _record_art(self, steps: list, t: dict, values: dict, d: dict, icon: str | None) -> None:
        """The step that chose the picture, with the names game-thumbs was asked for."""
        path = values.get("thumb_path")
        thumb = bool(self.art_base and values.get("league") and checks_thumbs(t))
        shown = "none" if not icon else "source" if icon == d.get("icon") else "own"
        if thumb and path and icon and f"/{path}/" in icon:
            shown = "matchup" if "/" in path else "league"
        teams = [values.get("away_team"), values.get("home_team")]
        history.record(
            steps, "art", {"icon": d.get("icon")}, {"icon": icon}, force=thumb, teams=[x for x in teams if x],
            fight=(values.get("_read") or {}).get("fight"),
            tried=thumbs.tried(values.get("league"), *teams) if thumb else None, **{"as": shown})

    def format(self, d: dict, start: int, stop: int, steps: list | None = None) -> dict:
        """The XMLTV-ready programme: rendered fields plus whatever the type's options keep.
        `steps`: a list to note each change in, for the listing's history."""
        noted = steps if steps is not None else []  # nobody reads it: only the cheap steps are made
        t, why = self.classify_why(d, start, stop)
        values = self.variables(d, t, start, stop)
        opts = t["options"]
        out = dict(d)
        ctx = self._ctx(values)
        # Sponsors out of a sports listing's text, whatever made it: not other listings, where a
        # brand can be a name ("Jimmy Kimmel Live!").
        skip = d.get("_skip") or ()  # rules a fix keeps off this listing (fixes.py)
        plain = self.sponsors.text if self.sponsors and t["id"] in SPORTS_TYPES and "sponsors" not in skip else (lambda x: x)
        out["title"] = _tidy(plain(render(t["_tpl"]["title"], values, ctx))) or d.get("title") or "To Be Announced"
        out["sub_title"] = _tidy(plain(render(t["_tpl"]["sub_title"], values, ctx))) or None
        out["desc"] = plain(render(t["_tpl"]["desc"], values, ctx)) or None
        if steps is not None:
            self._record_text(steps, t, values, ctx, d, out)

        icon = None
        if opts.get("include_icon"):
            if not uses_thumbs(t):
                pass  # the source's, below
            elif t.get("art"):
                icon = self.art_link(t, values)
            else:
                icon = self.art_url(render(t["_tpl"]["icon"], values, ctx))
            if not icon and opts.get("icon_fallback"):
                icon = d.get("icon")
        out["icon"] = icon
        if steps is not None:
            self._record_art(steps, t, values, d, icon)

        hidden: list[str] = []
        if not opts.get("include_episode_num"):
            hidden += ["season", "episode", "part", "onscreen", "xmltv_ns", "dd_progid"]
        if not opts.get("include_original_air_date"):
            hidden += ["original_air_date", "year"]
        cats = list(d.get("categories") or []) if opts.get("include_categories") else []
        extra = (t.get("extra_category") or "").strip()
        if extra and extra.lower() not in {c.lower() for c in cats}:
            cats.insert(0, extra)
        out["categories"] = cats
        history.record(noted, "format_category", {"categories": d.get("categories")}, {"categories": cats})
        if not opts.get("include_categories"):
            hidden.append("keywords")
        hidden += [flag for flag, key in FLAG_OPTIONS.items() if not opts.get(key)]
        if not opts.get("include_previously_shown"):
            hidden += ["previously_shown", "previously_shown_date"]
        if not opts.get("include_credits"):
            hidden.append("credits")
        if not opts.get("include_rating"):
            hidden += ["rating", "rating_system", "star_rating"]
        history.hide(noted, out, hidden)
        for k in hidden:
            out.pop(k, None)

        def drop(flag: str, rule: str, **details) -> None:
            history.record(noted, rule, {flag: out.pop(flag, None)}, {}, **details)

        if self.live_replaces_new and out.get("is_live") and "live_replaces_new" not in skip:
            drop("is_new", "live_replaces_new")  # live already means new
        if t["id"] == "movie" and out.get("is_premiere") and "old_film" not in skip and self.old_film(d, start):
            drop("is_premiere", "old_film", year=d.get("year") or (d.get("original_air_date") or "")[:4])
        # After the old-film check: a premiere that isn't kept doesn't take New with it.
        if self.premiere_replaces_new and out.get("is_premiere") and "premiere_replaces_new" not in skip:
            drop("is_new", "premiere_replaces_new")  # a premiere is new already
        out["_type"] = t["id"]
        out["_why"] = why
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
