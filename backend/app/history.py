"""How each listing was made: the steps from the merged sources to the guide, for the Guide page.

The build records a step whenever a rule changes a listing (`record`): the rule, each field's value
before and after, and what the rule went by. The steps are kept with the listing (`_steps`) and put
into words only when somebody opens it (`History`), so wording can change without a new build.

`RULES` describes every rule once. `replay` runs a listing's steps over its merged data and must end
at what the guide says: the tests check it, so a change nobody recorded doesn't go unnoticed.

A stored step: {"r": rule, "c": {field: [before, after]}, "x": {details}, "h": [fields left out]}.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Rule:
    name: str
    about: str  # what it does, in general; the step's own sentence when there's nothing to add
    setting: str | None = None  # a key of SETTINGS; None: always on


# Where a rule is changed: its label, and the page.
SETTINGS = {
    "merging": ("Settings › Merging", "/settings#merging"),
    "tmdb": ("Settings › TMDB", "/settings#tmdb"),
    "formats": ("Formats", "/formats"),
    "other": ("Formats › Other", "/formats#other"),
    "sources": ("Sources", "/sources"),
    "fixes": ("Your fixes", "/rules#fixes"),
    "rules": ("Change this rule", "/rules"),  # on the Rules page itself, at the rule
}

RULES: dict[str, Rule] = {
    # ---- merging
    "merged": Rule("Merged from the sources", "The channel's sources are combined, best first.", "merging"),
    "desc_tags": Rule("Description tidied", "Genres and dates at the end of a description move to their own fields."),
    "desc_matchup": Rule("Matchup found in the description",
                         "Teams run into the start of a description become the subtitle."),
    "left_out": Rule("Source left out", "A source whose schedule doesn't match the others isn't used for the channel."),
    "stale": Rule("Outdated source not used", "A source that hasn't updated lately waits while a fresher one has the channel.",
                  "sources"),
    "tba_sources": Rule("Teams taken from another source", "The best source says TBA; another names the teams."),
    "same_event": Rule("Teams taken from another channel", "The same one-off event is on another channel, with its teams.",
                       "rules"),
    "fixed": Rule("Your fix", "A fix you made for this show, from a listing in the Guide.", "fixes"),
    # ---- ESPN
    "college_league": Rule("College league added by ESPN", "The listing doesn't name its league; ESPN has the two teams' game.",
                           "rules"),
    "espn_teams": Rule("Teams filled in by ESPN", "Exactly one game fits the listing's league, time and network.", "rules"),
    "espn_encore": Rule("Teams filled in from an earlier airing",
                        "The channel aired the same game earlier, with its teams known.", "rules"),
    "espn_live": Rule("Marked Live by ESPN: starting now", "ESPN has the game on at the listing's time.", "rules"),
    "espn_replay": Rule("Marked Repeat by ESPN", "ESPN doesn't have the game on at the listing's time.", "rules"),
    "espn_joined": Rule("Marked Live by ESPN: already under way",
                        "ESPN has the game in progress and the source calls the listing New.", "rules"),
    "live_title": Rule("Marked Live by its title", "A sports title that starts with “Live” is live.", "rules"),
    # ---- guessed categories
    "guess_slot": Rule("Category from another source", "Another source has categories for the same time slot."),
    "guess_title": Rule("Category from the same title", "The same title has these categories elsewhere in the guide."),
    "guess_known": Rule("Category of a well-known show", "The show is on the list of well-known shows.", "rules"),
    "guess_sports_channel": Rule("Counted as sport: a sports channel", "Nearly everything else on this channel is sport."),
    "guess_news_channel": Rule("Counted as news: a news channel", "The channel's name says it shows news, and the listing has no category."),
    "guess_sports_title": Rule("Counted as sport by its title", "The title has a sports word, such as “pregame”."),
    "guess_news_title": Rule("Counted as news by its title", "The title has a news word, such as “eyewitness”."),
    "guess_ad": Rule("Paid programming", "Another airing of this title is paid programming.", "other"),
    # ---- TMDB
    "tmdb_split": Rule("Title split into show and episode", "The title held both the show and the episode.", "tmdb"),
    "tmdb_fill": Rule("Details from TMDB", "TMDB fills in what the sources left empty.", "tmdb"),
    # ---- flags and dates
    "previous_showing": Rule("Earlier showing's date ignored", "The date given is only an earlier showing's, not when the game was played.", "rules"),
    "repeat_date": Rule("Repeat's own date not used", "The date given is the day of this repeat, not when it first aired.", "rules"),
    "placeholder_repeat": Rule("Repeat removed: nothing to repeat", "“To Be Announced” and paid programming aren't repeats.", "rules"),
    "timed_news": Rule("Marked Live: a newscast at its own time", "“News at 6PM” is live when it's on at 6 PM.", "rules"),
    "same_episode": Rule("Details from another airing", "Another airing of the same episode has more details.", "rules"),
    "aired_live": Rule("New removed: it aired live earlier", "A later airing of a live show isn't new.", "rules"),
    "desc_dated": Rule("Marked Repeat by its description", "The description starts by saying when the episode is from.", "rules"),
    "first_aired": Rule("Marked Repeat by its date", "The episode first aired before this day.", "rules"),
    "live_news": Rule("Marked Live: a new newscast", "News marked New is live, except taped shows such as Dateline.", "rules"),
    "simulcast": Rule("New or Live copied from another channel", "The same broadcast is on another channel, which marks it.", "rules"),
    "dated_game": Rule("Marked Repeat by the event's date", "The source dates the event before this day.", "rules"),
    "aired_earlier": Rule("Marked Repeat: the game aired earlier", "The same teams were on not long before.", "rules"),
    "classic": Rule("Marked Repeat: a classic", "A game from past seasons, or with a category for replays, is a repeat.", "rules"),
    "ranks": Rule("Rankings looked up", "ESPN has a poll ranking for at least one of the teams.", "rules"),
    # ---- formatting
    "sorted": Rule("Content type chosen", "The type decides which format is used.", "formats"),
    "read_game": Rule("League and teams identified", "The league and teams are read from the listing's text.", "rules"),
    "event_note": Rule("Event note chosen", "What the game is, such as a round or a bowl.", "rules"),
    "template": Rule("Written with the format", "The type's templates write the title, subtitle and description.", "formats"),
    "sponsors": Rule("Sponsor names dropped", "Title sponsors come out of sports listings.", "rules"),
    "art": Rule("Artwork chosen", "The type's format picks the picture.", "formats"),
    "format_category": Rule("Categories set by the format", "The type's format can add a category.", "formats"),
    "hidden": Rule("Details hidden by the format", "The type's format has these switched off.", "formats"),
    "live_replaces_new": Rule("New removed: Live replaces New", "A listing marked Live isn't also marked New.", "rules"),
    "old_film": Rule("Premiere removed: an older film", "Only recent films keep a source's Premiere.", "rules"),
    "premiere_replaces_new": Rule("New removed: Premiere replaces New",
                                  "A listing marked Premiere isn't also marked New.", "rules"),
}

# What a listing's step is about, in a word or two: the page's left column.
LABELS = {
    "merged": "Source", "desc_tags": "Description", "desc_matchup": "Subtitle", "tba_sources": "Teams",
    "same_event": "Teams", "fixed": "Your fix", "college_league": "League", "espn_teams": "Teams", "espn_encore": "Teams",
    "espn_live": "Live", "espn_replay": "Replay", "espn_joined": "Live", "live_title": "Live",
    "guess_slot": "Category", "guess_title": "Category", "guess_known": "Category", "guess_sports_channel": "Category",
    "guess_news_channel": "Category", "guess_sports_title": "Category", "guess_news_title": "Category", "guess_ad": "Category",
    "tmdb_split": "Title", "tmdb_fill": "TMDB", "previous_showing": "Air date", "repeat_date": "Air date", "placeholder_repeat": "Repeat", "timed_news": "Live",
    "same_episode": "Episode details",
    "aired_live": "New", "desc_dated": "Repeat", "first_aired": "Repeat", "live_news": "Live", "simulcast": "New or Live",
    "dated_game": "Repeat", "aired_earlier": "Repeat", "classic": "Repeat", "ranks": "Rankings",
    "sorted": "Content type", "read_game": "League and teams", "event_note": "Event note", "template": "Format",
    "sponsors": "Sponsors", "art": "Artwork", "format_category": "Categories", "hidden": "Left out",
    "live_replaces_new": "New", "old_film": "Premiere", "premiere_replaces_new": "New",
    "left_out": "Source", "stale": "Source",
}

# Steps that always say the same: what it did, and why. Beside their label ("New", "Removed: …").
SAID = {
    "live_replaces_new": ("Removed: Live replaces New", ""),
    "premiere_replaces_new": ("Removed: Premiere replaces New", ""),
    "live_news": ("Added: it's a new newscast", ""),
    "timed_news": ("Added: it's on at the time in its title", "The source called it a repeat, or didn't say."),
    "placeholder_repeat": ("Removed: there's nothing to repeat", ""),
    "repeat_date": ("Changed: the date given was only the day of this repeat", ""),
    "live_title": ("Added: the title starts with “Live”", ""),
    "espn_joined": ("Added: the game is already under way", "ESPN has it in progress, and the source calls the listing New."),
    "desc_dated": ("Added: the description says when it's from", ""),
    "guess_title": ("Taken from the same title elsewhere in the guide", ""),
    "guess_known": ("Taken from the well-known shows list", ""),
    "guess_sports_channel": ("Sports, as it's on a sports channel", "Nearly everything else on this channel is sport."),
    "guess_news_channel": ("News, as it's on a news channel", "The listing has no category of its own."),
    "guess_sports_title": ("Sports, by a word in the title", ""),
    "guess_news_title": ("News, by a word in the title", ""),
    "guess_ad": ("Paid programming", "Another airing of this title is paid programming."),
    "tmdb_split": ("Split into show and episode", "The title held both."),
}

NOTES = {"left_out", "stale"}  # shown under "Also checked": they say what wasn't used
_FORMATTING = {"read_game", "event_note", "template", "sponsors", "art", "format_category", "hidden",
               "live_replaces_new", "old_film", "premiere_replaces_new"}


# ------------------------------------------------------------------ recording


def _value(v: Any) -> Any:
    """`v`, or None for anything that counts as empty in a listing."""
    return None if v is None or v is False or v in ("", [], {}) else v


def changes(before: dict, after: dict) -> dict[str, list]:
    """The guide's fields that differ: {field: [before, after]}. Not the build's own (`_…`)."""
    out = {}
    for f in {**before, **after}:
        if not f.startswith("_") and (b := _value(before.get(f))) != (a := _value(after.get(f))):
            out[f] = [b, a]
    return out


def record(steps: list, rule: str, before: dict | None = None, after: dict | None = None, *,
           force: bool = False, **details) -> None:
    """Add a step for what `rule` changed. Nothing changed: no step, unless `force`."""
    assert rule in RULES, rule
    changed = {} if before is after else changes(before or {}, after or {})
    if not changed and not force:
        return
    step: dict[str, Any] = {"r": rule}
    if changed:
        step["c"] = changed
    if details := {k: v for k, v in details.items() if v not in (None, "", [], {})}:
        step["x"] = details
    steps.append(step)


def hide(steps: list, listing: dict, fields: list[str]) -> None:
    """A step for the fields a format leaves out: their names only, as the values are in the listing."""
    if had := [f for f in fields if _value(listing.get(f)) is not None]:
        steps.append({"r": "hidden", "h": had})


def shown(step: dict) -> bool:
    """Whether a stored step is worth showing: not one that only leaves internal ids out."""
    return step.get("r") in RULES and not (step["r"] == "hidden" and set(step["h"]) <= QUIET)


def setting(rule: str, type_id: str | None = None) -> dict | None:
    """Where the rule is changed: {"label", "to"}, or None when it's always on. `type_id`: the
    listing's content type, which the Formats page then opens on."""
    found = SETTINGS.get(RULES[rule].setting or "")
    if not found:
        return None
    at = rule if found[1] == "/rules" else type_id if found[1] == "/formats" else None
    return {"label": found[0], "to": f"{found[1]}#{at}" if at else found[1]}


