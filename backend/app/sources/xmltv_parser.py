"""Streaming XMLTV parser that turns a source into normalized channels and programmes.

XMLTV files can be gigabytes, and a source's mapped channels are usually a tiny share of it, so
UTF-8 files are searched as raw text and only the wanted channels' programmes are parsed as XML
(other encodings go through lxml's iterparse). Programmes are only kept for the channel ids the
caller asks for.

A normalized programme is a plain dict:
    title, sub_title, desc, categories[], keywords[]
    season, episode (1-based ints), part, xmltv_ns, onscreen, dd_progid
    original_air_date ("YYYY-MM-DD"), year
    previously_shown (bool), previously_shown_date, is_new, is_live, is_premiere
    icon, rating, rating_system, star_rating, credits {role: [names]}, country, language
"""

from __future__ import annotations

import contextlib
import gzip
import html
import io
import queue
import re
import threading
import zlib
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lxml import etree

_TIME_RE = re.compile(r"^\s*(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?\s*([+-]\d{2}:?\d{2}|[A-Za-z]{1,5})?\s*$")
# Zones by name, which XMLTV allows ("20260405180000 EST"): minutes from UTC. Where a name is used in
# several countries, the one guides are likeliest to mean. An unknown name counts as UTC.
_ZONES = {
    "UTC": 0, "GMT": 0, "Z": 0, "WET": 0, "WEST": 60, "BST": 60, "IST": 330, "CET": 60, "CEST": 120, "MET": 60,
    "MEST": 120, "EET": 120, "EEST": 180, "MSK": 180, "SAST": 120, "JST": 540, "KST": 540, "HKT": 480, "SGT": 480,
    "NST": -210, "NDT": -150, "AST": -240, "ADT": -180, "EST": -300, "EDT": -240, "CST": -360, "CDT": -300,
    "MST": -420, "MDT": -360, "PST": -480, "PDT": -420, "AKST": -540, "AKDT": -480, "HST": -600,
    "AWST": 480, "ACST": 570, "ACDT": 630, "AEST": 600, "AEDT": 660, "NZST": 720, "NZDT": 780,
}


def parse_xmltv_time(value: str | None, offset_minutes: int = 0) -> int | None:
    """'20261203193000 +0100' or '… CET' -> UTC epoch seconds. Missing or unknown zone = UTC."""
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
    elif tz:
        dt -= timedelta(minutes=_ZONES.get(tz.upper(), 0))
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
    late_channels: bool = False  # channels listed after programmes began (see parse_file's on_channels)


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
        if t and t not in cats and not t.isdecimal():  # "178": a provider's own code, which says nothing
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


