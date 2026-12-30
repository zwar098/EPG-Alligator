"""Repeat, New and Live flags beyond what each listing's sources say. Runs in the build after TMDB,
on listings already merged and typed.

- **The same episode elsewhere** (`share_episodes`): a channel whose sources say little (EPGenius
  gives Tampa's "Jimmy Kimmel Live!" no flags, date or guests) takes what another channel's
  listing of the same episode has: the episode's subtitle, season and episode, and when it first
  aired. Its Repeat or New flag is taken only from an airing at the same time (the same broadcast
  on another station), since a later airing of a new episode is a repeat. Episodes are matched on
  the Gracenote episode id, or the title with the season and episode, or the title and subtitle.
  Sports and news are left alone: their subtitles ("Highlights", a matchup) aren't episodes.
- **Replays of a live show** (`replays_of_live`): a sports show or newscast that already aired Live
  isn't New when it airs again later not Live (the overnight SportsCenters, a re-aired First Take).
  Its New flag is dropped; it isn't marked Repeat.
- **First aired before today** (`repeat_by_date`): an episode whose first-aired date is before the
  day it airs is a repeat, unless the source calls it New, Live or a Premiere. Not a listing that
  isn't an episode: a daily show's date can be when the show began.
- **Dated in the description** (`dated_in_desc`): a listing whose description begins "From Dec. 7,
  2019; …" (Gracenote's way of saying an episode is a rerun) is a repeat from that date, even when
  the sources call it New and date it today: NBC's 10 PM "Saturday Night Live" rerun comes with a
  new date-numbered episode (2026 episode 1219) that Gracenote marks New.
- **The day of the repeat** (`own_day`): some sources date a repeat with the day it airs. That isn't
  when it first aired, so the source's date for an earlier showing is used, or none (before TMDB, which may know the real one).
- **Nothing to repeat** (`nothing_to_repeat`): "To Be Announced" and paid programming aren't repeats.
- **Newscasts on time** (`news_on_time`): a source may date a newscast with the day the program began
  and so call every edition a repeat. "News at 6PM" on at 6 PM is live. The channel's own clock is
  worked out from its other newscasts (`news_clock`): a San Francisco station's are 3 hours later
  in a guide in New York's time.
- **Live news** (`live_news`): a news listing marked New is live (local newscasts, morning and
  evening news), except taped news magazines (Nightline, Dateline, 20/20, …).

Games and events (not shows), when the sources give no flag:

- **The same broadcast elsewhere** (`share_simulcasts`): the same title at the same time on
  another channel marked Live (or New) lends it that (GSOC curling on Sportsnet Pacific).
- **Dated before today** (`dated_replay`): a game or event the source dates before the day it airs
  is a repeat (NFL Network's replay of Eagles at Cowboys, played 11-26).
- **Aired earlier** (`reaired_games`): a game that aired up to 12 hours earlier, on any channel, is
  a repeat (TSN 2's four airings of one NLL game in a night; the first stays as it is).
- **Classics** (`classic_repeat`): a game from seasons ago is a repeat, and so is one with the category
  "Classic sport event".
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable

from .sports import parse_sports
from .sportsort import ARCHIVE, air_date_fits

# The functions that compare listings take `lenders`, a dict to note in which other listings each
# result came from (index -> theirs), for the listing's history.
SAME_TIME = 30 * 60  # another channel's airing this close in start time is the same broadcast
EPISODE_FIELDS = ("sub_title", "season", "episode")
FLAGS = ("is_new", "is_live", "previously_shown")

# News shows that aren't live even when new: magazines and entertainment news. The built-in list; the
# Rules page's box edits it, saving only the changes ({"removed", "added"}), so shows added here
# later reach everyone who didn't remove them.
TAPED_SHOWS = ("nightline", "dateline", "20/20", "60 minutes", "48 hours", "frontline", "inside edition",
               "entertainment tonight", "access hollywood", "extra", "tmz", "full circle", "in depth", "primetime", "w5",
               "the fifth estate", "panorama", "unreported world", "our world", "newsround", "documentary")


def taped_shows(changes: dict | None = None) -> list[str]:
    """The taped shows in use: the built-in ones, with the user's changes."""
    removed = {x.casefold() for x in (changes or {}).get("removed") or []}
    return [*(t for t in TAPED_SHOWS if t not in removed), *((changes or {}).get("added") or [])]


