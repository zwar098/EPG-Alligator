"""Categories for listings that would otherwise fall into Other.

Some sources (EPGenius, for one) send no categories. Before merging, a source's listing without
categories takes the genres its description ends with ("… (Crime drama, Action) - 2026-11-28",
`from_description`), and the date after them as its original air date. After merging, a build
guesses categories for whatever would still fall into Other, trying these in order and keeping
the first that gets the listing out of Other:

0. **Another source's listing in the same slot** under another title, when their times line up
   (the merge engine's `_aligned`): "Bath Rugby v Bristol Bears" is EPG Guru's "PREM Rugby".
1. **The same title in another listing** that a type takes (another source, another channel or
   another airing): "Family Feud" is Series, "CBS Evening News" News. A title like "FBI -
   Perdition" also matches its show, "FBI". The most common set wins, if it's at least 60% of them.
   The Classics categories ("Classic sport event") aren't borrowed: they describe one airing, not
   the title. Sky's 30-minute "Premier League" replays are classics; its live game, sent bare by
   another source under the same title, isn't.
2. **Well-known shows** the US networks air bare: "Jeopardy!" is a game show, "The Young and
   the Restless" a soap, "The Drew Barrymore Show" talk (`KNOWN`).
3. **Sports channels**: on a channel whose typed listings are nearly all sport (TSN, Sportsnet,
   Sky Sports, TNT Sports, SEC Network), the rest are sport too ("SportsCentre", "Bath Rugby v
   Bristol Bears"); the sports sorter then decides Games, Events, Classics or Sports Shows.
   There, shows typed only by a generic category ("Series", "News", `GENERIC`) are sport as
   well: "The Herd With Colin Cowherd", "SEC Now". Generic shows don't count towards the share.
   On a news channel (by its name, `NEWS_CHANNEL`), listings with no categories at all are news.
4. **Sports titles** on other channels: "Front Office Sports Tonight", "Patriots All Access".
5. **News titles**: "NewsChannel 8 at 6PM", "Eyewitness News", "Meet the Press".

Paid programming: a listing with one of the Other type's categories ("Consumer", "Shopping")
goes to Other before any type is checked, and every other airing of its title gets that
category too, even one another source calls a series. Placeholders ("Paid Programming", "Goal
Rush is not live right now", "SIGN OFF") get no guess and stay in Other. A guessed category
shows on the Guide page's programme details with where it came from.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Callable, Iterable

MIN_SHARE = 0.6  # of a title's categorized listings, for its most common categories
SPORTS_SHARE = 0.85  # of a channel's typed listings, to call it a sports channel
SPORTS_MIN = 10  # ... and at least this many of them

PLACEHOLDER = re.compile(
    r"^(paid program(ming)?|sign ?(off|on)|off ?air|infomercial|to be announced|tba|programming to be announced"
    r"|station off ?air|no programming)$"
    r"|\bnot live right now\b|^no live\b.*\bscheduled\b|^(no|off) (event|programming)\b",
    re.I,
)
NEWS = re.compile(
    r"\bnews(channel|center|room)?\b|\beyewitness\b|\bgood morning\b|\bgood day\b|\bmornings on\b|\bnightly\b"
    r"|\bmeet the press\b|\bface the nation\b|\b60 minutes\b|\b48 hours\b|\bdateline\b|\bthis week with\b"
    r"|^the national$|\bnewsmagazine\b|\bmornings\b|^today( |$)|\bgood night new york\b|\bpolitics\b"
    r"|\bat \d{1,2}(:\d\d)? ?(am|pm|a|p)\b"  # "10 Tampa Bay at 11pm"
    r"|समाचार|न्यूज़|न्यूज|(?:ख़बर|खबर)(?!दार)",  # "news" in Hindi, each way it's typed
    re.I,
)
# Channels that show news around the clock, by name. Not "ABC News Sports" and the like.
NEWS_CHANNEL = re.compile(
    r"(?<!sports )\bnews ?(?:\d+|channel|network|nation|max|x)?\b(?!.*\bsports?\b)|\baaj ?tak\b|\bndtv\b|\brepublic (?:tv|bharat)\b"
    r"|\btimes now\b|\bindia today\b|\bal jazeera\b|\bcnn\b|\bcnbc\b|\bmsnbc\b|\bms now\b|\bbloomberg\b|\bfrance 24\b|\beuronews\b",
    re.I,
)
SPORTS_TITLE = re.compile(
    r"\bsports?\b|\bpre-?game\b|\bpost-?game\b|\ball access\b|\bgame plan\b|\bgame time\b|\bafter the game\b"
    r"|\bhighlights\b|\bhlts\b",
    re.I,
)
# Daytime and syndicated staples on the US networks, which category-less sources send bare.
_KNOWN = {
    ("Talk",): ["the drew barrymore show", "the jennifer hudson show", "the kelly clarkson show", "live with kelly and mark",
                "the view", "tamron hall", "the talk", "sherri", "dr. phil", "the tonight show starring jimmy fallon",
                "the late show with stephen colbert", "jimmy kimmel live", "late night with seth meyers",
                "after midnight", "the daily show", "karamo", "the steve wilkos show", "the jerry springer show",
                "the doctors", "rachael ray", "great day live", "midday live"],
    ("Series", "Game Show"): ["jeopardy", "wheel of fortune", "family feud", "celebrity family feud",
                              "the price is right", "let's make a deal", "lets make a deal", "the price is right at night",
                              "25 words or less", "people puzzler", "press your luck", "match game", "password",
                              "who wants to be a millionaire", "the $100,000 pyramid", "100,000 pyramid"],
    ("Series", "Soap"): ["the young and the restless", "the bold and the beautiful", "general hospital",
                         "days of our lives", "beyond the gates"],
    ("Series", "Court"): ["judge judy", "hot bench", "judy justice", "the people's court", "judge mathis",
                          "judge steve harvey", "divorce court", "paternity court", "we the people with judge lauren lake"],
    ("News", "Entertainment"): ["extra", "entertainment tonight", "et weekend", "inside edition", "access hollywood",
                                "tmz", "tmz live", "hollywood reeltime", "daily mail tv"],
}
KNOWN = {title: list(cats) for cats, titles in _KNOWN.items() for title in titles}

SAME_SLOT, SAME_TITLE, KNOWN_SHOW, SPORTS_CHANNEL, NEWS_CHANNEL_WHY, SPORTS_TITLE_WHY, NEWS_TITLE, AD_TITLE = (
    "another source's listing at the same time", "same title elsewhere", "well-known show", "sports channel", "news channel",
    "sports title", "news title", "same title is paid programming")


def title_key(title: str | None) -> str:
    return re.sub(r"\s+", " ", (title or "").strip().lower()).rstrip(" .!")


def show_key(title: str | None) -> str:
    """The show in "Show - Episode": "fbi - perdition" -> "fbi"."""
    key = title_key(title)
    return key.split(" - ", 1)[0].strip() if " - " in key else ""


def is_placeholder(title: str | None) -> bool:
    return bool(PLACEHOLDER.search(title_key(title)))


def learn_titles(listings: Iterable[dict], per_airing: Iterable[str] = ()) -> dict[str, list[str]]:
    """Title (and show) -> the categories most of its categorized listings carry, leaving out
    `per_airing` ones (lowercase): those say something about one airing, not the title."""
    skip = {c.lower() for c in per_airing}
    counts: dict[str, Counter] = defaultdict(Counter)
    first: dict[tuple, list[str]] = {}
    for d in listings:
        cats = [c for c in d.get("categories") or [] if c.lower() not in skip]
        if not cats or is_placeholder(d.get("title")):
            continue
        k = tuple(sorted(c.lower() for c in cats))
        first.setdefault(k, list(cats))
        for key in {title_key(d.get("title")), show_key(d.get("title"))} - {""}:
            counts[key][k] += 1
    learned = {}
    for key, per in counts.items():
        k, n = per.most_common(1)[0]
        if n / sum(per.values()) >= MIN_SHARE:
            learned[key] = first[k]
    return learned


Kind = str  # "sport", "typed" (another type), "other", or "ad" (Other by an ad category)


def guess(listings: list[tuple[object, dict]], kind: Callable[[dict], Kind],
          per_airing: Iterable[str] = (), known: dict[str, list[str]] | None = None,
          news_channels: Iterable[object] = ()) -> dict[int, tuple[list[str], str]]:
    """Categories for listings among (channel, data) pairs that would fall in Other:
    {index: (all its categories, where from)}. `kind(data)` says how a listing is typed now.
    `per_airing`: categories not borrowed from the same title elsewhere (the Classics ones).
    `known`: the well-known shows, by title_key (KNOWN unless the user changed them).
    `news_channels`: the channels, as in `listings`, that NEWS_CHANNEL names.
    A guess is kept only if it gets the listing out of Other, so a guide's own categories that
    no type knows ("Anthology", "Special") don't stop the next clue from being tried."""
    known = KNOWN if known is None else known
    kinds = [kind(d) for _, d in listings]
    out: dict[int, tuple[list[str], str]] = {}

    # Paid programming: every airing of a title some airing calls an ad ("Consumer").
    ads: dict[str, list[str]] = {}
    for (_, d), k in zip(listings, kinds):
        if k == "ad":
            ads.setdefault(title_key(d.get("title")), list(d.get("categories") or []))
    for i, ((_, d), k) in enumerate(zip(listings, kinds)):
        extra = ads.get(title_key(d.get("title"))) if k != "ad" else None
        if extra:
            out[i] = (_plus(d, extra), AD_TITLE)

    learned = learn_titles((d for (_, d), k in zip(listings, kinds) if k in ("sport", "typed")), per_airing)

    def attempt(i: int, d: dict, extra: list[str] | None, why: str) -> bool:
        if extra:
            cats = _plus(d, extra)
            if kind({**d, "categories": cats}) != "other":
                out[i] = (cats, why)
                return True
        return False

    todo = [i for i, ((_, d), k) in enumerate(zip(listings, kinds))
            if k == "other" and i not in out and not is_placeholder(d.get("title"))]
    for i in todo:
        d = listings[i][1]
        key, show = title_key(d.get("title")), show_key(d.get("title"))
        attempt(i, d, (d.get("_aligned") or {}).get("categories"), SAME_SLOT) or \
            attempt(i, d, learned.get(key) or learned.get(show), SAME_TITLE) or \
            attempt(i, d, known.get(key) or known.get(show), KNOWN_SHOW)

    # Sports channels, from the listings typed so far (by category, title pattern or matchup,
    # with the guesses above). What's still in Other doesn't count either way, and neither does
    # a show typed only by a category any channel uses ("Series", "News"): on SEC Network half
    # the listings are "SEC Now" and "The Paul Finebaum Show", filed as Series or News.
    tally: dict[object, Counter] = defaultdict(Counter)
    for i, ((ch, d), k) in enumerate(zip(listings, kinds)):
        if i in out:
            d = {**d, "categories": out[i][0]}
            k = kind(d)
        if k == "sport" or (k == "typed" and not _generic(d)):
            tally[ch][k] += 1
    sporty = {ch for ch, c in tally.items()
              if c["sport"] >= SPORTS_MIN and c["sport"] >= SPORTS_SHARE * (c["sport"] + c["typed"])}

    # On a sports channel, those generic shows are sport: "The Herd With Colin Cowherd" (Series).
    for i, ((ch, d), k) in enumerate(zip(listings, kinds)):
        if ch in sporty and k == "typed" and i not in out and _generic(d) and not is_placeholder(d.get("title")):
            cats = _plus(d, ["Sports"])
            if kind({**d, "categories": cats}) == "sport":
                out[i] = (cats, SPORTS_CHANNEL)

    news_channels = set(news_channels) - sporty
    for i, ((ch, d), k) in enumerate(zip(listings, kinds)):
        if ch in news_channels and k in ("typed", "other") and i not in out and not d.get("categories") \
                and not is_placeholder(d.get("title")) and kind({**d, "categories": ["News"]}) == "typed":
            out[i] = (["News"], NEWS_CHANNEL_WHY)

    for i in todo:
        if i in out:
            continue
        ch, d = listings[i]
        title = d.get("title") or ""
        (ch in sporty and attempt(i, d, ["Sports"], SPORTS_CHANNEL)) or \
            (SPORTS_TITLE.search(title) and attempt(i, d, ["Sports"], SPORTS_TITLE_WHY)) or \
            (NEWS.search(title) and attempt(i, d, ["News"], NEWS_TITLE))
    return out