def replay(merged: dict, steps: list[dict]) -> dict:
    """The listing after `steps`, from its merged data. Raises ValueError where a step's "before"
    isn't what the steps ahead of it left: something changed without being recorded."""
    d = {k: v for k, v in merged.items() if not k.startswith("_") and _value(v) is not None}
    for step in steps:
        for f, (before, after) in (step.get("c") or {}).items():
            if _value(d.get(f)) != before:
                raise ValueError(f"{step['r']}: {f} was {d.get(f)!r}, not {before!r}")
            d.pop(f, None)
            if after is not None:
                d[f] = after
        for f in step.get("h") or []:
            d.pop(f, None)
    return d


# ------------------------------------------------------------------ in words


_FIELDS = {
    "title": "title", "sub_title": "subtitle", "desc": "description", "season": "season", "episode": "episode",
    "original_air_date": "air date", "year": "year", "icon": "picture", "rating": "rating",
    "star_rating": "star rating", "is_new": "New", "is_live": "Live", "is_premiere": "Premiere",
    "previously_shown": "Repeat", "credits": "cast", "part": "part", "keywords": "keywords",
    "country": "country", "language": "language",
}
# Said by another field already ("season", "rating"), or meaning nothing to a reader.
QUIET = {"rating_system", "xmltv_ns", "onscreen", "dd_progid", "previously_shown_date"}
_CONTEXT = 4  # words kept around a change in a long text
_LONG = 90


