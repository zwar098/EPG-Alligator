"""Suggest which source channel feeds each Dispatcharr channel.

Matching works in three passes for each channel:

1. Exact ids. The guide entry Dispatcharr already had assigned (the channel's `epg_hint`) is the
   strongest signal: when that entry's source is also one of ours, its tvg_id is used as-is. The
   hint's tvg_id and the channel's own tvg_id are then looked up in every other source.
2. Station ids. Some sources write ids as "Name(NETWORK)(STATION).us" (e.g. "KGO(ABC)(KGO).us"), so
   the channel's ids and the call signs in its name ("kgo.us", "(KGO)") are compared with the
   station in the last bracket, then with the name at the front. When only feeds of one channel
   are left ("ACCNetwork(ACC)" and "ACCNetwork(ACCSD)"), the plain one is taken.
3. Names. Sources still without a hit are searched by name, using the channel's name, call
   signs in brackets, the hint's name, and the names of the channels found in pass 1 (which turns
   a vague "ABC" into "WCVB"; a leading channel number such as "219 FS1" is dropped). Numbers
   must agree ("Fox Sports 1" never matches "Fox Sports 2"), placeholder entries are skipped, a known country rules out other countries' feeds
   (the country of the hint's or channel's id, else the one most of its exact-id hits and
   existing mappings have: "USANetwork(USA).us" rules out "USANetwork(USA).ca"). A tie goes to
   the channel spelled the same ("BBC One London", not "BBC One London HD"), else the copy closest
   in quality, except for network names every affiliate carries ("ABC"). One that nothing breaks
   is left unmapped: no data beats the wrong channel's data. Names too short to compare ("E4",
   "Channel 4") must be the same, and when nothing fits, a country at the end of the name is left
   off ("ESPN 2 AU").

`explain` says in words what this came to for each source, for the Channels page. It asks the same
functions, so it can't disagree with them.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz import fuzz, process
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import ChannelMapping, OutputChannel, Source, SourceChannel

_TAGS = re.compile(
    r"\b(hd|fhd|uhd|sd|4k|hevc|h265|1080p?|720p?|backup|east|feed|raw|vip|channel|network|tv)\b|"
    r"^\s*[a-z]{2,3}\s*[:|\-]\s*|\([a-z]{2,3}\)|\[[^\]]*\]",
    re.I,
)
_PLACEHOLDER = re.compile(r"^(dummy|placeholder)", re.I)
_COUNTRY = re.compile(r"\.([a-z]{2})$", re.I)
_NOT_COUNTRIES = {"tv"}
_BRACKETED = re.compile(r"\(([^()]{4,})\)")
_DIGITS = re.compile(r"\d+")
_CALL_SIGN = re.compile(r"\(([A-Z][A-Z0-9-]{2,7})\)")  # "FOX - Boston, MA (WFXT)"
_CHANNEL_NUMBER = re.compile(r"^\s*\d{3,}(?:\s*[.|:\-]\s*|\s+)(?=\D)")  # "219 FS1", "242 | USA"
_PREFIX = re.compile(r"^\s*[a-z]{2,3}\s*[:|\-]\s*", re.I)
_QUALITY = re.compile(r"\b(hd|fhd|uhd|sd|4k|hevc|h265|1080p?|720p?|backup|raw|vip)\b", re.I)
# Names many different stations go by: how one is spelled says nothing about which it is.
_NETWORKS = {"abc", "cbs", "nbc", "fox", "cw", "thecw", "pbs", "mynetwork", "mynetworktv", "mytv", "telemundo", "univision",
             "unimas", "ctv", "cbc", "global", "citytv"}
# A country at the end of a channel's name. Not "CA" or "IN", which are American states too.
_NAME_COUNTRY = re.compile(r"\s+\(?(?:(?P<code>AU|UK|GB|US|USA|NZ|IE)|(?P<name>(?i:Australia|United Kingdom|India|Canada|New Zealand|"
                           r"Ireland|South Africa)))\)?(?=(?:\s+(?i:f?hd|sd|uhd|4k))?\s*$)")
_COUNTRY_CODES = {"gb": "uk", "usa": "us", "australia": "au", "united kingdom": "uk", "india": "in", "canada": "ca",
                  "new zealand": "nz", "ireland": "ie", "south africa": "za"}
BARE_ALIKE = 95  # how alike a name must be to the channel's without its country
_FEED = re.compile(r"(hd|sd|uhd|4k|alt)\d*$")


def _key(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _id_keys(xmltv_id: str) -> tuple[str, str | None]:
    """'WBTS-CD(NBC)(WBTSCD).us' -> ('wbtscd', 'wbtscd'): the name in front and the station."""
    base = re.sub(r"\.[a-z]{2,3}$", "", xmltv_id, flags=re.I)
    brackets = re.findall(r"\(([^()]*)\)", base)
    return _key(base.split("(")[0]), (_key(brackets[-1]) or None) if brackets else None


def compact_name(name: str) -> str:
    """'US: ESPN 2 HD' -> 'espn2'."""
    n = _TAGS.sub(" ", name or "").lower()
    n = n.replace("&", "and").replace("+", "plus")
    return re.sub(r"[^a-z0-9]", "", n)


def _spelled(name: str) -> str:
    """'IN: Colors HD' -> 'colorshd': the name as it is, without a country in front."""
    return _key(_PREFIX.sub("", _CHANNEL_NUMBER.sub("", name or "")).replace("&", "and").replace("+", "plus"))


def _plain(name: str) -> str:
    """'Channel 4 HD' -> 'channel4': the same without its quality."""
    return _spelled(_QUALITY.sub(" ", _PREFIX.sub("", _CHANNEL_NUMBER.sub("", name or ""))))


def _quality(name: str) -> int:
    """0 plain or SD, 1 HD, 2 4K."""
    if re.search(r"\b(?:uhd|4k)\b", name or "", re.I):
        return 2
    return int(bool(re.search(r"\b(?:f?hd|1080p?|720p?)\b", name or "", re.I)))


def country_of(xmltv_id: str | None) -> str | None:
    """'ESPN.us' -> 'us'. Ids without a two-letter suffix have no country."""
    m = _COUNTRY.search(xmltv_id or "")
    c = m.group(1).lower() if m else None
    return None if c in _NOT_COUNTRIES else c


def _id_name(xmltv_id: str) -> str:
    return compact_name(re.sub(r"\.[a-z]{2,3}$", "", xmltv_id, flags=re.I))


def _same_url(a: str | None, b: str | None) -> bool:
    norm = lambda u: (u or "").strip().rstrip("/").lower()  # noqa: E731
    return bool(a and b) and norm(a) == norm(b)


class CandidateIndex:
    """A source's channels with their names pre-normalized for fast lookup."""

    def __init__(self, candidates: list[SourceChannel]):
        self.candidates = [c for c in candidates if not _PLACEHOLDER.match(c.xmltv_id)]
        self.by_id = {c.xmltv_id.lower(): c for c in self.candidates}
        self.names: list[str] = []
        self.owner: list[int] = []
        self.plain: dict[str, list[int]] = {}  # _plain names, for ones too short to compare
        self.words: dict[str, set[int]] = {}  # words of 4+ characters -> candidates, for call signs
        self.stations: dict[str, list[int]] = {}  # "KGO(ABC)(KGO).us" -> "kgo"
        self.leads: dict[str, list[int]] = {}  # ... and the name in front, also "kgo"
        for i, c in enumerate(self.candidates):
            lead, station = _id_keys(c.xmltv_id)
            if station:
                self.stations.setdefault(station, []).append(i)
            if lead:
                self.leads.setdefault(lead, []).append(i)
            for n in c.names or [c.xmltv_id]:
                cn = compact_name(n)
                if cn:
                    self.names.append(cn)
                    self.owner.append(i)
                if (p := _plain(n)) and i not in self.plain.setdefault(p, []):
                    self.plain[p].append(i)
                for w in re.findall(r"[a-z0-9]{4,}", n.lower()):
                    self.words.setdefault(w, set()).add(i)

    def by_ids(self, ids: Iterable[str]) -> SourceChannel | None:
        return next((self.by_id[i.lower()] for i in ids if i and i.lower() in self.by_id), None)

    def by_station(self, keys: Iterable[str], country: str | None = None) -> SourceChannel | None:
        """The channel whose id names this station ("kgo" -> "KGO(ABC)(KGO).us"), else the one whose
        id starts with this name ("usanetwork" -> "USANetwork(USA).us")."""
        hits = self.stations_like(keys, country)
        return hits[0] if len(hits) == 1 else None  # two different channels by this name; don't guess

    def stations_like(self, keys: Iterable[str], country: str | None = None) -> list[SourceChannel]:
        """by_station's channel, or all of them when two can't be told apart."""
        for k in keys:
            for table in (self.stations, self.leads):
                hits = [self.candidates[i] for i in table.get(k, ())]
                hits = [c for c in hits if not (country and (cc := country_of(c.xmltv_id)) and cc != country)]
                if not hits:
                    continue
                # Feeds of one channel: the plain one before HD/SD/ALT, then the shortest id.
                rank = lambda c: (bool(_FEED.search(_id_keys(c.xmltv_id)[1] or _id_keys(c.xmltv_id)[0])), len(c.xmltv_id))  # noqa: E731
                hits.sort(key=rank)
                return [c for c in hits if rank(c) == rank(hits[0])]
        return []

    def fuzzy(self, targets: list[str], threshold: int, country: str | None = None,
              call_signs: list[str] | None = None) -> tuple[SourceChannel, int] | None:
        """Best candidate by name, or None when nothing is close or the top spot is a tie."""
        top = self.closest(targets, threshold, country, call_signs)
        return top[0] if len(top) == 1 else None  # several equally good candidates; don't guess

    def closest(self, targets: list[str], threshold: int, country: str | None = None,
                call_signs: list[str] | None = None, any_number: bool = False) -> list[tuple[SourceChannel, int]]:
        """The best candidates by name with how alike they are (0-100): more than one when nothing
        tells them apart. `any_number`: "Fox Sports 2" fits "Fox Sports 1" too (for `explain`)."""
        if not targets or not self.names:
            return []
        stats: dict[int, list] = {}  # candidate -> [best score, targets it matched]
        for cs in call_signs or []:
            # "WFXT" inside "Fox 25 WFXT Boston" is as good as a name match.
            for i in self.words.get(cs, ()):
                cc = country_of(self.candidates[i].xmltv_id)
                if country and cc and cc != country:
                    continue
                st = stats.setdefault(i, [0.0, set()])
                st[0] = max(st[0], 95.0)
                st[1].add(cs)
        for t in targets:
            digits = set(_DIGITS.findall(t))
            for _, score, pos in process.extract(t, self.names, scorer=fuzz.ratio, score_cutoff=threshold, limit=50):
                if not any_number and set(_DIGITS.findall(self.names[pos])) != digits:
                    continue
                i = self.owner[pos]
                cc = country_of(self.candidates[i].xmltv_id)
                if country and cc and cc != country:
                    continue
                st = stats.setdefault(i, [0.0, set()])
                st[0] = max(st[0], score)
                st[1].add(t)
        if not stats:
            return []

        signs = set(call_signs or [])

        def key(i: int) -> tuple[bool, float, int, float]:
            best, matched = stats[i]
            id_name = _id_name(self.candidates[i].xmltv_id)
            # A call sign beats any name: "FOX" fits every Fox station, "WFXT" only one.
            return bool(matched & signs), best, len(matched), max(fuzz.ratio(id_name, t) for t in targets)

        ranked = sorted(stats, key=key, reverse=True)
        top = key(ranked[0])
        tied = [i for i in ranked if (k := key(i))[:3] == top[:3] and top[3] - k[3] < 10]
        return [(self.candidates[i], int(top[1])) for i in tied]

    def same_name(self, called: list[str], country: str | None = None) -> list[tuple[SourceChannel, int]]:
        """The channels with one of these names exactly, quality aside: for names too short to
        compare. "Channel 5" is also "5"."""
        for name in called:
            p = _plain(name)
            for key in (p, p.removeprefix("channel")):
                hits = [self.candidates[i] for i in self.plain.get(key, ())] if key else []
                hits = [c for c in hits if not (country and (cc := country_of(c.xmltv_id)) and cc != country)]
                if hits:
                    return [(c, 100) for c in hits]
        return []

    @staticmethod
    def settle(tied: list[tuple[SourceChannel, int]], called: list[str] | None) -> list[tuple[SourceChannel, int]]:
        """A tie between copies of one channel, down to the one to use: the name spelled the same,
        else the copy closest in quality. Two with the same name and logo are one channel listed
        twice. Not for a network's name, which is a different station each time."""
        if len(tied) < 2:
            return tied
        for name in called or []:
            if not _plain(name) or compact_name(name) in _NETWORKS or _plain(name) in _NETWORKS:
                continue
            left = [x for x in tied if _spelled(name) in {_spelled(n) for n in x[0].names or []}]
            if not left:
                copies = [(x, n) for x in tied for n in x[0].names or [] if _plain(n) == _plain(name)]
                want = _quality(name)
                # As good as asked for, else HD, plain, then 4K, which not every guide fills in.
                rank = lambda n: (_quality(n) != want, (1, 0, 2)[_quality(n)])  # noqa: E731
                best = min((rank(n) for _, n in copies), default=None)
                left = [x for x, n in copies if rank(n) == best]
            if not left:
                continue
            first = left[0][0]
            if len(left) > 1 and first.icon and all(
                    x.icon == first.icon and _spelled((x.names or [""])[0]) == _spelled((first.names or [""])[0]) for x, _ in left):
                left = [min(left, key=lambda x: (len(x[0].xmltv_id), x[0].xmltv_id))]
            return left
        return tied

    def best_match(self, channel: OutputChannel, threshold: int) -> tuple[SourceChannel, int] | None:
        """Match one channel against this source alone."""
        hit = self.by_ids([channel.tvg_id] if channel.tvg_id else [])
        if hit:
            return hit, 100
        country = country_of(channel.tvg_id)
        hit = self.by_station(_station_keys(channel, None), country)
        if hit:
            return hit, 100
        top = _named(self, _targets(channel, None, []), _called_names(channel, None), threshold, country)
        return top[0] if len(top) == 1 else None