# Categories that say what kind of programme, not what about: sports channels file their
# studio shows under them.
GENERIC = {"series", "news", "talk", "talk show", "show", "special", "specials", "episode", "entertainment",
           "documentary", "interview", "newsmagazine", "anthology"}


def _generic(d: dict) -> bool:
    return {c.lower() for c in d.get("categories") or []} <= GENERIC


def _plus(d: dict, extra: list[str]) -> list[str]:
    cats = list(d.get("categories") or [])
    have = {c.lower() for c in cats}
    return cats + [c for c in extra if c.lower() not in have]


# ------------------------------------------------------------------ genres in descriptions

# Genres some sources (EPGenius) end a description with: "… (Crime drama, Action)", "…
# (Consumer, Shopping, Variety)", "… (sports) - 2026-11-28". Brackets count only when every
# item looks like a genre word and at least one is a known genre, so "(Part 2)", "(05.12)" or a
# guest's name don't. Lowercase "(news)" is left out: that source puts it on SportsCentre too.
GENRES = {
    "action", "action sports", "adventure", "american history", "animals", "animated", "anthology", "art", "auto",
    "auto racing", "aviation", "baseball", "basketball", "biography", "boxing", "bull riding", "bus./financial",
    "card games", "cards", "children", "classic sport event", "collectibles", "comedy", "comedy drama", "community",
    "competition reality", "consumer", "cooking", "crime", "crime drama", "cricket", "curling", "cycling", "dance",
    "darts", "docudrama", "documentary", "drama", "educational", "entertainment", "environment", "exercise", "family",
    "fantasy", "fashion", "figure skating", "fishing", "football", "game show", "gaming", "golf", "gymnastics", "health",
    "historical drama", "history", "hockey", "holiday", "home improvement", "horror", "horse racing", "house/garden",
    "how-to", "hunting", "interview", "lacrosse", "law", "martial arts", "medical", "military", "miscellaneous", "mma",
    "motorcycle", "motorcycle racing", "multi-sport event", "music", "musical", "mystery", "nature", "news",
    "outdoors", "paranormal", "performing arts", "pets", "pickleball", "poker", "politics", "pro wrestling",
    "public affairs", "reality", "religious", "rodeo", "romance", "romantic comedy", "rugby", "science",
    "science fiction", "self improvement", "shopping", "sitcom", "skiing", "snooker", "soap", "soccer", "special",
    "specials", "sports", "sports event", "sports non-event", "sports talk", "surfing", "suspense", "swimming", "talk",
    "talk show", "technology", "tennis", "thriller", "travel", "triathlon", "variety", "volleyball", "war", "weather",
    "western", "wrestling",
}
_COARSE = {"sports": "Sports", "talk": "Talk", "family": "Family"}  # the lowercase kind
_BRACKET = re.compile(r"\s*\(([^()]{1,160})\)(?:\s*-\s*(\d{4}-\d\d-\d\d))?\s*$")
_ITEM = re.compile(r"^[A-Za-z][A-Za-z./&' -]{0,30}$")
_DAY = re.compile(r"\s*\(\d\d\.\d\d\)\s*$")  # Sky's "(05.12)", the day it airs