def taped_changes(text: str) -> dict | None:
    """The saved form of the box's text, one show per line; None when it's the built-in list."""
    lines: dict[str, str] = {}
    for t in str(text or "").splitlines():
        if x := " ".join(t.split()):
            lines.setdefault(x.casefold(), x)
    out = {"removed": [t for t in TAPED_SHOWS if t not in lines],
           "added": [x for k, x in lines.items() if k not in TAPED_SHOWS]}
    return out if out["removed"] or out["added"] else None


def taped_pattern(shows: list[str]) -> re.Pattern | None:
    """Matches a title with any of these shows in it as whole words; None for no shows."""
    return re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, shows))})(?!\w)", re.I) if shows else None


TAPED_NEWS = taped_pattern(list(TAPED_SHOWS))


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def episode_keys(d: dict) -> list[tuple]:
    """Ways to recognise the episode `d` shows elsewhere; none for a listing that isn't one."""
    title = _norm(d.get("title"))
    if not title:
        return []
    keys = []
    progid = d.get("dd_progid") or ""
    if progid.startswith("EP"):  # Gracenote episode ids; "SH…" ids name the show, not the episode
        keys.append(("id", progid))
    if d.get("season") and d.get("episode"):
        keys.append(("se", title, d["season"], d["episode"]))
    sub = _norm(d.get("sub_title"))
    if len(sub) >= 3:
        keys.append(("sub", title, sub))
    return keys


def _strip_subtitle(desc: str | None, sub: str | None) -> str | None:
    """A description that starts by repeating the subtitle ("Jason Bateman; David Sedaris; Maggie
    Rose Actor Jason Bateman; …", from EPGenius) without it."""
    words = re.findall(r"[A-Za-z0-9]+", sub or "")
    if not desc or len(words) < 2:
        return desc
    lead = re.match(r"^\W*" + r"\W+".join(map(re.escape, words)) + r"\W*\s+(?=[A-Z0-9\"'“])", desc, re.I)
    return desc[lead.end():] if lead and len(desc) - lead.end() >= 20 else desc


def share_episodes(listings: list[tuple[dict, int]], eligible: list[bool],
                   lenders: dict[int, set[int]] | None = None) -> dict[int, tuple[dict, list[str]]]:
    """For each eligible listing (data, start) that another listing of the same episode can add to:
    its index -> (the new data, the fields that changed)."""
    index: dict[tuple, list[int]] = defaultdict(list)
    keys = [episode_keys(d) if ok else [] for (d, _), ok in zip(listings, eligible)]
    for i, ks in enumerate(keys):
        for k in ks:
            index[k].append(i)
    out = {}
    for i, ks in enumerate(keys):
        if not ks:
            continue
        others = list(dict.fromkeys(j for k in ks for j in index[k] if j != i))
        if not others:
            continue
        d, start = listings[i]
        new, changed, used = dict(d), [], set()
        for f in EPISODE_FIELDS:
            if not new.get(f) and (j := next((j for j in others if listings[j][0].get(f)), None)) is not None:
                new[f] = listings[j][0][f]
                changed.append(f)
                used.add(j)
        if not new.get("original_air_date"):
            aired = sorted((a, j) for j in others if (a := listings[j][0].get("original_air_date")) and len(a) >= 10)
            if aired:
                new["original_air_date"] = aired[0][0]
                changed.append("original_air_date")
                used.add(aired[0][1])
        if not any(new.get(f) for f in FLAGS):
            same = [j for j in others if abs(listings[j][1] - start) <= SAME_TIME]
            for f in ("is_new", "previously_shown"):
                if (j := next((j for j in same if listings[j][0].get(f)), None)) is not None:
                    new[f] = True
                    changed.append(f)
                    used.add(j)
                    break
        desc = _strip_subtitle(new.get("desc"), new.get("sub_title"))
        if desc != new.get("desc"):
            new["desc"] = desc
            changed.append("desc")
        if changed:
            out[i] = (new, changed)
            if lenders is not None:
                lenders[i] = used or {others[0]}
    return out


