"""Tidying game notes ({event_note}) and taking sponsors out of text.

ESPN's notes carry more than what the game is: results once it's played ("Liverpool win 6-5 on
penalties", "2nd Leg - Aston Villa advance 1-0 on aggregate"), scheduling memos ("Flex Game: 1/9
or 1/10", "Makeup from July 18", "May be played on Dec. 9") and stray codes ("109", "AT TOKYO").
`clean` keeps the parts of a note that say what the game is.

`Sponsors` takes title sponsors out: "Edward Jones Big 12 Championship" -> "Big 12 Championship",
"Jimmy V Women's Classic presented by Modelo" -> "Jimmy V Women's Classic", and sponsored league
names become plain ones ("Sky Bet Championship" -> "EFL Championship"). A name that is nothing but
its sponsor and a generic word stays whole ("ReliaQuest Bowl", "Bad Boy Mowers Series"), as do
venues ("Capital One Arena").
"""

from __future__ import annotations

import re

# ------------------------------------------------------------------ notes

_PARTS = re.compile(r"\s+[-–]\s+")
# A result: "Liverpool win 6-5 on penalties", "Aston Villa advance 1-0 on aggregate", "Tied on
# aggregate", "Yankees lead series 3-2".
_RESULT = re.compile(
    r"\bon (?:penalties|pens|aggregate|agg)\b|"
    r"\b(?:win|wins|won|advance[sd]?|lead|leads|led|beat|beats|tied|tie|clinch\w*|eliminat\w*)\b.*\d+\s*-\s*\d+|"
    r"\bseries (?:tied|\w+ lead)\b", re.I)
# Scheduling memos and stray bits: "Flex Game: 1/9 or 1/10", "Makeup from July 18", "Rain",
# "May be played on Dec. 9", "DAY/NIGHT DH", "AT TOKYO", "109".
_MEMO = re.compile(
    r"^(?:flex(?:ed)?\b|time\s+tb[ad]\b|tb[ad]\b|if necessary\b|postponed\b|rescheduled\b|make-?up\b|"
    r"suspended\b|resumption\b|game moved\b|date change\b|rain\b|inclement weather\b|weather\b|"
    r"may be played\b|day/night\b|at\s|\d+$)|\b\d{1,2}/\d{1,2}\b", re.I)
# Short names ESPN's capitals stand for: "ALCS" stays, "WORLD SERIES" becomes "World Series".
_ACRONYMS = {"ALCS", "NLCS", "ALDS", "NLDS", "ALWC", "NLWC", "AL", "NL", "NBA", "NFL", "NHL", "MLB", "WNBA",
             "NCAA", "FBS", "FCS", "AFC", "NFC", "SEC", "ACC", "MAC", "USA", "US", "UEFA", "FIFA", "CFP", "DH",
             "II", "III", "IV"}


def _uncap(part: str) -> str:
    if not part.isupper():
        return part
    return " ".join(w if w in _ACRONYMS or not w.isalpha() else w.capitalize() for w in part.split())


# "College Football Playoff First Round Game" -> "CFP First Round": the title already says
# College Football.
_CFP = re.compile(r"^(?:the\s+)?College Football Playoff\b", re.I)
_CFP_GAME = re.compile(r"\s+Game$", re.I)


def _short(part: str) -> str:
    """A College Football Playoff round, as "CFP ..." without a trailing "Game"."""
    if not _CFP.match(part):
        return part
    return _CFP_GAME.sub("", _CFP.sub("CFP", part)).strip() or part


def clean(note: str | None) -> str | None:
    """The note without results, scheduling memos or stray codes. Notes joined by "; " and parts
    joined by " - " are each kept or dropped on their own: "2nd Leg - Aston Villa advance 1-0 on
    aggregate" -> "2nd Leg"; a note that's only a result is gone. College Football Playoff rounds
    are shortened: "CFP First Round"."""
    notes = []
    for one in (note or "").split(";"):
        parts = [_short(_uncap(p.strip())) for p in _PARTS.split(one.strip())]
        parts = [p for p in parts if p and not _RESULT.search(p) and not _MEMO.search(p)]
        if parts:
            notes.append(" - ".join(parts))
    return "; ".join(notes) or None


# ------------------------------------------------------------------ sponsors