def _station_keys(ch: OutputChannel, hint: dict | None) -> list[str]:
    """What a station-style id could be called: the channel's ids without their country, then
    the call signs in its name."""
    ids = [(hint or {}).get("tvg_id"), ch.tvg_id]
    keys = [_key(re.sub(r"\.[a-z]{2,3}$", "", i, flags=re.I)) for i in ids if i and not i.startswith("epgagg.")]
    keys += [_key(c) for c in _CALL_SIGN.findall(ch.name or "")]
    out: list[str] = []
    for k in keys:
        if len(k) >= 3 and not k.isdigit() and k not in out:  # "11207" is Dispatcharr's own number
            out.append(k)
    return out


def _called_names(ch: OutputChannel, hint: dict | None) -> list[str]:
    """What the channel is called, as written: by the guide entry it had, then by Dispatcharr."""
    return [n for n in ((hint or {}).get("name"), ch.name) if n]


def _named(idx: CandidateIndex, targets: list[str], called: list[str], threshold: int, country: str | None,
           call_signs: list[str] | None = None) -> list[tuple[SourceChannel, int]]:
    """The channel a source has by this name, or several when nothing tells them apart: by how alike
    the names are, then the same name when it's too short for that, then without its country."""
    top = idx.closest(targets, threshold, country, call_signs)
    if not top and not targets:
        top = idx.same_name(called, country)
    if top:
        return idx.settle(top, called)
    for name in called:
        m = _NAME_COUNTRY.search(name)
        bare = name[:m.start()] + name[m.end():] if m else ""
        if not bare.strip():
            continue
        said = (m["code"] or m["name"]).lower()
        where, t = country or _COUNTRY_CODES.get(said, said), compact_name(bare)
        top = idx.closest([t], max(threshold, BARE_ALIKE), where) if len(t) >= 3 and not t.isdigit() \
            else idx.same_name([bare], where)
        if top:
            return idx.settle(top, [bare])
    return []