class _ReadAhead:
    """Reads (and unzips) the next pieces of a file on another thread while the current one is
    being scanned: zlib and file reads let other Python threads run, so this uses a second core."""

    PIECES = 2  # read ahead at most this many CHUNKs

    def __init__(self, pieces: Iterator[bytes]):
        self.source = pieces
        self.pieces: queue.Queue = queue.Queue(self.PIECES)
        self.stop = threading.Event()
        self.buf = b""
        self.done = False
        self.thread = threading.Thread(target=self._run, name="xmltv-read-ahead", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            for data in self.source:
                if self.stop.is_set():
                    return
                self._put(data)
            self._put(b"")
        except BaseException as exc:  # noqa: BLE001 - handed to the reader, e.g. a cut-off gzip's EOFError
            self._put(exc)

    def _put(self, item) -> None:
        while not self.stop.is_set():
            try:
                self.pieces.put(item, timeout=0.5)
                return
            except queue.Full:
                continue

    def read(self, n: int = -1) -> bytes:
        while not self.buf and not self.done:
            item = self.pieces.get()
            if isinstance(item, BaseException):
                self.done = True
                raise item
            if not item:
                self.done = True
            self.buf = item
        if n < 0 or n >= len(self.buf):
            out, self.buf = self.buf, b""
        else:
            out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def close(self) -> None:
        self.stop.set()
        self.thread.join()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _file_pieces(f) -> Iterator[bytes]:
    while data := f.read(CHUNK):
        yield data


def _gunzip_pieces(f) -> Iterator[bytes]:
    """A gzip file unzipped in big steps (gzip.open works in 128 KB ones, each needing Python's
    lock, which the scanner holds through long searches). Several gzip members follow on."""
    d = zlib.decompressobj(31)
    pending = b""
    size = 0
    while True:
        if not pending:
            pending = f.read(4 << 20)
            if not pending:
                if not d.eof:
                    raise EOFError("Compressed file ended before the end-of-stream marker was reached")
                return
        if d.eof:  # the next member, unless what follows is padding
            if not pending.strip(b"\x00"):
                pending = b""
                continue
            d = zlib.decompressobj(31)
        out = d.decompress(pending, CHUNK)
        pending = d.unconsumed_tail or d.unused_data
        size += len(out)
        if size > MAX_UNPACKED:
            raise ValueError(f"{NOT_A_GUIDE}it unpacks to more than {MAX_UNPACKED >> 30} GB")
        if out:
            yield out


class _TailReader:
    """A file being read, remembering how it ends: a download cut off partway stops mid-programme
    instead of with </tv>, and lxml's recover mode reads it without complaint."""

    def __init__(self, f):
        self.f = f
        self.tail = b""

    def read(self, n: int = -1) -> bytes:
        data = self.f.read(n)
        if data:
            self.tail = (self.tail + data[-256:])[-256:]
        return data


class _Replay:
    """A stream whose first bytes were already read: gives them back first."""

    def __init__(self, head: bytes, f):
        self.head, self.f = head, f

    def read(self, n: int = -1) -> bytes:
        if not self.head:
            return self.f.read(n)
        if n < 0 or n >= len(self.head):
            out, self.head = self.head, b""
        else:
            out, self.head = self.head[:n], self.head[n:]
        return out


MAX_UNPACKED = 8 << 30  # the biggest guides unpack to about 1 GB
MAX_GAP = 64 << 20  # between the end of one channel or programme and the next
MAX_CHANNELS = 200_000
NOT_A_GUIDE = "The file isn't a usable guide: "


class _Limited:
    """A stream for lxml, which keeps in memory whatever isn't a finished channel or programme:
    stops when there's too much of it. `seen()` is called for each finished one."""

    def __init__(self, f):
        self.f = f
        self.since = 0

    def seen(self) -> None:
        self.since = 0

    def read(self, n: int = -1) -> bytes:
        data = self.f.read(n)
        self.since += len(data)
        _check_gap(self.since)
        return data


def _check_gap(size: int) -> None:
    if size > MAX_GAP:
        raise ValueError(f"{NOT_A_GUIDE}it goes on for over {MAX_GAP >> 20} MB without a channel or programme")


CHUNK = 8 << 20  # how much of a file the byte scanner looks at at a time


def _parser() -> etree.XMLParser:
    return etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False, no_network=True)


def _root_tag(head: bytes) -> str | None:
    """The first element's tag, past any declaration, comments and DOCTYPE."""
    p = etree.XMLPullParser(events=("start",), recover=True, huge_tree=True, resolve_entities=False, no_network=True)
    for i in range(0, len(head), 1 << 16):
        p.feed(head[i : i + (1 << 16)])
        for _, el in p.read_events():
            return el.tag
    return None


_DECLARED = re.compile(rb"""\s*<\?xml[^>]*?encoding\s*=\s*["']([\w.:-]+)""")


def _is_utf8(head: bytes) -> bool:
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16
        return False
    m = _DECLARED.match(head.removeprefix(b"\xef\xbb\xbf"))
    return m is None or m[1].lower() in (b"utf-8", b"utf8", b"us-ascii", b"ascii")