# Sponsored names of leagues and events, and their own names. Checked before the brands below.
RENAMES: list[tuple[str, str]] = [
    ("Sky Bet Championship", "EFL Championship"), ("Sky Bet League One", "EFL League One"),
    ("Sky Bet League Two", "EFL League Two"), ("Sky Bet League 1", "EFL League One"),
    ("Sky Bet League 2", "EFL League Two"), ("Sky Bet EFL", "EFL"), ("Carabao Cup", "EFL Cup"),
    ("Vertu Trophy", "EFL Trophy"), ("Bristol Street Motors Trophy", "EFL Trophy"), ("Papa John's Trophy", "EFL Trophy"),
    ("Emirates FA Cup", "FA Cup"), ("Adobe Women's FA Cup", "Women's FA Cup"),
    ("Barclays Women's Super League", "Women's Super League"), ("Barclays Premier League", "Premier League"),
    ("Vanarama National League", "National League"),
    ("cinch Premiership", "Scottish Premiership"), ("William Hill Premiership", "Scottish Premiership"),
    ("William Hill Championship", "Scottish Championship"), ("Premier Sports Cup", "Scottish League Cup"),
    ("Gallagher Premiership", "Premiership Rugby"), ("Gallagher PREM", "PREM Rugby"),
    ("Guinness Six Nations", "Six Nations"), ("Guinness PRO14", "PRO14"),
    ("Investec Champions Cup", "Champions Cup"), ("Heineken Champions Cup", "Champions Cup"),
    ("Betfred Super League", "Super League"), ("Betfred Challenge Cup", "Challenge Cup"),
    ("Vitality Blast", "T20 Blast"), ("Rothesay County Championship", "County Championship"),
    ("Vitality County Championship", "County Championship"), ("TATA IPL", "IPL"),
    ("LaLiga EA Sports", "LaLiga"), ("LaLiga Hypermotion", "LaLiga 2"), ("Roshn Saudi League", "Saudi Pro League"),
    ("Isuzu UTE A-League", "A-League"), ("HSBC SVNS", "SVNS"),
    ("Genesis Scottish Open", "Scottish Open"), ("Hero Dubai Desert Classic", "Dubai Desert Classic"),
    ("Mutua Madrid Open", "Madrid Open"), ("Texas Children's Houston Open", "Houston Open"),
    ("Audi FIS Ski World Cup", "FIS Ski World Cup"),
    ("Cricket Celebration Bowl", "Celebration Bowl"),  # Cricket Wireless; "Cricket" alone is the sport
]
# Title sponsors that go in front of an event's own name: "Edward Jones Big 12 Championship".
# Matched as written (capitals and all), and only before a capitalised word that isn't generic.
BRANDS = [
    # College events and bowls
    "Edward Jones", "Allstate", "AutoZone", "Bucked Up", "Chick-fil-A", "Isleta", "Sheraton", "Wasabi",
    "Live Oak Bank", "Iowa Corn", "MGM Springfield", "Baha Mar", "Capital One", "Goodyear", "Vrbo", "VRBO", "Cheez-It",
    "TaxSlayer", "Go Bowling", "Radiance Technologies", "SRS Distribution", "Kinder's", "Union Home Mortgage",
    "StaffDNA", "Scooter's Coffee", "TransPerfect", "DirecTV", "Valero", "Servpro", "SERVPRO", "Ethos", "Lockheed Martin", "EasyPost",
    "Easypost", "Snoop Dogg", "IS4S", "Bad Boy Mowers", "Jimmy Kimmel", "Tony the Tiger", "Dr Pepper", "AT&T",
    "Prudential", "Air Force Reserve", "Avocados From Mexico", "Freedom Mortgage", "The Onion", "Old El Paso",
    "Liberty Mutual", "JLab", "AWM", "T. Rowe Price", "State Farm",
    # Golf, tennis
    "WM", "Mutual of Omaha", "Rolex", "Mubadala", "Western & Southern", "Amgen", "Amundi", "KPMG",
    # UK, Europe and elsewhere
    "Sky Bet", "Gallagher", "Betfred", "cinch", "Vitality", "HSBC", "bp", "Rothesay", "Guinness", "Emirates",
    "Heineken", "Investec", "Vanarama", "Barclays", "Adobe", "Isuzu UTE", "William Hill", "Metro Bank",
    "BKT", "TotalEnergies", "Longines", "Repco", "WHOOP", "NTT",
]
# Words that are a name only with what's in front: a brand before one of these stays ("ReliaQuest
# Bowl", "Capital One Arena").
GENERIC = (r"Bowl|Series|Invitational|Classic|Championships?|Tournament|Cup|Open|Challenge|Showdown|Shootout|"
           r"Tip-?Off|Showcase|Games?|Finals?|Playoffs?|Stadium|Arena|Center|Centre|Field|Park|Dome|Coliseum|"
           r"Garden|Pro-Am|League|Trophy|Prize|Bracket|Event")
_EVENT_END = (r"bowl|game|classic|championship|cup|series|invitational|tournament|open|challenge|finals?|showcase|"
              r"shootout|tip-?off|playoffs?|quarterfinals?|semifinals?|showdown")