def _targets(ch: OutputChannel, hint: dict | None, found: list[SourceChannel]) -> list[str]:
    """Names to search for, most specific first."""
    raw: list[str] = []
    if hint and hint.get("name"):
        raw.append(hint["name"])
    raw += _BRACKETED.findall(ch.name or "")  # call signs such as "(WCVB)"
    # Names other sources use for this channel, but not bare network names like "FOX" or "CW",
    # which fit every affiliate.
    raw += [n for c in found for n in (c.names or []) if len(compact_name(n)) >= 4]
    raw.append(ch.name or "")
    out: list[str] = []
    for r in raw:
        t = compact_name(_CHANNEL_NUMBER.sub("", r))
        if len(t) >= 3 and not t.isdigit() and t not in out:
            out.append(t)
    return out


@dataclass
class Clues:
    """What a channel is searched for by."""

    found: dict[int, SourceChannel]  # source id -> its channel by an exact id
    how: dict[int, str]  # ... and which id that was
    country: str | None
    targets: list[str]  # names, most specific first
    keys: list[str]  # what a station-style id could be called
    call_signs: list[str]
    called: list[str]  # its names as written


def _clues(ch: OutputChannel, sources: list[Source], indexes: dict[int, CandidateIndex]) -> Clues:
    hint = ch.epg_hint or {}
    call_signs = [c for c in (compact_name(x) for x in _CALL_SIGN.findall(ch.name or "")) if c]
    if hint and call_signs:
        about = compact_name(hint.get("name") or "") + _id_name(hint.get("tvg_id") or "")
        if not any(c in about for c in call_signs):
            hint = {}  # Dispatcharr's pick is for another station than the name says; don't follow it
    ids = [i for i in (hint.get("tvg_id"), ch.tvg_id) if i and not i.startswith("epgagg.")]
    found: dict[int, SourceChannel] = {}
    how: dict[int, str] = {}
    for src in sources:
        idx = indexes[src.id]
        hit = None
        if hint.get("tvg_id") and _same_url(hint.get("source_url"), src.location):
            hit = idx.by_ids([hint["tvg_id"]])
        own = hit is not None
        hit = hit or idx.by_ids(ids)
        if hit:
            found[src.id] = hit
            how[src.id] = "The guide entry Dispatcharr had for this channel, from this same source" if own else \
                "Same id as the guide entry Dispatcharr had" if hit.xmltv_id.lower() == (hint.get("tvg_id") or "").lower() else \
                "Same id as the channel's tvg-id in Dispatcharr"

    country = country_of(hint.get("tvg_id")) or country_of(ch.tvg_id)
    if not country:
        # The channel's other ids: what the exact ids found, and what it's mapped to already (a
        # restored setup has its mappings but not Dispatcharr's old pick).
        ids = [f.xmltv_id for f in found.values()] + [m.xmltv_id for m in ch.mappings]
        seen = Counter(c for c in map(country_of, ids) if c)
        country = seen.most_common(1)[0][0] if seen else None
    return Clues(found, how, country, _targets(ch, hint, list(found.values())), _station_keys(ch, hint), call_signs,
                 _called_names(ch, hint))