class _Reading:
    """What both ways of reading a file share: the result so far, the channels whose programmes
    are kept, and times already parsed (most start and stop times repeat across channels)."""

    def __init__(self, wanted, on_programme, offset_minutes, window, on_channels):
        self.result = ParseResult()
        self.wanted = wanted
        self.on_programme = on_programme
        self.offset = offset_minutes
        self.window = window
        self.on_channels = on_channels
        self.told = on_channels is None
        self.times: dict = {}

    def time(self, value) -> int | None:
        """Parsed once per distinct value; `value` is the attribute as text or as raw bytes."""
        try:
            return self.times[value]
        except KeyError:
            text = value.decode("utf-8", "replace") if isinstance(value, bytes) else value
            t = self.times[value] = parse_xmltv_time(text, self.offset) if text else None
            return t

    def channel(self, el) -> None:
        cid = el.get("id")
        if not cid:
            return
        if self.told and self.on_channels is not None:
            self.result.late_channels = True
        if len(self.result.channels) >= MAX_CHANNELS:
            raise ValueError(f"{NOT_A_GUIDE}it lists more than {MAX_CHANNELS:,} channels")
        names = [t for t in (_text(d) for d in el.iterfind("display-name")) if t]
        icon = el.find("icon")
        self.result.channels.append(
            ParsedChannel(cid, list(dict.fromkeys(names)), icon.get("src") if icon is not None else None)
        )

    def channels_done(self) -> None:
        """Hand the channel list over before the first programme; it may add channels to keep."""
        if self.told:
            return
        self.told = True
        more = self.on_channels(list(self.result.channels))
        if more is not None:
            self.wanted = set(more)

    def span(self, start: int | None, end: int | None) -> None:
        r = self.result
        if start is not None:
            r.data_start = start if r.data_start is None else min(r.data_start, start)
        if end is not None:
            r.data_end = end if r.data_end is None else max(r.data_end, end)

    def keep(self, el) -> None:
        """A programme of a wanted channel: hand it over if it's in the window."""
        start, stop = self.time(el.get("start")), self.time(el.get("stop"))
        w = self.window
        if start is not None and (w is None or ((stop or start) > w[0] and start < w[1])):
            self.on_programme(el.get("channel"), start, stop or 0, normalize_programme(el, start))
            self.result.kept += 1


def parse_file(
    path: Path,
    wanted_ids: set[str] | None,
    on_programme: Callable[[str, int, int, dict], None],
    offset_minutes: int = 0,
    window: tuple[int, int] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    on_channels: Callable[[list[ParsedChannel]], set[str] | None] | None = None,
) -> ParseResult:
    """Parse `path`, calling on_programme(xmltv_id, start, stop, data) for kept programmes.

    wanted_ids=None keeps nothing (channel list only); window limits kept programmes by time.
    on_channels(channels) is called once the channel list has been read, before any programme
    (XMLTV lists channels first); a set it returns replaces wanted_ids. Channels listed after
    programmes set the result's late_channels.
    Raises ValueError when the file is not usable XMLTV.
    """
    reading = _Reading(wanted_ids, on_programme, offset_minutes, window, on_channels)
    size = path.stat().st_size
    with contextlib.ExitStack() as stack:
        raw = stack.enter_context(open(path, "rb"))  # progress is by the file on disk, also when gzipped
        gzipped = raw.read(2) == b"\x1f\x8b"
        raw.seek(0)

        def progress() -> None:
            if on_progress:
                on_progress(raw.tell(), size)

        ahead = stack.enter_context(_ReadAhead(_gunzip_pieces(raw) if gzipped else _file_pieces(raw)))
        reader = _TailReader(ahead)
        head = reader.read(CHUNK)
        root = _root_tag(head)
        while root is None and (more := reader.read(CHUNK)):  # a long prolog (comments, DOCTYPE)
            head += more
            _check_gap(len(head))
            root = _root_tag(head)
        if root is None:
            raise ValueError("File is empty or not XML")
        if root != "tv":
            raise ValueError(f"Not an XMLTV file (root element is <{root}>)")
        if _is_utf8(head):
            _scan(reader, head, reading, progress)
        else:
            _parse_tree(_Replay(head, reader), reading, progress)
    reading.channels_done()  # a file without programmes
    result = reading.result
    result.complete = reader.tail.rstrip().endswith(b"</tv>")
    return result