def replays_of_live(listings: list[tuple[dict, int]], eligible: list[bool],
                    lenders: dict[int, set[int]] | None = None) -> dict[int, tuple[dict, list[str]]]:
    """Eligible listings (data, start) marked New for an episode that already aired Live at least
    half an hour earlier: index -> (the data without New, ["is_new"]). Sources call every airing of
    the day's SportsCenter New, but only the live editions Live; the overnight loop of the midnight
    show is the same episode, not Live. Only the sources' own Live flags count (run before
    `live_news`, which would make every re-aired newscast Live)."""
    first_live: dict[tuple, tuple[int, int]] = {}  # episode -> (start, index) of its first live airing
    keys = [episode_keys(d) if ok else [] for (d, _), ok in zip(listings, eligible)]
    for i, ((d, start), ks) in enumerate(zip(listings, keys)):
        if d.get("is_live"):
            for k in ks:
                first_live[k] = min(first_live.get(k, (start, i)), (start, i))
    out = {}
    for i, ((d, start), ks) in enumerate(zip(listings, keys)):
        if not d.get("is_new") or any(d.get(f) for f in ("is_live", "is_premiere")):
            continue
        earlier = [first_live[k] for k in ks if k in first_live and first_live[k][0] + SAME_TIME <= start]
        if earlier:
            new = dict(d)
            new.pop("is_new")
            out[i] = (new, ["is_new"])
            if lenders is not None:
                lenders[i] = {min(earlier)[1]}
    return out


def repeat_by_date(d: dict, local_day: str) -> tuple[dict, list[str]] | None:
    """`d` marked a repeat when it first aired before `local_day` (the day it airs, "YYYY-MM-DD")
    and the source doesn't call it New, Live or a Premiere. Only for an episode (a subtitle, season
    and episode, or an episode id): on a daily show the date can be when the show began
    (EPGenius dates "Sportsnet Central" 2014-10-08)."""
    if not episode_keys(d):
        return None
    aired = d.get("original_air_date") or ""
    if len(aired) < 10 or aired[:10] >= local_day:
        return None
    if any(d.get(f) for f in ("is_new", "is_live", "is_premiere", "previously_shown")):
        return None
    return {**d, "previously_shown": True}, ["previously_shown"]


_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
FROM_DATE = re.compile(r"^\s*From\s+(Jan(?:uary)?|Feb(?:ruary)?|March|Mar|April|Apr|May|June?|July?|"
                       r"Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2}),\s+(\d{4})\b")


def desc_date(desc: str | None) -> str | None:
    """The date ("YYYY-MM-DD") a description begins by saying the listing is from: "From Dec. 7,
    2019; host Jennifer Lopez" gives "2019-12-07"."""
    m = FROM_DATE.match(desc or "")
    month = m and _MONTHS.get(m.group(1)[:3].lower())
    if not month:
        return None
    day, year = int(m.group(2)), int(m.group(3))
    if not 1 <= day <= 31:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def dated_in_desc(d: dict, local_day: str) -> tuple[dict, list[str]] | None:
    """`d` marked a repeat from the date its description begins with ("From Dec. 7, 2019; …") when
    that's before `local_day` (the day it airs), even if the sources call it New. Not when it's
    already a repeat, Live or a Premiere. The date becomes its first-aired date, unless the source
    gives an earlier one."""
    when = desc_date(d.get("desc"))
    if not when or when >= local_day:
        return None
    if any(d.get(f) for f in ("is_live", "is_premiere", "previously_shown")):
        return None
    out = {**d, "previously_shown": True, "previously_shown_date": when}
    changed = ["previously_shown", "previously_shown_date"]
    if out.pop("is_new", None):
        changed.append("is_new")
    aired = d.get("original_air_date") or ""
    if len(aired) < 10 or aired[:10] > when:
        out["original_air_date"] = when
        changed.append("original_air_date")
        if d.get("year") and d["year"] != int(when[:4]):
            out["year"] = int(when[:4])
            changed.append("year")
    return out, changed


def live_news(d: dict, type_id: str | None, taped: re.Pattern | None = TAPED_NEWS) -> tuple[dict, list[str]] | None:
    """A news listing marked New, not a taped magazine, marked Live."""
    if type_id != "news" or not d.get("is_new") or d.get("is_live"):
        return None
    if taped and taped.search(d.get("title") or ""):
        return None
    return {**d, "is_live": True}, ["is_live"]


