"""Streaming XMLTV parser that turns a source into normalized channels and programmes.

XMLTV files can be hundreds of MB, so this walks the file with iterparse and frees
each element once it has been read. Programmes are only kept for the channel ids
the caller asks for.

A normalized programme is a plain dict:
    title, sub_title, desc, categories[], keywords[]
    season, episode (1-based ints), part, xmltv_ns, onscreen, dd_progid
    original_air_date ("YYYY-MM-DD"), year
    previously_shown (bool), previously_shown_date, is_new, is_live, is_premiere
    icon, rating, rating_system, star_rating, credits {role: [names]}, country, language
"""

from __future__ import annotations

import gzip
import io
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lxml import etree

_TIME_RE = re.compile(r"^\s*(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?\s*([+-]\d{2}:?\d{2}|[A-Z]{1,4})?\s*$")


def parse_xmltv_time(value: str | None, offset_minutes: int = 0) -> int | None:
    """'20261203193000 +0100' -> UTC epoch seconds. Missing zone = UTC."""
    if not value:
        return None
    m = _TIME_RE.match(value)
    if not m:
        return None
    year, month, day, hour, minute, second, tz = m.groups()
    try:
        dt = datetime(
            int(year), int(month or 1), int(day or 1), int(hour or 0), int(minute or 0), int(second or 0),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    if tz and tz[0] in "+-":
        tz = tz.replace(":", "")
        sign = 1 if tz[0] == "+" else -1
        dt -= sign * timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5]))
    dt -= timedelta(minutes=offset_minutes)
    return int(dt.timestamp())


def parse_xmltv_ns(value: str) -> tuple[int | None, int | None, int | None]:
    """xmltv_ns is zero-based 'season.episode.part', each optionally '/total'."""
    parts = (value or "").replace(" ", "").split(".")

    def num(i: int) -> int | None:
        if i >= len(parts):
            return None
        head = parts[i].split("/")[0]
        return int(head) + 1 if head.isdigit() else None

    return num(0), num(1), num(2)


_ONSCREEN_PATTERNS = [
    re.compile(r"S(?:eason)?\s*(\d{1,4})\s*[,.\- ]*E(?:p(?:isode)?)?\s*(\d{1,5})", re.I),
    re.compile(r"\b(\d{1,3})x(\d{1,4})\b", re.I),
]
_EPISODE_ONLY = re.compile(r"^\s*(?:E|Ep|Episode)\s*(\d{1,5})\s*$", re.I)


def parse_onscreen(value: str) -> tuple[int | None, int | None]:
    for pat in _ONSCREEN_PATTERNS:
        m = pat.search(value or "")
        if m:
            return int(m.group(1)), int(m.group(2))
    m = _EPISODE_ONLY.match(value or "")
    if m:
        return None, int(m.group(1))
    return None, None


def _parse_date(value: str | None) -> tuple[str | None, int | None]:
    """XMLTV <date> is YYYY, YYYYMM or YYYYMMDD (sometimes with time)."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) >= 8:
        y, mo, d = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
        try:
            datetime(y, mo, d)
            return f"{y:04d}-{mo:02d}-{d:02d}", y
        except ValueError:
            return None, y
    if len(digits) >= 4:
        return None, int(digits[:4])
    return None, None


@dataclass
class ParsedChannel:
    xmltv_id: str
    names: list[str] = field(default_factory=list)
    icon: str | None = None


@dataclass
class ParseResult:
    channels: list[ParsedChannel] = field(default_factory=list)
    programmes: int = 0
    kept: int = 0
    data_start: int | None = None
    data_end: int | None = None
    complete: bool = False  # the file ends with </tv>; a download cut off partway doesn't
    scheduled: set[str] = field(default_factory=set)  # channels with at least one programme


def _text(el) -> str | None:
    if el is None:
        return None
    t = "".join(el.itertext()).strip()
    return t or None


def _first_text(prog, tag: str) -> str | None:
    """First non-empty child text, preferring English when several languages exist."""
    best = None
    for child in prog.iterfind(tag):
        t = _text(child)
        if not t:
            continue
        lang = (child.get("lang") or "").lower()
        if lang.startswith("en"):
            return t
        if best is None:
            best = t
    return best


_TINY_LETTER = re.compile(r"(?:MODIFIER LETTER|SUPERSCRIPT LATIN|LATIN LETTER) (?:SMALL |CAPITAL )+(?:LETTER )?([A-Z])$")
_TAG_FLAGS = {"live": "is_live", "new": "is_new", "premiere": "is_premiere"}


def _tiny_letter(ch: str) -> str | None:
    """'ᴸ' -> 'L', 'ᶦ' -> 'i'; None for anything that isn't a superscript or small-capital letter."""
    m = _TINY_LETTER.search(unicodedata.name(ch, ""))
    return m.group(1) if m else None