# The byte scanner. Nearly every programme in a big source is for a channel nobody mapped, so
# building XML for each one (what lxml does) is wasted work: instead the text is searched for
# programme start tags, whose attributes give every programme's channel and times, and only
# programmes of wanted channels are parsed as XML.
_END = b"</programme>"
_TAG = re.compile(rb"<programme(\s[^>]*)>")  # a start tag's attributes, with the space before them
_QUICK = {name: re.compile(rb" " + name + rb'="([^"]*)"') for name in (b"channel", b"start", b"stop")}
_ATTR = re.compile(rb"""([\w:.-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_CHANNEL_EL = re.compile(rb"<channel\b[^>]*?/>|<channel\b.*?</channel>", re.S)


def _attrs(tags: list[bytes]) -> tuple[list[bytes], list[bytes], list[bytes]]:
    """channel, start and stop of each programme (b"" where missing), however they're quoted."""
    chs, sts, sps = [], [], []
    for tag in tags:
        a = {k: v1 or v2 for k, v1, v2 in _ATTR.findall(tag)}
        chs.append(a.get(b"channel", b""))
        sts.append(a.get(b"start", b""))
        sps.append(a.get(b"stop", b""))
    return chs, sts, sps


def _attr_text(value: bytes) -> str:
    text = value.decode("utf-8", "replace")
    return html.unescape(text) if "&" in text else text


def _scan(reader, head: bytes, reading: _Reading, progress: Callable[[], None]) -> None:
    parser = _parser()
    ids: dict[bytes, str] = {}  # channel attributes as written -> as text

    def text(v: bytes) -> str:
        try:
            return ids[v]
        except KeyError:
            t = ids[v] = _attr_text(v)
            return t

    result = reading.result
    buf, data = head, head
    while True:
        if data:  # cut after the last complete element, and keep the rest for the next round
            cut = buf.rfind(_END)
            cut = max(cut, buf.rfind(b"</channel>", max(cut, 0)))  # only after it: the whole buffer is slow
            if cut < 0:
                data = reader.read(CHUNK)
                buf += data
                _check_gap(len(buf))
                continue
            cut = buf.index(b">", cut) + 1
            chunk, buf = buf[:cut], buf[cut:]
        else:
            chunk, buf = buf, b""

        if b"<channel" in chunk:
            for m in _CHANNEL_EL.finditer(chunk):
                el = etree.fromstring(m.group(), parser)
                if el is not None:
                    reading.channel(el)
        tags = _TAG.findall(chunk)
        if tags:
            reading.channels_done()
            result.programmes += len(tags)
            joined = b"".join(tags)
            chs, sts = _QUICK[b"channel"].findall(joined), _QUICK[b"start"].findall(joined)
            sps = _QUICK[b"stop"].findall(joined)
            if len(chs) != len(tags) or len(sts) != len(tags):  # other quoting or spacing
                chs, sts, sps = _attrs(tags)
            starts = {reading.time(v) for v in set(sts)} - {None}
            if starts:
                ends = ({reading.time(v) for v in set(sps)} - {None}) | starts
                reading.span(min(starts), max(ends))
            present = set(chs) - {b""}
            result.scheduled.update(text(v) for v in present)
            wanted = reading.wanted
            hits = [v for v in present if text(v) in wanted] if wanted else []
            if hits:
                alts = b"|".join(map(re.escape, sorted(hits, key=len, reverse=True)))
                find = re.compile(rb"<programme\b[^>]*?\schannel\s*=\s*(?:\"(?:" + alts + rb")\"|'(?:" + alts + rb")')")
                for m in find.finditer(chunk):
                    tag_end = chunk.find(b">", m.end())
                    if chunk[tag_end - 1 : tag_end] == b"/":
                        end = tag_end + 1
                    else:
                        end = chunk.find(_END, tag_end)
                        end = len(chunk) if end < 0 else end + len(_END)  # cut off: whatever arrived
                    el = etree.fromstring(chunk[m.start() : end], parser)
                    if el is not None:
                        reading.keep(el)
        progress()
        if not data:
            return
        data = reader.read(CHUNK)
        buf += data


def _parse_tree(stream, reading: _Reading, progress: Callable[[], None]) -> None:
    """lxml reading every programme: for files the byte scanner can't search (not UTF-8)."""
    result = reading.result
    stream = _Limited(stream)
    ctx = etree.iterparse(stream, events=("end",), tag=("channel", "programme"), recover=True, huge_tree=True,
                          resolve_entities=False, no_network=True)
    for _, el in ctx:
        stream.seen()
        if el.tag == "programme":
            reading.channels_done()
            result.programmes += 1
            if result.programmes % 5000 == 0:
                progress()
            start = reading.time(el.get("start"))
            if start is not None:
                reading.span(start, reading.time(el.get("stop")) or start)
            cid = el.get("channel")
            if cid:
                result.scheduled.add(cid)
                if reading.wanted and cid in reading.wanted:
                    reading.keep(el)
        elif el.getparent() is not None and el.getparent().tag == "tv":
            reading.channel(el)
        _free(el)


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
