"""Fill in "Teams TBA" games from ESPN.

Guide sources list a playoff game before its teams are known ("College Football: Teams TBA",
"MLS Soccer: TBA at FC Dallas") and rarely update it. ESPN does once the earlier games are
played. A listing is matched to an ESPN game by league, start time, network and any team it
already names; when exactly one game fits, the TBA part of the text is replaced with the
teams. A live listing of just a league ("College Basketball") gets its teams the same way, when
ESPN names the channel's network. When more than one could fit (seven NFL games at 1 PM), nothing is guessed.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from ..formatting.sports import detect_league, parse_sports
from . import espn

log = logging.getLogger(__name__)

WINDOW = 30 * 60  # how far the listing start may be from the game's start (the default)
CLEAR_LEAD = 20 * 60  # with several candidates, the closest must be this much closer than the next
ESPN_DAY_TZ = ZoneInfo("America/New_York")  # ESPN files games under the US Eastern date

_TBA = r"(?:TBA|TBD|TBC|to be (?:announced|determined|confirmed))"
_CONNECTOR = r"(?:at|@|vs\.?|v\.?|versus)"
# A matchup with a missing side: "Teams TBA", "TBA at FC Dallas", "Columbus Crew at TBA".
# A bare "To Be Announced" (a placeholder for any programme) is deliberately not matched.
TBA_MATCHUP = re.compile(
    rf"\bTeams?\s+{_TBA}\b|\b{_TBA}\s+{_CONNECTOR}\s+\S|\S\s+{_CONNECTOR}\s+{_TBA}\b", re.I
)
# A live listing that names only the league ("College Basketball", described as "Men's college
# basketball action"): filled in only when ESPN has the game on that very network.
UNNAMED = re.compile(
    r"(?:(?:Men|Women)[’']s )?College (?:Basketball|Football|Hockey|Baseball|Softball|Soccer|Volleyball|Lacrosse)"
    r"|(?:NFL(?: Football)?|W?NBA(?: Basketball)?|NHL(?: Hockey)?|MLB(?: Baseball)?|MLS(?: Soccer)?|NWSL(?: Soccer)?)", re.I)
_SPLIT = re.compile(rf"^(?P<a>.+?)\s+(?P<c>{_CONNECTOR})\s+(?P<b>.+)$", re.I)
_SEPARATORS = (": ", " - ", " – ", " | ")

# Channel name -> the network keys ESPN would use for it. First match wins; None = unknown
# (TSN, Sky, BBC...), which never rules a game out but also never vouches for one.
_NETWORKS: list[tuple[re.Pattern, set[str] | None]] = [
    (re.compile(p, re.I), keys) for p, keys in [
        (r"\bESPN\s*2\b", {"espn2"}),
        (r"\bESPNU\b", {"espnu"}),
        (r"\bESPN\s*News\b", {"espnews"}),
        (r"\bSEC Network\b|\bSECN\b", {"secnetwork", "secn"}),
        (r"\bACC Network\b|\bACCN\b", {"accnetwork", "accn"}),
        (r"\bLonghorn Network\b", {"longhornnetwork", "lhn"}),
        (r"\bESPN\b", {"espn"}),
        (r"\bFox Sports 1\b|\bFS1\b", {"fs1"}),
        (r"\bFox Sports 2\b|\bFS2\b", {"fs2"}),
        (r"\bBig Ten Network\b|\bBTN\b", {"btn", "bigtennetwork"}),
        (r"\bCBS Sports Network\b|\bCBSSN\b", {"cbssn", "cbssportsnetwork"}),
        (r"\bNFL Network\b", {"nflnet", "nflnetwork"}),
        (r"\bNBA TV\b", {"nbatv"}),
        (r"\bMLB Network\b", {"mlbnet", "mlbnetwork"}),
        (r"\bNHL Network\b", {"nhlnet", "nhlnetwork"}),
        (r"\bGolf Channel\b", {"golf", "golfchannel"}),
        (r"\bTBS\b", {"tbs"}),
        (r"\bTNT Sports\b", None),  # the UK channels, not US TNT
        (r"\btruTV\b", {"trutv"}),
        (r"\bTNT\b", {"tnt"}),
        (r"\bUSA Network\b", {"usanet", "usanetwork"}),
        (r"\bFOX\b", {"fox"}),
        (r"\bCBS\b", {"cbs"}),
        (r"\bNBC\b", {"nbc"}),
        (r"\bABC\b", {"abc"}),
        (r"\bCW\b", {"cw"}),
        (r"\bION\b", {"ion"}),
    ]
]


# Playoff rounds, as listings and ESPN's game notes name them. A round is (conference, number):
# the play-in is 0, then 1 to 4 up to the final, the same in every league. Either part may be
# unknown: "Wild Card Game" doesn't say AFC or NFC.
#   MLB  ALWC/NLWC 1, ALDS/NLDS 2, ALCS/NLCS 3, World Series 4
#   NFL  AFC/NFC Wild Card 1, Divisional 2, AFC/NFC Championship 3, Super Bowl 4
#   NBA  Play-In 0, East/West 1st Round 1, Semifinals 2, Conference Finals 3, NBA Finals 4
#   NHL  East/West 1st Round 1, 2nd Round 2, Conference Final 3, Stanley Cup Final 4
_ROUND_NUMBERS: list[tuple[int, re.Pattern]] = [
    (n, re.compile(p, re.I)) for n, p in [
        (4, r"\bWorld Series\b|\bNBA Finals?\b|\bStanley Cup Finals?\b|\bSuper Bowl\b"),
        (3, r"\b[AN]LCS\b|\bChampionship Series\b|\b(?:AFC|NFC)(?: Conference)? Championship\b"
            r"|\bConference Finals?\b|\b(?:East|West)(?:ern)?(?: Conference)? Finals?\b"),
        (2, r"\b[AN]LDS\b|\bDivision Series\b|\bDivisional\b|\bSemi-?finals?\b|\b(?:2nd|Second) Round\b"),
        (1, r"\b[AN]LWC\b|\bWild ?Card\b|\b(?:1st|First) Round\b"),
        (0, r"\bPlay-?In\b"),
    ]
]
# Abbreviations are matched in capitals only, so "al" and "nl" in ordinary words don't count.
_CONFERENCES: list[tuple[str, re.Pattern]] = [
    ("al", re.compile(r"\bAL(?:WC|DS|CS)?\b|\bAmerican League\b")),
    ("nl", re.compile(r"\bNL(?:WC|DS|CS)?\b|\bNational League\b")),
    ("afc", re.compile(r"\bAFC\b")),
    ("nfc", re.compile(r"\bNFC\b")),
    ("east", re.compile(r"\bEast(?:ern)?\b", re.I)),
    ("west", re.compile(r"\bWest(?:ern)?\b", re.I)),
]


def playoff_round(text: str | None) -> tuple[str | None, int] | None:
    """The playoff round a text names, as (conference or None, round number): "2027 ALDS" ->
    ("al", 2), "Eastern Conference Semifinals" -> ("east", 2), "NFL Wild Card" -> (None, 1)."""
    number = next((n for n, rx in _ROUND_NUMBERS if rx.search(text or "")), None)
    if number is None:
        return None
    if number == 4:
        return None, 4  # the final is between the conferences
    confs = {c for c, rx in _CONFERENCES if rx.search(text or "")}
    return (confs.pop() if len(confs) == 1 else None), number


def same_round(a: tuple[str | None, int] | None, b: tuple[str | None, int] | None) -> bool:
    """Whether two rounds can be the same: unknown parts fit anything."""
    if a is None or b is None:
        return True
    return a[1] == b[1] and (a[0] is None or b[0] is None or a[0] == b[0])


def channel_networks(channel: str) -> set[str] | None:
    for rx, keys in _NETWORKS:
        if rx.search(channel or ""):
            return keys
    return None


def _same_team(name: str, team: espn.Team) -> bool:
    return team.is_named(name)


def _tba_spot(d: dict) -> tuple[str, str, str] | None:
    """(field, prefix kept as is, matchup segment with the TBA) for the first TBA matchup."""
    for fld in ("sub_title", "title"):
        text = d.get(fld) or ""
        m = TBA_MATCHUP.search(text)
        if not m:
            continue
        cut = max((text.rfind(sep, 0, m.start()) + len(sep) for sep in _SEPARATORS if text.rfind(sep, 0, m.start()) >= 0),
                  default=0)
        return fld, text[:cut], text[cut:]
    return None


def _unnamed_spot(d: dict) -> tuple[str, str, str] | None:
    """Where the teams go in a live listing of just a league (UNNAMED)."""
    if d.get("is_live") and not d.get("sub_title") and UNNAMED.fullmatch((d.get("title") or "").strip()):
        return "sub_title", "", ""
    return None


def known_side(segment: str) -> tuple[str | None, str | None]:
    """The team a half-known matchup names and its side: ("FC Dallas", "home") for "TBA at FC
    Dallas", ("Columbus Crew", "away") for "Columbus Crew at TBA". "X vs. TBA" lists home first."""
    m = _SPLIT.match(segment.strip())
    known, connector = _known_team(segment)
    if not (m and known):
        return None, None
    first = known == m["a"].strip()
    if connector in ("at", "@"):
        return known, "away" if first else "home"
    return known, "home" if first else "away"


