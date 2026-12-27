"""Your fixes: exceptions for one show, made from a listing in the Guide ("Fix this listing").

Kept as the setting `fixes`, a list of:
{"title": the show's title as its sources give it, "teams": [two names] or None (every listing with
the title), "channel": {"id", "uuid", "name"} of the Dispatcharr channel or None (every channel),
and either "type": the content type it's always sorted as, or "skip": a rule that isn't used on it}.

They're for a show, not one airing: listings are made anew by every build. The build notes what
applies in the listing's data, where whatever reads it finds it: `_sort_as` (formats.classify_why)
and `_skip` (`skips`).
"""

from __future__ import annotations

import json
import re
from typing import Any

from .formatting import sportsort
from .formatting.sports import parse_sports

# The types to pick from. For sport: a game, an event or a show; whether it's a replay or a classic
# is still worked out for each listing.
TYPES = (sportsort.GAMES, sportsort.EVENTS, sportsort.SHOWS, "movie", "news", "kids", "series", "other")
LIMIT = 500  # fixes
NOTES = ("_sort_as", "_skip")


def title_key(title: str | None) -> str:
    """A title as it's matched: all of it, apart from capitals, spacing and "!"."""
    return " ".join(str(title or "").replace("!", " ").casefold().split())


def _team(name: str | None) -> str:
    return re.sub(r"[\W_]+", "", str(name or "").casefold())


def title_of(data: dict, steps: list[dict] | None) -> str:
    """The title a listing's sources gave it, before any rule or format changed it."""
    for step in steps or []:
        if "title" in (step.get("c") or {}):
            return step["c"]["title"][0] or ""
    return data.get("title") or ""


def teams_of(data: dict) -> list[str] | None:
    """The two teams a listing names, or None."""
    info = parse_sports(data.get("title"), data.get("sub_title"), data.get("categories") or [], data.get("_league"))
    return [info.away_team, info.home_team] if info.away_team and info.home_team else None


def channel_of(ch) -> dict:
    return {"id": ch.dispatcharr_id, "uuid": ch.uuid, "name": ch.name}


def key(fix: dict) -> str:
    """What a fix is, as text: the same for two that do the same."""
    ch = fix.get("channel")
    return json.dumps([title_key(fix["title"]), sorted(map(_team, fix.get("teams") or [])),
                       (ch.get("uuid") or ch.get("id")) if ch else None, fix.get("type"), fix.get("skip")])


def _on_channel(fix: dict, ch) -> bool:
    want = fix.get("channel")
    if not want:
        return True
    if want.get("uuid") and ch.uuid:
        return want["uuid"] == ch.uuid
    return want.get("id") == ch.dispatcharr_id


class Fixes:
    """The saved fixes, looked up by listing."""

    def __init__(self, saved: list[dict] | None):
        self.by_title: dict[str, list[dict]] = {}
        for f in saved or []:
            self.by_title.setdefault(title_key(f["title"]), []).append(f)
        self.any_teams = any(f.get("teams") for f in saved or [])

    def __bool__(self) -> bool:
        return bool(self.by_title)

    def matching(self, ch, data: dict, steps: list[dict] | None) -> list[dict]:
        """The fixes for a listing on this channel, the most specific last."""
        found = [f for f in self.by_title.get(title_key(title_of(data, steps)), ()) if _on_channel(f, ch)]
        if any(f.get("teams") for f in found):
            teams = {_team(t) for t in teams_of(data) or []}
            found = [f for f in found if not f.get("teams") or {_team(t) for t in f["teams"]} == teams]
        return sorted(found, key=lambda f: (bool(f.get("teams")), bool(f.get("channel"))))

    def notes(self, ch, data: dict, steps: list[dict] | None) -> dict[str, Any]:
        """What they come to, for the listing's data: {"_sort_as": type, "_skip": [rules]}."""
        out: dict[str, Any] = {}
        for f in self.matching(ch, data, steps):
            if f.get("type"):
                out["_sort_as"] = f["type"]  # the most specific one's
            elif f["skip"] not in out.setdefault("_skip", []):
                out["_skip"].append(f["skip"])
        return out


def skips(data: dict, rule: str) -> bool:
    """Whether a fix keeps `rule` from being used on this listing."""
    return rule in (data.get("_skip") or ())


def check(saved: Any, rules) -> list[dict]:
    """The setting as it'll be kept; `rules`: those that can be skipped. ValueError for a bad fix."""
    if not isinstance(saved, list) or len(saved) > LIMIT:
        raise ValueError(f"Your fixes must be a list of up to {LIMIT}")
    out: dict[str, dict] = {}
    for f in saved:
        title = f.get("title") if isinstance(f, dict) else None
        if not isinstance(title, str) or not title_key(title) or len(title) > 500:
            raise ValueError("A fix needs the show's title")
        name = f"The fix for “{title}”"
        teams, ch, type_, skip = f.get("teams"), f.get("channel"), f.get("type"), f.get("skip")
        if teams is not None and not (isinstance(teams, list) and len(teams) == 2
                                      and all(isinstance(t, str) and _team(t) and len(t) <= 200 for t in teams)):
            raise ValueError(f"{name} needs both teams")
        if ch is not None and not (isinstance(ch, dict) and type(ch.get("id")) is int):
            raise ValueError(f"{name} is for a channel that isn't given properly")
        if bool(type_) == bool(skip):
            raise ValueError(f"{name} needs a content type or a rule")
        if type_ and type_ not in TYPES:
            raise ValueError(f"{name} has a content type that can't be picked")
        if skip and skip not in rules:
            raise ValueError(f"{name} skips a rule that can't be skipped")
        kept = {"title": title.strip(), "teams": teams,
                "channel": {"id": ch["id"], "uuid": str(ch["uuid"]) if ch.get("uuid") else None,
                            "name": str(ch.get("name") or "")[:200]} if ch else None,
                **({"type": type_} if type_ else {"skip": skip})}
        out[key(kept)] = kept
    return list(out.values())


def with_added(saved: list[dict], fix: dict) -> list[dict]:
    """`saved` with one more. A new type for the same listings replaces the old one."""
    same = key({**fix, "type": None}) if fix.get("type") else None
    return [f for f in saved if not (same and f.get("type") and key({**f, "type": None}) == same)] + [fix]