_TAIL = r"\s*,?\s+(?:presented|powered|sponsored|hosted)\s+by\s+"
# In a note anything after "presented by" goes; in other text only right after an event's name
# ("the Rose Bowl Game presented by Prudential"), not "a show hosted by Rich Eisen".
_TAIL_NOTE = re.compile(_TAIL + r".+?(?=\s*(?:$|[;|()]|\s[-–]\s))", re.I)
_TAIL_TEXT = re.compile(r"(\b(?:" + _EVENT_END + r")\b)" + _TAIL + r"[^,;:|()\n]+?(?=\s*(?:$|[,;:|().]|\s[-–]\s))", re.I)


def _alternation(names) -> str:
    return "|".join(re.escape(n) for n in sorted(set(names), key=len, reverse=True))


# ------------------------------------------------------------------ the user's list

# The Rules page shows the built-in list as lines, "Allstate" (a sponsor dropped
# before an event's name) or "Sky Bet Championship = EFL Championship" (a name replaced). Only the
# user's changes are saved, {"removed": [...], "added": [...]}, so sponsors added to the built-in
# list later reach them too, unless they removed one.


def line(text: str) -> str | None:
    """One entry written the standard way ("Sky Bet Championship = EFL Championship"), or None
    when it's empty or half a replacement."""
    text = " ".join(str(text or "").split())
    if "=" not in text:
        return text or None
    a, b = (" ".join(x.split()) for x in text.split("=", 1))
    return f"{a} = {b}" if a and b else None


def default_lines() -> list[str]:
    return [*BRANDS, *(f"{a} = {b}" for a, b in RENAMES)]


def bad_lines(text: str) -> list[str]:
    """Lines of `text` that say nothing usable: a replacement missing a side."""
    return [t.strip() for t in str(text or "").splitlines() if t.strip() and line(t) is None]


def changes_from_text(text: str) -> dict:
    """The saved form of the box's text: built-in lines it lacks, and lines it adds."""
    lines = list(dict.fromkeys(x for t in str(text or "").splitlines() if (x := line(t))))
    defaults = default_lines()
    have, built_in = set(lines), set(defaults)
    return {"removed": [d for d in defaults if d not in have], "added": [x for x in lines if x not in built_in]}


def sponsor_lines(values: dict) -> list[str]:
    """The list in use: the built-in one with the user's changes. Before there were changes, the
    old "Your own sponsors" (comma separated) are the additions."""
    changes = values.get("sponsor_changes")
    if isinstance(changes, dict):
        removed, added = set(changes.get("removed") or []), changes.get("added") or []
    else:
        removed, added = set(), str(values.get("own_sponsors") or "").split(",")
    lines = [d for d in default_lines() if d not in removed]
    return list(dict.fromkeys([*lines, *(x for a in added if (x := line(a)))]))


class Sponsors:
    """Takes sponsors out, by `lines` (as `default_lines` writes them; the built-in list when None).
    Sponsors match as written, capitals and all ("bp", not "BP"); replaced names ignore case."""

    def __init__(self, lines: list[str] | None = None):
        brands, renames = [], []
        for entry in default_lines() if lines is None else lines:
            if not (entry := line(entry)):
                continue
            if " = " in entry:
                renames.append(tuple(entry.split(" = ", 1)))
            else:
                brands.append(entry)
        # The brand, then a capitalised word (or number) that isn't generic: "Allstate Sugar Bowl".
        self._brand = re.compile(r"(?<![\w&'-])(?:" + _alternation(brands) + r")\s+(?=(?!(?i:" + GENERIC
                                 + r")\b)[A-Z0-9])") if brands else None
        # The plain name's last word, when the text says it too, goes with the match: "Gallagher
        # Premiership Rugby" -> "Premiership Rugby", not "Premiership Rugby Rugby".
        self._renames = [(re.compile(r"(?<![\w&'-])" + re.escape(a) + r"(?:\s+" + re.escape(b.split()[-1]) + r")?"
                                     + r"(?![\w&'-])", re.I), b) for a, b in renames]
        # Most texts have none of the names, so they're ruled out with one search.
        self._any_rename = re.compile(r"(?<![\w&'-])(?:" + _alternation(a for a, _ in renames) + ")", re.I) \
            if renames else None

    def _common(self, text: str) -> str:
        if self._any_rename and self._any_rename.search(text):
            for rx, plain in self._renames:
                text = rx.sub(plain, text)
        return self._brand.sub("", text) if self._brand else text

    def note(self, note: str | None) -> str | None:
        if not note:
            return note
        return self._common(_TAIL_NOTE.sub("", note)).strip() or note

    def text(self, text):
        """For the |nosponsor filter: any text, a description included."""
        if not isinstance(text, str) or not text:
            return text
        return self._common(_TAIL_TEXT.sub(r"\1", text))