def apply_matchup(d: dict, spot: tuple[str, str, str], home: str, away: str, home_first: bool) -> dict:
    """`d` with the TBA matchup replaced by the teams, in the listing's own style: "Away at Home",
    or "Home vs. Away" when the listing says vs (or doesn't say, for soccer and rugby)."""
    fld, prefix, segment = spot
    _known, connector = _known_team(segment)
    style = connector or ("vs" if home_first else "at")
    matchup = f"{home} vs. {away}" if style.startswith("v") else f"{away} at {home}"
    return {**d, fld: prefix + matchup}


def _known_team(segment: str) -> tuple[str | None, str | None]:
    """The team a half-known matchup names, and its connector: ("Columbus Crew", "at")."""
    m = _SPLIT.match(segment.strip())
    if not m:
        return None, None
    tba = re.compile(rf"^{_TBA}$", re.I)
    a, b = m["a"].strip(), m["b"].strip()
    if tba.match(a) and tba.match(b):
        return None, m["c"].lower()  # "TBA vs TBA": neither team is known
    known = b if tba.match(a) else a if tba.match(b) else None
    return known, m["c"].lower()


def teams_from_sources(d: dict, alts: list[dict]) -> tuple[dict, str, int] | None:
    """A "Teams TBA" listing with the teams another source matched to it names: the top source
    says "Last 16: Teams TBA" where another says "2026 FIFA U-17 World Cup - Japan U17 vs.
    Colombia U17". Every source that names teams must name the same ones, and a team the listing
    already names must be on its side. Returns the listing, the field changed and the source."""
    spot = _tba_spot(d)
    if not spot:
        return None
    known, side = known_side(spot[2])
    found: dict[tuple[str, str], tuple[str, str, int]] = {}
    for alt in alts:
        text = " | ".join(x for x in (alt.get("title"), alt.get("sub_title")) if x)
        if not text or TBA_MATCHUP.search(text):
            continue
        info = parse_sports(alt.get("title"), alt.get("sub_title"), d.get("categories"))
        if not (info.home_team and info.away_team):
            continue
        if known and not espn.Team(display=info.home_team if side == "home" else info.away_team).is_named(known):
            continue
        found.setdefault((espn.norm_name(info.home_team), espn.norm_name(info.away_team)),
                         (info.home_team, info.away_team, alt.get("source")))
    if len(found) != 1:
        return None  # nobody knows, or the sources disagree
    home, away, source = next(iter(found.values()))
    league = detect_league(" | ".join(x for x in (d.get("title"), d.get("sub_title"), *(d.get("categories") or [])) if x))
    targets = espn.targets_for(" ".join(x for x in (d.get("title"), d.get("sub_title")) if x), league[0] if league else None)
    home_first = bool(targets) and espn.home_first(targets[0][0])
    return apply_matchup(d, spot, home, away, home_first), spot[0], source