def _by_text(idx: CandidateIndex, c: Clues, threshold: int) -> tuple[SourceChannel, int | None] | None:
    """A source's channel by station or name, for a channel it has no exact id of; with how alike
    the names are (None: by station)."""
    if hit := idx.by_station(c.keys, c.country):
        return hit, None
    top = _named(idx, c.targets, c.called, threshold, c.country, c.call_signs)
    return top[0] if len(top) == 1 else None  # several equally good candidates; don't guess


def match_channel(ch: OutputChannel, sources: list[Source], indexes: dict[int, CandidateIndex], threshold: int) -> dict[int, SourceChannel]:
    """Source id -> the source channel that carries this channel."""
    c = _clues(ch, sources, indexes)
    found = dict(c.found)
    for src in sources:
        if src.id not in found and (hit := _by_text(indexes[src.id], c, threshold)):
            found[src.id] = hit[0]
    return found


# ------------------------------------------------------------------ in words

NEAR = 70  # names less alike than this aren't worth showing as the closest
SHOWN = 6  # channels it couldn't choose between


def _called(c: SourceChannel) -> str:
    return (c.names or [c.xmltv_id])[0]


def _station_words(hit: SourceChannel, keys: list[str]) -> str:
    base = re.sub(r"\.[a-z]{2,3}$", "", hit.xmltv_id, flags=re.I)
    station = _id_keys(hit.xmltv_id)[1]
    if station in keys:
        return f"Its id names the station, “{re.findall(r'[(]([^()]*)[)]', base)[-1]}”"
    return f"Its id starts with the channel's name, “{base.split('(')[0]}”"