def _join(items: list[str]) -> str:
    items = list(dict.fromkeys(items))
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}" if items else ""


def shorten(before: str, after: str) -> tuple[str, str]:
    """Two long texts cut to where they differ: "… off in the Wasabi Fenway Bowl at …"."""
    if max(len(before), len(after)) <= _LONG:
        return before, after
    b, a = before.split(), after.split()
    same = 0
    while same < min(len(a), len(b)) and a[same] == b[same]:
        same += 1
    end = 0
    while end < min(len(a), len(b)) - same and a[-1 - end] == b[-1 - end]:
        end += 1

    def cut(words: list[str]) -> str:
        lo, hi = max(0, same - _CONTEXT), min(len(words), len(words) - end + _CONTEXT)
        return ("… " if lo else "") + " ".join(words[lo:hi]) + (" …" if hi < len(words) else "")

    return cut(b), cut(a)


def dropped_words(pairs: list[tuple[str, str]]) -> list[str]:
    """What was cut or replaced between texts: ["Wasabi"], ["Sky Bet Championship → EFL Championship"]."""
    out = []
    for before, after in pairs:
        b, a = before.split(), after.split()
        for op, i, j, k, m in difflib.SequenceMatcher(None, b, a, autojunk=False).get_opcodes():
            if op == "delete":
                out.append(" ".join(b[i:j]).strip(" ,.;:"))
            elif op == "replace":
                out.append(f"{' '.join(b[i:j])} → {' '.join(a[k:m])}")
    return [x for x in dict.fromkeys(out) if x]