class TbaFiller:
    """Fills TBA matchups during one build. ESPN days are cached across builds by espn.fetch_day."""

    def __init__(self, window: int = WINDOW) -> None:
        self.window = window
        self.filled = 0
        self.checked = 0
        # Why the last `fill` came out as it did: None (not a TBA game ESPN covers), "filled",
        # "no_game" (ESPN has no game near that time), "unsure" (games, but not one that fits for
        # sure) or "espn_down".
        self.last_reason: str | None = None

    def days_needed(self, listings: list[tuple[dict, int, int]]) -> set:
        """The scoreboard days (path, params, day) that `fill` would read for these listings."""
        jobs = set()
        for d, start, _stop in listings:
            if not (_tba_spot(d) or _unnamed_spot(d)):
                continue
            text = " | ".join(x for x in (d.get("title"), d.get("sub_title"), *(d.get("categories") or [])) if x)
            league = detect_league(text)
            for path, params in espn.targets_for(text, league[0] if league else None):
                for day in espn.espn_days(start - self.window, start + self.window):
                    jobs.add((path, params, day))
        return jobs

    def fill(self, d: dict, start: int, stop: int, channel: str) -> tuple[dict, str] | None:
        """A copy of `d` with the teams filled in and the field that changed, or None."""
        self.last_reason = None
        spot = _tba_spot(d) or _unnamed_spot(d)
        if not spot:
            return None
        unnamed = not spot[2]
        if unnamed and not channel_networks(channel):
            return None
        text = " | ".join(x for x in (d.get("title"), d.get("sub_title"), *(d.get("categories") or [])) if x)
        league = detect_league(text)
        targets = espn.targets_for(text, league[0] if league else None)
        if not targets:
            return None
        self.checked += not unnamed
        fld, prefix, segment = spot
        known, connector = _known_team(segment)

        days = {datetime.fromtimestamp(t, ESPN_DAY_TZ).strftime("%Y%m%d") for t in (start - self.window, start + self.window)}
        events: list[espn.Event] = []
        reached = False
        for path, params in targets:
            for day in sorted(days):
                got = espn.fetch_day(path, params, day)
                reached = reached or got is not None
                events.extend(got or [])
        if not reached:
            self.last_reason = None if unnamed else "espn_down"
            return None
        if unnamed:
            events = [e for e in events if e.networks and channel_networks(channel) & e.networks]
        round_ = playoff_round(" | ".join(x for x in (d.get("title"), d.get("sub_title")) if x))
        event = pick_event(events, start, stop, channel_networks(channel), known, round_, self.window)
        if event is None or event.home.tbd or event.away.tbd:
            near = any(abs(e.start - start) <= self.window for e in events)
            self.last_reason = None if unnamed else "unsure" if near else "no_game"  # not a "TBA" listing
            return None

        home, away = event.home.label(event.path), event.away.label(event.path)
        out = apply_matchup(d, spot, home, away, espn.home_first(event.path))
        out["_espn"] = {"id": event.id, "league": event.path, "home": home, "away": away, "note": event.note,
                        "start": event.start, "soccer": event.soccer, **espn.game_ranks(event),
                        "original": {k: d.get(k) for k in ("title", "sub_title")}}
        self.last_reason = "filled"
        self.filled += 1
        log.debug("ESPN filled %r on %s -> %r", d.get(fld), channel, out[fld])
        return out, fld


def pick_event(events: list[espn.Event], start: int, stop: int, networks: set[str] | None,
               known: str | None, round_: tuple[str | None, int] | None = None, window: int = WINDOW) -> espn.Event | None:
    """The one game this listing must be, or None when it can't be told apart."""
    seen: set[str] = set()
    fits: list[tuple[int, bool, espn.Event]] = []
    for e in events:
        if e.id in seen:
            continue
        seen.add(e.id)
        gap = abs(e.start - start)
        if gap > window or e.start >= stop:
            continue
        on_network = bool(networks and e.networks and networks & e.networks)
        if networks and e.networks and not on_network:
            continue  # ESPN says it's on another network
        if known and not (_same_team(known, e.home) or _same_team(known, e.away)):
            continue
        if not same_round(round_, playoff_round(e.note)):
            continue  # an NLDS game for an ALDS listing, a West game for an East one
        fits.append((gap, on_network, e))
    if any(on for _, on, _ in fits):
        fits = [f for f in fits if f[1]]
    if not fits:
        return None
    fits.sort(key=lambda f: f[0])
    if len(fits) == 1 or fits[1][0] - fits[0][0] >= CLEAR_LEAD:
        return fits[0][2]
    return None