def own_day(d: dict, local_day: str) -> tuple[dict, list[str]] | None:
    """A repeat without the date it airs as its first-aired date: with the earlier showing's date the
    source gives instead (`<previously-shown start>`), or none."""
    shown = d.get("previously_shown_date")
    if not d.get("previously_shown") or d.get("original_air_date") != local_day or shown and shown >= local_day:
        return None
    if shown:
        out, changed = {**d, "original_air_date": shown}, ["original_air_date"]
        if str(d.get("year")) == local_day[:4] != shown[:4]:
            out["year"] = int(shown[:4])
            changed.append("year")
        return out, changed
    out = {k: v for k, v in d.items() if k != "original_air_date"}
    changed = ["original_air_date"]
    if str(out.get("year")) == local_day[:4]:
        del out["year"]
        changed.append("year")
    return out, changed


def nothing_to_repeat(d: dict) -> tuple[dict, list[str]] | None:
    """A placeholder or an ad without Repeat and its dates."""
    if not d.get("previously_shown"):
        return None
    gone = [f for f in ("previously_shown", "previously_shown_date", "original_air_date", "year") if d.get(f)]
    return {k: v for k, v in d.items() if k not in gone}, gone


_HOURS = {w: i for i, w in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                                      "eleven", "twelve"), 1)}
_HOUR = r"(?P<h>\d{1,2}|" + "|".join(_HOURS) + r")(?::(?P<m>[0-5]\d))?"
_CLOCKS = (
    re.compile(rf"\b{_HOUR}\s*(?P<half>[ap])\.?(?:m\b\.?|\b)", re.I),  # "6PM", "6:30 p.m.", "5a"
    re.compile(rf"\b{_HOUR}\s+o[’']?clock\b", re.I),
    re.compile(rf"(?:\bat|@)\s+{_HOUR}(?![\d:])\b", re.I),
)
ON_TIME = 10  # minutes a newscast may start from the time in its title


def title_clock(title: str | None) -> tuple[int, bool] | None:
    """The time of day a title names, in minutes, and whether it says which half of the day:
    "News at 6:30PM" -> (1110, True), "The Ten O'Clock News" -> (600, False)."""
    if re.search(r"\b(?:noon|midday)\b", title or "", re.I):
        return 720, True
    for rx in _CLOCKS:
        if m := rx.search(title or ""):
            h = _HOURS.get(m["h"].lower()) or int(m["h"])
            if not 1 <= h <= 12:
                continue
            half = m.groupdict().get("half")
            return h % 12 * 60 + int(m["m"] or 0) + (720 if (half or "").lower() == "p" else 0), bool(half)
    return None


def news_clock(newscasts: Iterable[tuple[str | None, int]]) -> int:
    """How many minutes a channel's own clock is behind the guide's, from its new newscasts (title,
    the guide's time of day in minutes): 180 for a San Francisco station in New York's time. 0 when
    they don't say."""
    votes: Counter = Counter()
    for title, at in newscasts:
        if clock := title_clock(title):
            apart = (at - clock[0]) % 720
            hours = round(apart / 60) * 60
            if abs(apart - hours) <= ON_TIME:
                votes[hours % 720] += 1
    if not votes:
        return 0
    best, n = votes.most_common(1)[0]
    if n * 2 <= sum(votes.values()):
        return 0
    return best - 720 if best > 360 else best


def news_on_time(d: dict, type_id: str | None, at: int, behind: int = 0,
                 taped: re.Pattern | None = TAPED_NEWS) -> tuple[dict, list[str]] | None:
    """A newscast that isn't marked New, on at the time its title names, marked Live and New. `at`:
    the guide's time of day in minutes; `behind`: the channel's `news_clock`."""
    if type_id != "news" or any(d.get(f) for f in ("is_new", "is_live", "is_premiere")):
        return None
    title = d.get("title") or ""
    clock = title_clock(title)
    if not clock or re.search(r"\bbest of\b", title, re.I) or taped and taped.search(title):
        return None
    around = 1440 if clock[1] else 720
    apart = (at - behind - clock[0]) % around
    if min(apart, around - apart) > ON_TIME:
        return None
    # The date it came with is when the program began, or an earlier edition's.
    gone = [f for f in ("previously_shown", "previously_shown_date", "original_air_date", "year") if d.get(f)]
    return {**{k: v for k, v in d.items() if k not in gone}, "is_live": True, "is_new": True}, ["is_live", "is_new", *gone]