def _tags(desc: str | None) -> tuple[list[str], str | None, re.Match | None]:
    """(genres, air date, the match to cut) for the genres a description ends with."""
    m = _BRACKET.search(desc or "")
    if not m:
        return [], None, None
    items = [x.strip() for x in m.group(1).split(",")]
    if not all(_ITEM.match(x) for x in items) or not any(x.lower() in GENRES for x in items):
        return [], None, None
    if all(x == x.lower() for x in items):
        genres = [_COARSE[x] for x in items if x in _COARSE]
    else:
        genres = list(dict.fromkeys(items))
    return genres, m.group(2), m


def desc_genres(desc: str | None) -> list[str]:
    """The genres a description ends with, or []."""
    return _tags(desc)[0]


def from_description(d: dict) -> dict:
    """A source's listing with what its description ends with taken out of the text: the genres
    become its categories and the date after them ("… (sports) - 2026-11-28") its original air
    date, where it has none of its own. The date tells a replay of this week's game from a
    classic. Sky's "(05.12)" (the day it airs) just goes."""
    desc = d.get("desc")
    genres, air_date, m = _tags(desc)
    out = d
    if m:
        out = {**out, "desc": desc[:m.start()].rstrip() or None}
        if genres and not d.get("categories"):
            out["categories"] = genres
        if air_date and not d.get("original_air_date"):
            out["original_air_date"] = air_date
    elif desc and (day := _DAY.search(desc)):
        out = {**out, "desc": desc[:day.start()].rstrip() or None}
    if "desc" in out and not out["desc"]:
        out = {k: v for k, v in out.items() if k != "desc"}
    return out