def _sign(idx: CandidateIndex, c: Clues, hit: SourceChannel) -> str | None:
    """The channel's call sign, when it's in the source channel's name."""
    return next((x for x in c.call_signs if any(idx.candidates[i] is hit for i in idx.words.get(x, ()))), None)


def explain(ch: OutputChannel, sources: list[Source], indexes: dict[int, CandidateIndex], threshold: int) -> dict[int, dict]:
    """Source id -> {"hit": the channel auto-mapping picks or None, "text": why, "score": how alike
    the names are when that decided, "candidates": what it could have been, when it picked none}."""
    c = _clues(ch, sources, indexes)
    out = {}
    for src in sources:
        idx = indexes[src.id]
        hit, score, near = c.found.get(src.id), None, []
        if hit:
            text = c.how[src.id]
        elif got := _by_text(idx, c, threshold):
            hit, score = got
            sign = _sign(idx, c, hit)
            if score is None:
                text = _station_words(hit, c.keys)
            elif sign:
                text, score = f"Its name has the call sign {sign.upper()}", None
            else:
                text = f"Matched by name, {score}% alike"
        else:
            text, near = _miss(idx, c, threshold)
        out[src.id] = {"hit": hit, "text": text, "score": score, "candidates": near[:SHOWN]}
    return out