def split_title_tags(title: str | None) -> tuple[str | None, list[str]]:
    """Some guides decorate titles with tiny letters: 'First Take ᴸᶦᵛᵉ'. Returns the clean title and
    the decoded tags in lower case, e.g. ('First Take', ['live'])."""
    if not title:
        return title, []
    words = title.split()
    tags: list[str] = []
    while len(words) > 1:
        decoded = [_tiny_letter(ch) for ch in words[-1]]
        if not all(decoded):
            break
        tags.insert(0, "".join(decoded).lower())
        words.pop()
    return (" ".join(words) if tags else title), tags


# An episode number leading the description: "S25 E40 Jason Bateman; …", "S3E5 - …".
_DESC_EPISODE = re.compile(r"^\s*S(\d{1,4})\s*E(\d{1,4})\b[\s:.\-–|]*", re.I)


def normalize_programme(prog, start: int | None = None) -> dict:
    """Read one <programme> element into the normalized dict. `start` (epoch seconds) lets a
    <date> that's only the day it airs be told from a real original air date."""
    data: dict = {}
    data["title"] = _first_text(prog, "title")
    data["sub_title"] = _first_text(prog, "sub-title")
    descs = [t for t in (_text(d) for d in prog.iterfind("desc")) if t]
    data["desc"] = max(descs, key=len) if descs else None

    cats: list[str] = []
    for c in prog.iterfind("category"):
        t = _text(c)
        if t and t not in cats:
            cats.append(t)
    data["categories"] = cats
    data["keywords"] = [t for t in (_text(k) for k in prog.iterfind("keyword")) if t]

    season = episode = part = None
    for en in prog.iterfind("episode-num"):
        system = (en.get("system") or "").lower()
        value = _text(en) or ""
        if system == "xmltv_ns":
            data["xmltv_ns"] = value
            s, e, p = parse_xmltv_ns(value)
            season = season or s
            episode = episode or e
            part = part or p
        elif system == "onscreen" or system == "sxxexx":
            data["onscreen"] = value
            s, e = parse_onscreen(value)
            season = season or s
            episode = episode or e
        elif system == "dd_progid":
            data["dd_progid"] = value
    if not (season or episode) and data["desc"] and (m := _DESC_EPISODE.match(data["desc"])):
        # EPGenius: "S25 E40 Jason Bateman; David Sedaris; Maggie Rose Actor Jason Bateman; …"
        season, episode = int(m[1]), int(m[2])
        data["desc"] = data["desc"][m.end():] or None
    data["season"], data["episode"], data["part"] = season, episode, part

    air_date, year = _parse_date(_text(prog.find("date")))
    ps = prog.find("previously-shown")
    if (air_date and ps is not None and not ps.get("start") and start is not None
            and air_date == datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%d")):
        # EPG Guru (Gracenote) dates a repeat with the day it airs: not when it first aired.
        air_date = year = None
    data["original_air_date"], data["year"] = air_date, year

    data["previously_shown"] = ps is not None
    if ps is not None and ps.get("start"):
        ps_date, _ = _parse_date(ps.get("start"))
        data["previously_shown_date"] = ps_date
        if not data["original_air_date"] and ps_date:
            data["original_air_date"] = ps_date
    data["is_new"] = prog.find("new") is not None
    data["is_live"] = prog.find("live") is not None
    data["is_premiere"] = prog.find("premiere") is not None
    data["title"], tags = split_title_tags(data["title"])
    for tag in tags:
        if tag in _TAG_FLAGS:
            data[_TAG_FLAGS[tag]] = True

    icon = prog.find("icon")
    data["icon"] = icon.get("src") if icon is not None and icon.get("src") else None
    if not data["icon"]:
        for img in prog.iterfind("image"):
            src = _text(img)
            if src:
                data["icon"] = src
                break

    rating = prog.find("rating")
    if rating is not None:
        data["rating"] = _text(rating.find("value"))
        data["rating_system"] = rating.get("system")
    star = prog.find("star-rating")
    if star is not None:
        data["star_rating"] = _text(star.find("value"))

    credits_el = prog.find("credits")
    if credits_el is not None:
        credits: dict[str, list[str]] = {}
        for person in credits_el:
            if not isinstance(person.tag, str):
                continue
            name = _text(person)
            if name:
                credits.setdefault(person.tag, []).append(name)
        if credits:
            data["credits"] = credits

    data["country"] = _first_text(prog, "country")
    data["language"] = _first_text(prog, "language")
    # Drop empties to keep rows small.
    return {k: v for k, v in data.items() if v not in (None, "", [], {}, False)}


def open_maybe_gzip(path: Path) -> io.BufferedIOBase:
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic == b"\x1f\x8b":
        return gzip.open(path, "rb")  # type: ignore[return-value]  # closes its file (GzipFile(fileobj=) doesn't)
    return open(path, "rb")


class _TailReader:
    """A file being read, remembering how it ends: a download cut off partway stops mid-programme
    instead of with </tv>, and lxml's recover mode reads it without complaint."""

    def __init__(self, f):
        self.f = f
        self.tail = b""

    def read(self, n: int = -1) -> bytes:
        data = self.f.read(n)
        if data:
            self.tail = (self.tail + data)[-256:]
        return data


def parse_file(
    path: Path,
    wanted_ids: set[str] | None,
    on_programme: Callable[[str, int, int, dict], None],
    offset_minutes: int = 0,
    window: tuple[int, int] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> ParseResult:
    """Parse `path`, calling on_programme(xmltv_id, start, stop, data) for kept programmes.

    wanted_ids=None keeps nothing (channel list only); window limits kept programmes by time.
    Raises ValueError when the file is not usable XMLTV.
    """
    result = ParseResult()
    seen_root = False
    size = path.stat().st_size
    with open_maybe_gzip(path) as fh:
        raw = getattr(fh, "fileobj", fh)  # the file on disk, also under gzip, so progress is by file size
        reader = _TailReader(fh)
        ctx = etree.iterparse(
            reader, events=("start", "end"), recover=True, huge_tree=True, resolve_entities=False, no_network=True
        )
        for event, el in ctx:
            if event == "start":
                if not seen_root:
                    if el.tag != "tv":
                        raise ValueError(f"Not an XMLTV file (root element is <{el.tag}>)")
                    seen_root = True
                continue
            if el.tag == "channel" and el.getparent() is not None and el.getparent().tag == "tv":
                cid = el.get("id")
                if cid:
                    names = [t for t in (_text(d) for d in el.iterfind("display-name")) if t]
                    icon = el.find("icon")
                    result.channels.append(
                        ParsedChannel(cid, list(dict.fromkeys(names)), icon.get("src") if icon is not None else None)
                    )
                _free(el)
            elif el.tag == "programme":
                result.programmes += 1
                if on_progress and result.programmes % 5000 == 0:
                    on_progress(raw.tell(), size)
                start = parse_xmltv_time(el.get("start"), offset_minutes)
                stop = parse_xmltv_time(el.get("stop"), offset_minutes)
                if start is not None:
                    result.data_start = start if result.data_start is None else min(result.data_start, start)
                    result.data_end = (
                        (stop or start) if result.data_end is None else max(result.data_end, stop or start)
                    )
                cid = el.get("channel")
                if cid:
                    result.scheduled.add(cid)
                keep = (
                    wanted_ids is not None
                    and cid in wanted_ids
                    and start is not None
                    and (window is None or ((stop or start) > window[0] and start < window[1]))
                )
                if keep:
                    on_programme(cid, start, stop or 0, normalize_programme(el, start))
                    result.kept += 1
                _free(el)
    if not seen_root:
        raise ValueError("File is empty or not XML")
    result.complete = reader.tail.rstrip().endswith(b"</tv>")
    return result


def _free(el) -> None:
    el.clear()
    parent = el.getparent()
    if parent is not None:
        while el.getprevious() is not None:
            del parent[0]


def fill_missing_stops(programmes: Iterable[tuple[int, int, dict]], default_minutes: int = 30):
    """Programmes without a stop time end when the next one starts."""
    items = sorted(programmes, key=lambda p: p[0])
    out = []
    for i, (start, stop, data) in enumerate(items):
        if not stop or stop <= start:
            nxt = items[i + 1][0] if i + 1 < len(items) else None
            stop = nxt if nxt and nxt > start else start + default_minutes * 60
        out.append((start, stop, data))
    return out