class History:
    """Puts one listing's stored steps into words."""

    def __init__(self, data: dict, *, sources: dict[int, str], channels: dict[int, str], types: dict[str, str],
                 tz: str | None = None, espn_reasons: dict[str, dict[str, str]] | None = None, start: int | None = None):
        self.d = data
        self.sources, self.channels, self.types = sources, channels, types
        self.reasons = espn_reasons or {}
        self.start = start  # when it airs: a date in another year says its year
        self.out = data.get("_out") or {}
        self.type = types.get(self.out.get("_type"), self.out.get("_type") or "")
        try:
            self.tz = ZoneInfo(tz or "UTC")
        except Exception:  # noqa: BLE001 - a bad setting shouldn't hide the history
            self.tz = ZoneInfo("UTC")

    # -------------------------------------------------------------- pieces

    def source(self, sid) -> str:
        return self.sources.get(sid, f"source {sid} (removed)")

    def when(self, ts: int | None, before_time: str = " at ") -> str:
        if not ts:
            return "an unknown time"
        t = datetime.fromtimestamp(ts, self.tz)
        year = f", {t.year}" if self.start and datetime.fromtimestamp(self.start, self.tz).year != t.year else ""
        return f"{t:%b} {t.day}{year}{before_time}{t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"

    @staticmethod
    def day(text: str | None) -> str:
        try:
            d = date.fromisoformat((text or "")[:10])
        except ValueError:
            return text or "an unknown date"
        return f"{d:%b} {d.day}, {d.year}"

    def airings(self, found: list | None) -> str:
        """The listings something was taken from: [[channel id, start], …]."""
        return _join([f"{self.channels.get(c, 'another channel')} ({self.when(t)})" for c, t in found or []]) \
            or "another channel"

    def game(self, key: str) -> str | None:
        g = self.d.get(key) or {}
        return f"{g['away']} and {g['home']}" if g.get("away") and g.get("home") else None

    # -------------------------------------------------------------- steps

    def steps(self) -> list[dict]:
        """The steps in order, each {"rule", "label", "name", "text", "note", "changes",
        "setting", "tried"}: "text" is what it did, "note" why or where from."""
        stored = [s for s in self.d.get("_steps") or [] if shown(s) and s["r"] not in NOTES]
        first = next((i for i, s in enumerate(stored) if s["r"] in _FORMATTING), len(stored))
        chosen = {"r": "sorted"}
        return [self._step(s) for s in [{"r": "merged"}, *stored[:first], chosen, *stored[first:]]]

    def checked(self) -> list[str]:
        """What was looked at and changed nothing, a sentence each."""
        out = []
        for s in self.d.get("_steps") or []:
            x = s.get("x") or {}
            if s.get("r") == "left_out":
                out.append(f"{self.source(x.get('source'))} was left out of this channel: its schedule matches the "
                           f"other sources only {x.get('agree', 0)}% of the time")
            elif s.get("r") == "stale":
                out.append(f"{self.source(x.get('source'))} wasn't used: it hasn't updated lately")
        for check, reason in (self.d.get("_espn_check") or {}).items():
            what = "ESPN, for the teams" if check == "tba" else "ESPN, for a replay"
            text = self.reasons.get(check, {}).get(reason, reason)
            out.append(f"{what}: {text[:1].lower() + text[1:] if not text.startswith('ESPN') else text}")
        tmdb = self.d.get("_tmdb")
        if tmdb and not any(s.get("r") in ("tmdb_fill", "tmdb_split") for s in self.d.get("_steps") or []):
            out.append(f"TMDB: matched “{tmdb.get('name')}”, with nothing to add")
        return out

    def _step(self, s: dict) -> dict:
        rule, x, c = RULES[s["r"]], s.get("x") or {}, s.get("c") or {}
        text, note = rule.name, rule.about
        if s["r"] in SAID:
            text, note = SAID[s["r"]]
        elif s["r"] == "hidden":
            text, note = self._hidden(x, c, s["h"])
        elif words := getattr(self, f"_{s['r']}", None):
            text, note = words(x, c)
        label = "Sport and competitors" if s["r"] == "read_game" and x.get("fight") else LABELS[s["r"]]
        return {
            "rule": s["r"], "label": label, "name": rule.name, "text": text, "note": note, "changes": self._changes(c),
            "setting": setting(s["r"], (self.d.get("_out") or {}).get("_type")),
            "tried": x.get("tried") or [],
        }

    @staticmethod
    def _changes(c: dict[str, list]) -> list[dict]:
        out = []
        for f, (before, after) in c.items():
            if f in QUIET:
                continue
            if isinstance(before, str) and isinstance(after, str) and f != "icon":
                before, after = shorten(before, after)
            elif isinstance(before, list) and isinstance(after, list) and (new := [v for v in after if v not in before]) \
                    and len(new) + len(before) == len(after):
                before, after = None, new  # only added to
            out.append({"field": f, "before": before, "after": after})
        return out

    # Each rule's own words: (what it did, why or where from), from its details and changes.
    # Without them (or SAID), a step says its rule's name and what the rule does.

    def _merged(self, x, c):
        ids = self.d.get("_sources") or []
        if not ids:
            return RULES["merged"].name, RULES["merged"].about
        base, others = ids[0], ids[1:]
        said = {
            "gap": ["Fills a gap the better sources left."],
            "majority": ["Most sources agreed on this show and its times."],
            "fallback": ["No majority agreed, so the best source decided."],
        }.get(self.d.get("_method"), [])
        given: dict[int, list[str]] = {}
        for f, v in (self.d.get("_prov") or {}).items():
            if isinstance(v, int) and v in others and f not in QUIET:
                given.setdefault(v, []).append(_FIELDS.get(f, f))
        said += [f"{self.source(i)} added the {_join(fs)}." for i, fs in given.items()]
        if rest := [self.source(i) for i in others if i not in given]:
            said.append(f"{_join(rest)} matched too.")
        return self.source(base), " ".join(said)

    def _fixed(self, x, c):
        said = []
        if tid := x.get("type"):
            said.append(f"Always sorted as {self.types.get(tid, tid)}.")
        said += [f"“{RULES[r].name}” isn't used on it." for r in x.get("skip") or [] if r in RULES]
        return " ".join(said) or RULES["fixed"].about, ""

    def _desc_tags(self, x, c):
        return "Genres and date moved to their own fields", \
            f"{self.source(x.get('source'))}'s description ended with “{x.get('cut')}”."

    def _desc_matchup(self, x, c):
        return RULES["desc_matchup"].name, f"{self.source(x.get('source'))}'s description started with “{x.get('cut')}”."

    def _tba_sources(self, x, c):
        return f"Taken from {self.source(x.get('source'))}", "The best source says TBA."

    def _same_event(self, x, c):
        return "Taken from another channel", f"The same event is on {self.airings(x.get('from'))}, with its teams."

    def _college_league(self, x, c):
        return "Added by ESPN", "The listing doesn't name one, but ESPN's schedule has these two teams playing."

    def _espn_teams(self, x, c):
        g = self.d.get("_espn") or {}
        return f"{self.game('_espn')}, found by ESPN" if self.game("_espn") else RULES["espn_teams"].name, \
            f"The one game that fits the listing's league, time and network. It starts {self.when(g.get('start'))}."

    def _espn_encore(self, x, c):
        g = self.d.get("_espn") or {}
        return self.game("_espn") or RULES["espn_encore"].name, \
            f"This channel aired the same game on {self.when(g.get('encore_of'))}."

    def _espn_live(self, x, c):
        game = self.game("_espn_live") or self.game("_espn")
        g = self.d.get("_espn_live") or self.d.get("_espn") or {}
        return "Added: ESPN has the game on", f"ESPN has {game} starting {self.when(g.get('start'))}, when this is on." if game \
            else RULES["espn_live"].about

    def _espn_replay(self, x, c):
        g = self.d.get("_espn_replay") or {}
        if self.game("_espn_replay") and g.get("start"):
            return f"Replay of the {self.when(g['start'], ' · ')} game, found by ESPN", ""
        return "A replay, by ESPN's schedule", "ESPN has no game between these teams at this time."

    def _tmdb_fill(self, x, c):
        t = self.d.get("_tmdb") or {}
        return f"Matched to the {'movie' if t.get('media') == 'movie' else 'show'} “{t.get('name')}”", ""

    def _previous_showing(self, x, c):
        why = "The source's date is an earlier showing's or the episode's, not when the event took place."
        return (f"{self.day(x['played'])}, not the source's date", why) if x.get("played") \
            else ("Source's date ignored", f"{why} No better date is known.")

    def _guess_slot(self, x, c):
        return f"Taken from {self.source(x.get('source'))}", "It has these for the same time slot, under another title."

    def _same_episode(self, x, c):
        return "Copied from another airing", f"The same episode, on {self.airings(x.get('from'))}, has more details."

    def _aired_live(self, x, c):
        return "Removed: a later airing of a live show", f"It was live on {self.airings(x.get('from'))}."

    def _simulcast(self, x, c):
        return "Copied from another channel", f"The same broadcast is on {self.airings(x.get('from'))}."

    def _aired_earlier(self, x, c):
        return "Added: the game aired earlier", f"The same teams were on {self.airings(x.get('from'))}."

    def _classic(self, x, c):
        if x.get("category"):
            return "Added: a replay by its category", f"“{x['category']}” is given to replays."
        return "Added: a game from a past season", ""

    def _first_aired(self, x, c):
        return f"Added: it first aired {self.day(x.get('aired'))}", "No source calls the episode New."

    def _dated_game(self, x, c):
        return f"Added: the event was {self.day(x.get('aired'))}", "The source's date is before this day."

    def _ranks(self, x, c):
        ranks = _join([f"{n} is #{x[k]}" for k, n in (("away", x.get("away_name")), ("home", x.get("home_name")))
                       if x.get(k) and n])
        return ranks or "A ranked team", \
            f"From ESPN: {'the poll when the game was played' if x.get('from') == 'game' else 'the current poll'}."

    def _sorted(self, x, c):
        why = self.out.get("_why") or ""
        if any(s.get("r") == "read_game" for s in self.d.get("_steps") or []):
            why = re.sub(r"; two sides: .+$", ", with two teams", re.sub(r"^two sides: .+$", "two teams", why))  # named in that step
        return self.type or RULES["sorted"].name, f"{why[:1].upper()}{why[1:]}." if why else RULES["sorted"].about

    def _read_game(self, x, c):
        league = x.get("league")
        teams = "" if not (x.get("home") and x.get("away")) else f"{x['home']} vs. {x['away']}" if x.get("fight") else \
            f"{x['away']} (away) at {x['home']} (home)"
        said = [f"{teams}."] if teams and league else []
        if league:
            if x.get("own") and x.get("name"):
                said.append(f"The league is your name for “{x['name']}”.")
            elif x.get("plain"):
                said.append("The league is shown without its sport, as you chose.")
            if how := {"teams": "League worked out from the teams.", "show": "League worked out from this show's other listings.",
                       "added": "A league you added."}.get(x.get("how")):
                said.append(how)
        if x.get("renamed"):
            said.append(f"ESPN's shorter school name replaces {_join([f'“{n}”' for n in x['renamed']])}.")
        return league or teams or RULES["read_game"].name, " ".join(said)

    def _event_note(self, x, c):
        where = {"espn": "From ESPN", "listing": "From the listing"}.get(x.get("by")) or f"From {self.airings(x.get('from'))}"
        return f"“{x.get('note')}”", f"{where}, where it was “{x['was']}”." if x.get("was") else f"{where}."

    def _template(self, x, c):
        return f"Written with the {self.type} format", ""

    def _sponsors(self, x, c):
        words = dropped_words([(b, a or "") for b, a in c.values() if isinstance(b, str)])
        gone = _join([f"“{w}”" for w in words if " → " not in w])
        said = [f"Removed {gone}"] if gone else []
        said += [f"Changed “{w.replace(' → ', '” to “')}”" for w in words if " → " in w]
        return "; ".join(said) or RULES["sponsors"].name, "" if said else RULES["sponsors"].about

    @staticmethod
    def _art_problems(tried: list) -> dict[str, list[str]]:
        """The teams game-thumbs couldn't show: {"missing" | "wrong" | "unasked": [teams]}. Empty when one
        league has both; otherwise it's the listing's own league that counts, as in `thumbs.pick`."""
        leagues: dict[str, dict[str, set]] = {}
        for league, team, _, answer in tried:
            leagues.setdefault(league, {}).setdefault(team, set()).add(answer)
        if not leagues or any(all("ok" in a for a in teams.values()) for teams in leagues.values()):
            return {}
        out: dict[str, list[str]] = {}
        for team, answers in next(iter(leagues.values())).items():
            if "ok" not in answers:
                kind = "unasked" if None in answers else "missing" if "missing" in answers else "wrong"
                out.setdefault(kind, []).append(team)
        return out

    def _art(self, x, c):
        bad, team = self._art_problems(x.get("tried") or []), "competitor" if x.get("fight") else "team"
        matchup, league = ("Matchup artwork from game-thumbs", ""), f"It couldn't show both {team}s."
        if gone := bad.get("missing"):
            both = len(gone) > 1
            matchup = (f"Matchup artwork from game-thumbs, missing {f'both {team}s' if both else f'one {team}'}",
                       f"It has no picture for {_join(gone)}, so {'placeholders are' if both else 'a placeholder is'} shown.")
        elif bad.get("unasked"):
            matchup = (matchup[0], f"It hasn't answered yet whether it knows {_join(bad['unasked'])}.")
        if bad.get("wrong"):
            league = f"The matchup would have shown the wrong {team} for {_join(bad['wrong'])}."
        text, why = {
            "matchup": matchup,
            "league": ("League artwork from game-thumbs", league if x.get("teams") else f"There are no two {team}s to show."),
            "own": (f"From the {self.type} format's artwork address", ""),
            "source": ("The source's artwork", f"The {self.type} format's artwork had nothing for this listing."),
            "none": ("No artwork", ""),
        }.get(x.get("as"), (RULES["art"].name, RULES["art"].about))
        return text, why

    def _format_category(self, x, c):
        before, after = c.get("categories") or [None, None]
        if any(v not in (before or []) for v in after or []) and set(before or []) <= set(after or []):
            return f"Added by the {self.type} format", ""
        return f"Set by the {self.type} format", "It leaves the sources' categories out."

    def _hidden(self, x, c, fields=()):
        said = _join([_FIELDS.get(f, f) for f in fields if f not in QUIET])
        return f"{said[:1].upper()}{said[1:]}" or RULES["hidden"].name, f"The {self.type} format leaves these out."

    def _old_film(self, x, c):
        return f"Removed: the movie is from {x.get('year')}", "Only recent ones keep a source's Premiere."
