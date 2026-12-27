"""The Rules page's own lists of names. All but the first are text with one "this = that" per line.

- League names: a table of leagues, the user's name for each and whether the sport goes after it
  (`league_rows`, `LeagueNames`). Only the text the guide shows; ESPN, artwork and sorting keep
  the league's code.
- Added leagues: "World Juniors = World Junior Championship, World Juniors" (`added_leagues`), a
  league and the words that mean it, for sports.set_added_leagues.
- Team names: "Plymouth P. = Plymouth Parkway" (teamnames.parse_own, espn.set_own_names).
- Well-known shows: "Jeopardy = Series, Game Show". Only the changes to the built-in ones
  (guessing.KNOWN) are saved, so shows added to those later arrive on their own.
"""

from __future__ import annotations

import re

from . import guessing
from .sports import SportsInfo, known_league, with_sport

MIN_WORD = 2  # letters in an added league's words: "a" would match every listing
_YEAR = re.compile(r"\b(?:19|20)\d\d(?:[-/](?:19|20)?\d\d)?\b")


def _words(text: str) -> list[str]:
    return list(dict.fromkeys(x for w in text.split(",") if (x := " ".join(w.split()))))


def pairs(text: str | None) -> list[tuple[str, str]]:
    """The lines with something on both sides of "="."""
    out = []
    for line in (text or "").splitlines():
        a, sep, b = line.partition("=")
        a, b = " ".join(a.split()), " ".join(b.split())
        if sep and a and b:
            out.append((a, b))
    return out


def tidy(text: str | None) -> str:
    """The list as it's saved: one space around "=", no empty or repeated lines."""
    return "\n".join(dict.fromkeys(f"{a} = {b}" for a, b in pairs(text)))


def problem(text: str | None, words: bool = False) -> str | None:
    """What's wrong with the first bad line, for a message. `words`: its right side is words to look for."""
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        found = pairs(line)
        if not found:
            return f"“{line.strip()}” needs something on both sides of “=”"
        if words and not (_words(found[0][1]) and all(len(w) >= MIN_WORD for w in _words(found[0][1]))):
            return f"“{line.strip()}” needs words of at least {MIN_WORD} letters after “=”"
    return None


def added_leagues(text: str | None) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """((league, its words), ...), in the order listed."""
    return tuple((a, words) for a, b in pairs(text) if (words := tuple(w for w in _words(b) if len(w) >= MIN_WORD)))


def league_rows(value: list | str | None) -> list[dict]:
    """The leagues the user changed, as saved: [{"league", "name", "sport"}], one for each league.
    `name`: theirs, "" for the league's own; `sport`: whether {league_title} says it after the
    name. One that changes nothing is dropped. 0.4.0 kept text, "league = name", and never added
    the sport to those."""
    if isinstance(value, str):
        value = [{"league": a, "name": b, "sport": False} for a, b in pairs(value)]
    out: dict[str, dict] = {}
    for row in value or []:
        league, name = (" ".join(str(row.get(k) or "").split()) for k in ("league", "name"))
        sport = row.get("sport") is not False
        name = "" if name == league else name
        if league and (name or not sport):
            out[league.casefold()] = {"league": league, "name": name, "sport": sport}
    return list(out.values())