def _miss(idx: CandidateIndex, c: Clues, threshold: int) -> tuple[str, list[SourceChannel]]:
    """Why a source has no match, and the channels that came closest."""
    if not idx.candidates:
        return "This source has no channels yet", []
    tied = [x for x, _ in _named(idx, c.targets, c.called, threshold, c.country, c.call_signs)] or idx.stations_like(c.keys, c.country)
    if tied:
        return "Couldn't choose between these, so it left them", tied
    if c.country:
        abroad = idx.stations_like(c.keys) or [x for x, _ in idx.closest(c.targets, threshold, None, c.call_signs)]
        if abroad:
            return (f"Another country's channel: its id ends in .{country_of(abroad[0].xmltv_id)}, and this channel's "
                    f"are .{c.country}"), abroad[:1]
    if other := idx.closest(c.targets, threshold, c.country, any_number=True):
        return f"The closest, “{_called(other[0][0])}”, has a different number", [other[0][0]]
    if (near := idx.closest(c.targets, NEAR, c.country)) and near[0][1] < threshold:
        return f"The closest name is {near[0][1]}% alike, and {threshold}% is needed", [near[0][0]]
    return "Nothing like it in this source", []


def _sources_and_indexes(s: Session) -> tuple[list[Source], dict[int, CandidateIndex]]:
    """The sources that are on, best first, with their channels ready to search."""
    sources = list(s.scalars(select(Source).where(Source.enabled.is_(True)).order_by(Source.priority, Source.id)))
    return sources, {
        src.id: CandidateIndex(s.scalars(select(SourceChannel).where(SourceChannel.source_id == src.id)).all())
        for src in sources
    }


