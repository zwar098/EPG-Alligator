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
   existing mappings have: "USANetwork(USA).us" rules out "USANetwork(USA).ca"), and a tie
   that nothing breaks is left unmapped: no data beats the wrong channel's data.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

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
                for w in re.findall(r"[a-z0-9]{4,}", n.lower()):
                    self.words.setdefault(w, set()).add(i)

    def by_ids(self, ids: Iterable[str]) -> SourceChannel | None:
        return next((self.by_id[i.lower()] for i in ids if i and i.lower() in self.by_id), None)

    def by_station(self, keys: Iterable[str], country: str | None = None) -> SourceChannel | None:
        """The channel whose id names this station ("kgo" -> "KGO(ABC)(KGO).us"), else the one whose
        id starts with this name ("usanetwork" -> "USANetwork(USA).us")."""
        for k in keys:
            for table in (self.stations, self.leads):
                hits = [self.candidates[i] for i in table.get(k, ())]
                hits = [c for c in hits if not (country and (cc := country_of(c.xmltv_id)) and cc != country)]
                if not hits:
                    continue
                # Feeds of one channel: the plain one before HD/SD/ALT, then the shortest id.
                rank = lambda c: (bool(_FEED.search(_id_keys(c.xmltv_id)[1] or _id_keys(c.xmltv_id)[0])), len(c.xmltv_id))  # noqa: E731
                hits.sort(key=rank)
                if len(hits) > 1 and rank(hits[0]) == rank(hits[1]):
                    return None  # two different channels by this name; don't guess
                return hits[0]
        return None

    def fuzzy(self, targets: list[str], threshold: int, country: str | None = None,
              call_signs: list[str] | None = None) -> tuple[SourceChannel, int] | None:
        """Best candidate by name, or None when nothing is close or the top spot is a tie."""
        if not targets or not self.names:
            return None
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
                if set(_DIGITS.findall(self.names[pos])) != digits:
                    continue
                i = self.owner[pos]
                cc = country_of(self.candidates[i].xmltv_id)
                if country and cc and cc != country:
                    continue
                st = stats.setdefault(i, [0.0, set()])
                st[0] = max(st[0], score)
                st[1].add(t)
        if not stats:
            return None

        signs = set(call_signs or [])

        def key(i: int) -> tuple[bool, float, int, float]:
            best, matched = stats[i]
            id_name = _id_name(self.candidates[i].xmltv_id)
            # A call sign beats any name: "FOX" fits every Fox station, "WFXT" only one.
            return bool(matched & signs), best, len(matched), max(fuzz.ratio(id_name, t) for t in targets)

        ranked = sorted(stats, key=key, reverse=True)
        top = key(ranked[0])
        if len(ranked) > 1:
            runner_up = key(ranked[1])
            if top[:3] == runner_up[:3] and top[3] - runner_up[3] < 10:
                return None  # several equally good candidates; don't guess
        return self.candidates[ranked[0]], int(top[1])

    def best_match(self, channel: OutputChannel, threshold: int) -> tuple[SourceChannel, int] | None:
        """Match one channel against this source alone."""
        hit = self.by_ids([channel.tvg_id] if channel.tvg_id else [])
        if hit:
            return hit, 100
        country = country_of(channel.tvg_id)
        hit = self.by_station(_station_keys(channel, None), country)
        if hit:
            return hit, 100
        return self.fuzzy(_targets(channel, None, []), threshold, country_of(channel.tvg_id))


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


def match_channel(ch: OutputChannel, sources: list[Source], indexes: dict[int, CandidateIndex], threshold: int) -> dict[int, SourceChannel]:
    """Source id -> the source channel that carries this channel."""
    hint = ch.epg_hint or {}
    call_signs = [c for c in (compact_name(x) for x in _CALL_SIGN.findall(ch.name or "")) if c]
    if hint and call_signs:
        about = compact_name(hint.get("name") or "") + _id_name(hint.get("tvg_id") or "")
        if not any(c in about for c in call_signs):
            hint = {}  # Dispatcharr's pick is for another station than the name says; don't follow it
    ids = [i for i in (hint.get("tvg_id"), ch.tvg_id) if i and not i.startswith("epgagg.")]
    found: dict[int, SourceChannel] = {}
    for src in sources:
        idx = indexes[src.id]
        hit = None
        if hint.get("tvg_id") and _same_url(hint.get("source_url"), src.location):
            hit = idx.by_ids([hint["tvg_id"]])
        hit = hit or idx.by_ids(ids)
        if hit:
            found[src.id] = hit

    country = country_of(hint.get("tvg_id")) or country_of(ch.tvg_id)
    if not country:
        # The channel's other ids: what the exact ids found, and what it's mapped to already (a
        # restored setup has its mappings but not Dispatcharr's old pick).
        ids = [f.xmltv_id for f in found.values()] + [m.xmltv_id for m in ch.mappings]
        seen = Counter(c for c in map(country_of, ids) if c)
        country = seen.most_common(1)[0][0] if seen else None
    targets = _targets(ch, hint, list(found.values()))
    keys = _station_keys(ch, hint)
    for src in sources:
        if src.id not in found:
            hit = indexes[src.id].by_station(keys, country)
            if hit:
                found[src.id] = hit
                continue
            hit = indexes[src.id].fuzzy(targets, threshold, country, call_signs)
            if hit:
                found[src.id] = hit[0]
    return found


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
    sources = s.scalars(select(Source).where(Source.enabled.is_(True)).order_by(Source.priority, Source.id)).all()
    if not sources:
        return {"created": 0}
    order = {src.id: i for i, src in enumerate(sources)}
    indexes = {
        src.id: CandidateIndex(s.scalars(select(SourceChannel).where(SourceChannel.source_id == src.id)).all())
        for src in sources
    }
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