class LeagueNames:
    """The user's names for leagues, and whether the sport goes after them."""

    def __init__(self, rows: list | str | None = None):
        self.rows = {r["league"].casefold(): r for r in league_rows(rows)}

    @staticmethod
    def called(info: SportsInfo) -> str | None:
        """What a row calls this listing's league: its name, or for college and international
        games what the guide says ("College Football", not "NCAA Football")."""
        if (info.league or "").startswith("ncaa") or info.league_name == "International":
            return info.league_title_name() or info.league_name
        return info.league_name

    def of(self, info: SportsInfo, naming: str = "viewer") -> tuple[str | None, str | None]:
        """({league_name}, {league_title}) for a listing. A row's league may be the league's name or
        what the guide says for it, by either way of naming sports; a tournament keeps its year."""
        name, full = info.league_name, info.league_title_name(naming)
        if not self.rows or not name:
            return name, full
        get = lambda key: self.rows.get((key or "").casefold())  # noqa: E731  # the keys: written_as
        own_name = lambda key: (get(key) or {}).get("name")  # noqa: E731
        if info.tournament:
            if own := own_name(info.tournament):  # typed with its year: that year's only
                return own, own
            own, base = own_name(name), name.removesuffix(" Qualifying")
            if not own and base != name and (short := own_name(base)):
                own = f"{short} Qualifying"
            if not own:
                return name, full
            year = _YEAR.search(info.tournament)
            return own, f"{year[0]} {own}" if year else own
        row = get(name) or get(full) or get(info.league_title_name("viewer")) or get(info.league_title_name("league"))
        if not row:
            return name, full
        own, sport = row["name"], info.sport_to_add(naming)
        if not sport:
            return own or name, own or full
        if not row["sport"]:
            return own or name, own or name
        return own or name, with_sport(own, sport) if own else full


def written_as(info: SportsInfo) -> set[str]:
    """What a row can call this listing's league (LeagueNames.of), in lower case."""
    names = [info.league_name, info.tournament, info.league_title_name("viewer"), info.league_title_name("league")]
    if info.tournament and info.league_name:
        names.append(info.league_name.removesuffix(" Qualifying"))
    return {n.casefold() for n in names if n}


def league_shows(rows: list, naming: str = "viewer", added: str | None = "") -> list[dict]:
    """What each row makes the formats show, for the Rules page: {"known", "name", "title"} and
    "sport", the one that can be added (None: this league never has one after its name)."""
    names = LeagueNames(rows)
    mine = {a.casefold(): a for a, _ in added_leagues(added)}
    out = []
    for row in rows:
        league = " ".join(str(row.get("league") or "").split())
        own = mine.get(league.casefold())
        info = SportsInfo(league_name=own, league_added=True) if own else known_league(league) if league else None
        if info and league.casefold() not in written_as(info):
            info = None  # "NFL Europe" says NFL, but isn't its name
        name, title = names.of(info, naming) if info else (None, None)
        out.append({"known": bool(info), "name": name, "title": title, "sport": info.sport_to_add(naming) if info else None})
    return out


# ------------------------------------------------------------------ well-known shows


def pretty(title: str) -> str:
    """A built-in title (kept in lower case) as people write it."""
    out = title.title().replace("'S", "'s").replace("Tmz", "TMZ")
    return re.sub(r"\bTv\b", "TV", re.sub(r"\bEt\b", "ET", out))


def known_entries(changes: dict | None = None) -> dict[str, tuple[str, list[str]]]:
    """The shows in use: title key -> (title, categories)."""
    removed = set((changes or {}).get("removed") or [])
    out = {k: (pretty(k), cats) for k, cats in guessing.KNOWN.items() if k not in removed}
    out.update(_shows("\n".join((changes or {}).get("added") or [])))
    return out


def _shows(text: str | None) -> dict[str, tuple[str, list[str]]]:
    return {guessing.title_key(a): (a, cats) for a, b in pairs(text) if (cats := _words(b))}


def known_shows(changes: dict | None = None) -> dict[str, list[str]]:
    """Title key -> categories, for guessing.guess."""
    return {k: cats for k, (_, cats) in known_entries(changes).items()}


def known_text(changes: dict | None = None) -> str:
    return "\n".join(f"{title} = {', '.join(cats)}" for title, cats in known_entries(changes).values())


def known_changes(text: str | None) -> dict | None:
    """The saved form of the box's text; None when it's the built-in list."""
    lines = _shows(text)
    same = lambda a, b: [c.casefold() for c in a or []] == [c.casefold() for c in b]  # noqa: E731
    out = {"removed": [k for k in guessing.KNOWN if k not in lines],
           "added": [f"{t} = {', '.join(cats)}" for k, (t, cats) in lines.items() if not same(guessing.KNOWN.get(k), cats)]}
    return out if out["removed"] or out["added"] else None