# ------------------------------------------------------------------ games and events

ANY_FLAG = ("is_live", "is_new", "previously_shown", "is_premiere")
REAIRED_WITHIN = 12 * 3600  # a game shown again this soon after is a replay of that showing
SIMULCAST_WITHIN = 15 * 60


def _unflagged(d: dict) -> bool:
    return not any(d.get(f) for f in ANY_FLAG)


def _repeat(d: dict) -> tuple[dict, list[str]]:
    return {**d, "previously_shown": True}, ["previously_shown"]


def share_simulcasts(listings: list[tuple[dict, int]], eligible: list[bool],
                     lenders: dict[int, set[int]] | None = None, within: int = SIMULCAST_WITHIN) -> dict[int, tuple[dict, list[str]]]:
    """Eligible listings (data, start) with no flags that another eligible listing with the same
    title and subtitle, starting within 15 minutes, marks Live (or else New): index -> (the data
    with Live and New, or New, and the fields that changed). The same broadcast on another channel."""
    by_title: dict[str, list[int]] = defaultdict(list)
    for i, ((d, _), ok) in enumerate(zip(listings, eligible)):
        if ok:
            by_title[_norm(f"{d.get('title') or ''} {d.get('sub_title') or ''}")].append(i)
    out = {}
    for same in by_title.values():
        for i in same:
            d, start = listings[i]
            if not _unflagged(d):
                continue
            near = [j for j in same if j != i and abs(listings[j][1] - start) <= within]
            for flag, fields in (("is_live", ["is_live", "is_new"]), ("is_new", ["is_new"])):
                if (j := next((j for j in near if listings[j][0].get(flag)), None)) is not None:
                    out[i] = ({**d, **dict.fromkeys(fields, True)}, fields)
                    if lenders is not None:
                        lenders[i] = {j}
                    break
    return out


def dated_replay(d: dict, local_day: str) -> tuple[dict, list[str]] | None:
    """A game or event with no flags that its source dates before `local_day` (the day it airs),
    marked Repeat. The ESPN replay check trusts such a date and leaves the listing alone."""
    aired = d.get("original_air_date") or ""
    if not _unflagged(d) or len(aired) < 10 or aired[:10] >= local_day:
        return None
    return _repeat(d)


_DAYS_PLAY = re.compile(r"\b(?:day (?:\d|one|two|three|four|five)|session \d|s\d)\b", re.I)
PLAY_BREAK = 60 * 60  # lunch, tea or a rain delay, between two sessions
PLAY_DAY = 9 * 3600  # a day's play, breaks and all


def _same_play(i: int, listings: list[tuple[dict, int]], where: list[tuple[object, int]], earlier: list[int]) -> bool:
    """Whether a listing carries on a day's play: the same title and subtitle on the same channel,
    session after session with only a break between them, all within a day's play."""
    def name(j: int) -> str:
        return _norm(f"{listings[j][0].get('title') or ''} {listings[j][0].get('sub_title') or ''}")

    if not _DAYS_PLAY.search(f"{listings[i][0].get('title') or ''} {listings[i][0].get('sub_title') or ''}"):
        return False
    first = listings[i][1]
    for j in sorted(earlier, key=lambda j: -listings[j][1]):
        if where[j][0] != where[i][0] or name(j) != name(i):
            continue
        if first - where[j][1] > PLAY_BREAK:
            return False  # a showing that ended long before: this is a replay of it
        first = listings[j][1]
    return first != listings[i][1] and where[i][1] - first <= PLAY_DAY