def why(s: Session, ch: OutputChannel, threshold: int) -> list[dict]:
    """For the Channels page: each source that's on, whether the channel is mapped to it or not, and
    why. Worked out now, so it covers matches made before; it says when it would do otherwise today."""
    sources, indexes = _sources_and_indexes(s)
    mapped = {m.source_id: m for m in ch.mappings}
    told = explain(ch, sources, indexes, threshold)
    out = []
    for src in sources:
        x, m = told[src.id], mapped.get(src.id)
        hit, text, near = x["hit"], x["text"], x["candidates"]
        if m and not (hit and hit.xmltv_id == m.xmltv_id):
            now = f"would pick {hit.xmltv_id}" if hit else "wouldn't match this source"
            text = f"Matched earlier. Auto-mapping {now} today" if m.auto else f"Your choice. Auto-mapping {now}"
            near = []
        elif hit and not m:
            text, near = f"{text}. Auto-mapping would add it", [hit]
        out.append({"source_id": src.id, "source_name": src.name, "xmltv_id": m.xmltv_id if m else None, "text": text,
                    "candidates": [{"source_id": src.id, "xmltv_id": c.xmltv_id, "names": c.names or [], "icon": c.icon}
                                   for c in near]})
    return out


def preview(s: Session, threshold: int, saved: int) -> dict:
    """What another threshold would do: {"names": matches made by name now, "lowest": the least alike
    of them, "added": what auto-mapping would add, "lost": matches it wouldn't make any more (it
    leaves the ones there are)}."""
    sources, indexes = _sources_and_indexes(s)
    scores, added, lost = [], [], []
    for ch in s.scalars(select(OutputChannel).where(OutputChannel.selected.is_(True), OutputChannel.ignored.is_(None))
                        .options(selectinload(OutputChannel.mappings)).order_by(OutputChannel.number, OutputChannel.name)):
        c = _clues(ch, sources, indexes)
        mapped = {m.source_id: m for m in ch.mappings}
        for src in sources:
            if src.id in c.found:
                continue
            idx, m = indexes[src.id], mapped.get(src.id)
            then = _by_text(idx, c, threshold)
            row = lambda hit: {"channel": ch.name, "source": src.name, "name": _called(hit[0]), "xmltv_id": hit[0].xmltv_id,  # noqa: E731
                               "score": hit[1]}
            if m is None:
                if then:
                    added.append(row(then))
            elif m.auto and (now := _by_text(idx, c, saved)) and now[0].xmltv_id == m.xmltv_id and now[1] is not None \
                    and not _sign(idx, c, now[0]):  # a call sign fits whatever the threshold
                scores.append(now[1])
                if not then or then[0].xmltv_id != m.xmltv_id:
                    lost.append(row(now))
    return {"names": len(scores), "lowest": min(scores, default=None), "added": added, "lost": lost}