def reaired_games(listings: list[tuple[dict, int]], eligible: list[bool],
                  lenders: dict[int, set[int]] | None = None, within: int = REAIRED_WITHIN,
                  where: list[tuple[object, int]] | None = None) -> dict[int, tuple[dict, list[str]]]:
    """Eligible games (data, start) with no flags whose two teams had a showing that started half
    an hour to 12 hours earlier: index -> (the data marked Repeat, the fields that changed). Not
    the first showing, which nothing says is live or not; and not a game the next day (a series
    plays the same teams on consecutive days). `where`: each listing's channel and end, to tell a
    day's play that carries on after a break ("Day 5" after lunch) from a replay."""
    shown: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)  # teams -> (start, index)
    teams = {}
    for i, ((d, start), ok) in enumerate(zip(listings, eligible)):
        if not ok:
            continue
        info = parse_sports(d.get("title"), d.get("sub_title"), d.get("categories") or [], d.get("_league"))
        if info.home_team and info.away_team:
            teams[i] = (_norm(info.away_team), _norm(info.home_team))
            shown[teams[i]].append((start, i))
    out = {}
    for i, key in teams.items():
        d, start = listings[i]
        earlier = [(t, j) for t, j in shown[key] if start - within <= t <= start - 30 * 60]
        if earlier and _unflagged(d) and not (where and _same_play(i, listings, where, [j for _, j in earlier])):
            out[i] = _repeat(d)
            if lenders is not None:
                lenders[i] = {max(earlier)[1]}
    return out


def classic_repeat(d: dict) -> tuple[dict, list[str]] | None:
    """A classic (a game or event from seasons ago), or a replay by its category, not marked Live,
    New or Repeat: marked Repeat."""
    return _repeat(d) if _unflagged(d) else None


def previous_showings(listings: list[tuple[dict, int, str]]) -> dict[int, str]:
    """Listings (data, start, the showing's local day) whose original air date is really an
    earlier showing's, or its episode's: index -> the `_played` date to use instead, or "" when none is known.

    Some sources give a rerun the day of its previous showing as its original air date
    ("Games of the Year | 2026: Mariners at Angels", shown at 8 PM dated April 4, then at midnight
    dated the day before). A date is taken for such an echo when it's the day of an earlier
    showing of the same programme (title, episode and description: last year's "Wisla: Men's
    HS134" isn't this year's) that isn't live and doesn't give that date itself. The listing then takes the earliest date another showing gives before its own day (or
    on it, when ESPN dated it), else nothing.

    Also a show of old games whose dates are mostly its episodes' ("Darts Gold" dates matches of
    2007, 2010 and 2014 in December 2016): none of its dates are taken, though one may happen to
    be in the right year.
    """
    groups: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for i, (d, _, _) in enumerate(listings):
        title, sub = (d.get("title") or "").strip().lower(), (d.get("sub_title") or "").strip().lower()
        if title and sub and "tba" not in sub:
            groups[(title, sub, " ".join((d.get("desc") or "").lower().split()))].append(i)

    def aired(i: int) -> str:
        return (listings[i][0].get("original_air_date") or "")[:10]

    def good(i: int) -> str | None:
        """A date this showing gives for the game, not its own day."""
        d, _, day = listings[i]
        a = aired(i)
        return a if a and (a < day or (a == day and d.get("_espn_dated"))) else None

    out: dict[int, str] = {}
    for idx in groups.values():
        if len(idx) < 2:
            continue
        for i in idx:
            d, start, day = listings[i]
            a = aired(i)
            if not a or a >= day or d.get("_espn_dated"):
                continue
            echo = any(listings[j][1] < start and listings[j][2] == a and not listings[j][0].get("is_live")
                       and aired(j) != a for j in idx if j != i)
            if echo:
                dates = [g for j in idx if j != i and (g := good(j)) and g != a]
                out[i] = min(dates) if dates else ""

    shows: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for i, (d, _, _) in enumerate(listings):
        if d.get("title") and aired(i) and aired(i) < listings[i][2] and not d.get("_espn_dated") and ARCHIVE.search(d["title"]):
            shows[d["title"].strip().lower()][(d.get("sub_title") or "").strip().lower()].append(i)
    for episodes in shows.values():
        wrong = [e for e, idx in episodes.items() if not all(air_date_fits(listings[i][0]) for i in idx)]
        if len(wrong) >= 2 and len(wrong) * 2 >= len(episodes):
            for e, idx in episodes.items():
                if e not in wrong:
                    out.update({i: "" for i in idx if not out.get(i)})
    return out