def search_source_channels(s: Session, query: str, source_id: int | None = None, limit: int = 25) -> list[dict]:
    stmt = select(SourceChannel)
    if source_id:
        stmt = stmt.where(SourceChannel.source_id == source_id)
    rows = s.scalars(stmt).all()
    q = compact_name(query)
    scored = []
    for r in rows:
        names = r.names or [r.xmltv_id]
        score = max(
            [fuzz.partial_ratio(q, compact_name(n)) if q else 0 for n in names]
            + [100 if query and query.lower() in r.xmltv_id.lower() else 0]
        )
        scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [
        {"source_id": r.source_id, "xmltv_id": r.xmltv_id, "names": r.names, "icon": r.icon, "score": sc}
        for sc, r in scored[:limit]
    ]


def auto_map(
    s: Session,
    threshold: int,
    only_unmapped: bool = True,
    channel_ids: list[int] | None = None,
    source_ids: list[int] | None = None,
    include_edited: bool = True,
) -> dict:
    """Map selected channels to source channels in every enabled source.

    only_unmapped: fill in sources a channel has no mapping for yet. Otherwise automatic
    mappings are redone from scratch (ones the user picked are kept).
    source_ids: only look in these sources (e.g. one that just gained channels).
    include_edited: False leaves channels whose mappings the user changed by hand alone.
    Channels the user hasn't ordered by hand are also put back in the source order, in case the
    sources were reordered since they were mapped.
    """
    sources, indexes = _sources_and_indexes(s)
    if not sources:
        return {"created": 0}
    order = {src.id: i for i, src in enumerate(sources)}
    stmt = (
        select(OutputChannel)
        .where(OutputChannel.selected.is_(True), OutputChannel.ignored.is_(None))
        .options(selectinload(OutputChannel.mappings))
    )
    if channel_ids:
        stmt = stmt.where(OutputChannel.id.in_(channel_ids))
    created = reordered = 0
    for ch in s.scalars(stmt):
        if ch.mapping_edited and not include_edited:
            continue
        if not only_unmapped:
            for m in [m for m in ch.mappings if m.auto]:
                ch.mappings.remove(m)
            s.flush()  # delete before re-adding the same mapping (unique constraint)
        mapped = {m.source_id for m in ch.mappings}
        todo = [src.id for src in sources if src.id not in mapped and (source_ids is None or src.id in source_ids)]
        before = list(ch.mappings)
        found = match_channel(ch, sources, indexes, threshold) if todo else {}
        for sid in todo:
            if sid in found:
                ch.mappings.append(ChannelMapping(source_id=sid, xmltv_id=found[sid].xmltv_id, auto=True))
                created += 1
        if not ch.mapping_edited:
            # Untouched channels follow the source order, which may have changed since they were mapped.
            ch.mappings.sort(key=lambda m: order.get(m.source_id, len(order)))
        if [m for m in ch.mappings if m in before] != before:
            reordered += 1
        _renumber(ch)
    s.flush()
    return {"created": created, "reordered": reordered}


def _renumber(ch: OutputChannel) -> bool:
    """Ranks from the list's order; True when a mapping moved."""
    moved = False
    for rank, m in enumerate(ch.mappings):
        if m.rank != rank:
            m.rank, moved = rank, True
    return moved


def follow_source_order(s: Session, channel_ids: list[int] | None = None) -> int:
    """After the sources are reordered: put the mappings of every channel the user hasn't ordered by
    hand (or just `channel_ids`) in the new source order. Returns how many channels changed."""
    sources = s.scalars(select(Source).order_by(Source.priority, Source.id)).all()
    order = {src.id: i for i, src in enumerate(sources)}
    changed = 0
    stmt = select(OutputChannel).where(OutputChannel.mapping_edited.is_not(True)).options(selectinload(OutputChannel.mappings))
    if channel_ids is not None:
        stmt = stmt.where(OutputChannel.id.in_(channel_ids))
    for ch in s.scalars(stmt):
        ch.mappings.sort(key=lambda m: (order.get(m.source_id, len(order)), m.rank))
        changed += _renumber(ch)
    s.flush()
    return changed
