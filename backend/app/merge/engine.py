"""Merge programmes from several sources into one timeline per channel.

Two modes:

priority  The top-ranked source sets the timeline. Lower-ranked sources only fill
          gaps it leaves. Every slot is then enriched field by field from matching
          programmes in the other sources.

majority  Programmes that most sources agree on (same time slot, similar title)
          win, with times taken from the most common start/stop. Wherever there is
          no majority, it falls back to the priority procedure.

"Matching" means: overlap of at least `min_overlap` of the shorter programme AND
titles at least `title_similarity` alike (a missing title matches anything), AND, when the
caller can tell, not certainly different games (`apart`: "College Football" is many games).

A slot that ends up with no categories notes those of another source's programme in the same
slot whatever its title, if their times line up (`ALIGNED`), as `_aligned`: sources name the
same broadcast differently ("Bath Rugby v Bristol Bears" / "PREM Rugby"). The build uses them
only for a listing that would otherwise fall into Other (`formatting/guessing.py`).

This module is pure (no database access) so it can be tested directly.
"""

from __future__ import annotations

import bisect
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from rapidfuzz import fuzz

# A "Teams TBA" listing: the other sources' wording is kept with it (`_alts`), since one of them may
# already name the teams (see sportsdata/tba.py, teams_from_sources).
_TBA_HINT = re.compile(r"\bTB[ADC]\b|\bto be (?:announced|determined|confirmed)\b", re.I)

# Whether two listings with matching titles are certainly of different things.
Apart = Callable[[dict, dict], bool]

SCALAR_FIELDS = [
    "title", "sub_title", "season", "episode", "part", "xmltv_ns", "onscreen", "dd_progid",
    "original_air_date", "year", "previously_shown_date", "icon", "rating", "rating_system",
    "star_rating", "country", "language", "credits",
]
FLAG_FIELDS = ["is_new", "is_live", "is_premiere"]


@dataclass
class MergeOptions:
    mode: str = "priority"
    title_similarity: int = 80
    min_overlap: float = 0.5
    min_gap_fill_seconds: int = 300
    description_strategy: str = "priority"  # priority | longest
    flag_strategy: str = "any"  # any | priority


@dataclass
class Prog:
    source_id: int
    rank: int
    start: int
    stop: int
    data: dict

    @property
    def duration(self) -> int:
        return self.stop - self.start


@dataclass
class Merged:
    start: int
    stop: int
    data: dict
    provenance: dict[str, int]  # field -> source_id it came from
    sources: list[int]  # source ids that matched this slot, best first
    method: str  # primary | gap | majority | fallback
    # Clean-ups of its sources' text (Prog.data's `_cleaned`): (rule, source id, the text moved).
    cleaned: list[tuple[str, int, str]] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)  # what the build changes after this (history.py)


@dataclass
class _Entry:
    start: int
    stop: int
    base: Prog
    method: str
    members: list[Prog] = field(default_factory=list)  # majority cluster members


# ---------------------------------------------------------------- helpers

_PREFIX = re.compile(r"^\s*(new|live|premiere|repeat|rpt)\s*[:\-]\s*", re.I)
_NON_WORD = re.compile(r"[^\w\s]")


def normalize_title(title: str | None) -> str:
    t = _PREFIX.sub("", title or "")
    t = _NON_WORD.sub(" ", t.lower())
    return " ".join(t.split())


def titles_match(a: str | None, b: str | None, threshold: int) -> bool:
    if not a or not b:
        return True
    na, nb = normalize_title(a), normalize_title(b)
    if na == nb:
        return True
    return fuzz.token_set_ratio(na, nb) >= threshold


def overlap(s1: int, e1: int, s2: int, e2: int) -> int:
    return max(0, min(e1, e2) - max(s1, s2))


def overlap_ratio(s1: int, e1: int, s2: int, e2: int) -> float:
    shorter = min(e1 - s1, e2 - s2)
    return overlap(s1, e1, s2, e2) / shorter if shorter > 0 else 0.0


MIN_COMPARED_SECONDS = 3 * 3600  # need this much shared airtime before judging two sources
OUTLIER_BELOW = 0.4  # a source agreeing less than this with every other one is the odd one out...
PEERS_ABOVE = 0.6  # ...provided at least two of the others agree with each other at least this much


def schedule_agreement(a: list[Prog], b: list[Prog], threshold: int) -> float | None:
    """Share of the airtime both sources list where their titles match, or None if they barely overlap.

    The same channel in two sources scores close to 1. Two different channels score low, even
    affiliates of the same network, whose local shows and news differ.
    """
    a, b = clean_source(a), clean_source(b)
    shared = agreed = 0
    j = 0
    for p in a:
        while j < len(b) and b[j].stop <= p.start:
            j += 1
        k = j
        while k < len(b) and b[k].start < p.stop:
            q = b[k]
            ov = overlap(p.start, p.stop, q.start, q.stop)
            if ov and p.data.get("title") and q.data.get("title"):
                shared += ov
                if titles_match(p.data["title"], q.data["title"], threshold):
                    agreed += ov
            k += 1
    return agreed / shared if shared >= MIN_COMPARED_SECONDS else None


def find_outliers(sources: list[list[Prog]], threshold: int) -> dict[int, float]:
    """Sources (by index) whose schedule disagrees with all the others, which agree among themselves.

    That usually means a wrong mapping (a different channel) or a wrong time offset. With only two
    sources there is no telling which one is wrong, so nothing is flagged. Returns index -> the
    best agreement that source reached with any other.
    """
    n = len(sources)
    if n < 3:
        return {}
    agree: dict[tuple[int, int], float] = {}
    for i in range(n):
        for j in range(i + 1, n):
            r = schedule_agreement(sources[i], sources[j], threshold)
            if r is not None:
                agree[(i, j)] = agree[(j, i)] = r
    out: dict[int, float] = {}
    for i in range(n):
        mine = [agree[(i, j)] for j in range(n) if (i, j) in agree]
        if len(mine) < 2 or max(mine) >= OUTLIER_BELOW:
            continue
        others = [j for j in range(n) if j != i]
        if any(agree.get((j, k), 0) >= PEERS_ABOVE for x, j in enumerate(others) for k in others[x + 1:]):
            out[i] = max(mine)
    return out


def clean_source(progs: list[Prog]) -> list[Prog]:
    """Sort one source's programmes and trim overlaps inside that source."""
    out: list[Prog] = []
    for p in sorted(progs, key=lambda p: (p.start, p.stop)):
        if p.stop <= p.start:
            continue
        if out and p.start < out[-1].stop:
            prev = out[-1]
            if p.start <= prev.start:
                continue  # duplicate slot; keep the first
            out[-1] = Prog(prev.source_id, prev.rank, prev.start, p.start, prev.data)
        out.append(p)
    return out


class _SortedProgs:
    """A source's programmes with fast lookup of the ones overlapping a range."""

    def __init__(self, progs: list[Prog]):
        self.progs = progs
        self.source_id = progs[0].source_id if progs else None
        self.starts = [p.start for p in progs]
        self.max_dur = max((p.duration for p in progs), default=0)

    def overlapping(self, s: int, e: int) -> list[Prog]:
        lo = bisect.bisect_left(self.starts, s - self.max_dur)
        hi = bisect.bisect_left(self.starts, e)
        return [p for p in self.progs[lo:hi] if p.stop > s and p.start < e]

    def coverage(self, s: int, e: int) -> float:
        if e <= s:
            return 0.0
        return sum(overlap(s, e, p.start, p.stop) for p in self.overlapping(s, e)) / (e - s)


class _Timeline:
    """Non-overlapping entries kept sorted by start."""

    def __init__(self):
        self.entries: list[_Entry] = []
        self.starts: list[int] = []

    def free_segments(self, s: int, e: int) -> list[tuple[int, int]]:
        i = max(0, bisect.bisect_right(self.starts, s) - 1)
        segs, cursor = [], s
        while i < len(self.entries) and self.entries[i].start < e:
            ent = self.entries[i]
            if ent.stop > cursor:
                if ent.start > cursor:
                    segs.append((cursor, min(ent.start, e)))
                cursor = max(cursor, ent.stop)
            i += 1
        if cursor < e:
            segs.append((cursor, e))
        return [(a, b) for a, b in segs if b > a]

    def place(self, p: Prog, method: str, opts: MergeOptions, members: list[Prog] | None = None,
              start: int | None = None, stop: int | None = None) -> bool:
        s = p.start if start is None else start
        e = p.stop if stop is None else stop
        free = self.free_segments(s, e)
        if not free:
            return False
        a, b = max(free, key=lambda seg: seg[1] - seg[0])
        length, full = b - a, e - s
        if length < full:  # partially blocked: needs to be mostly free and not a sliver
            if length < 0.5 * full or length < opts.min_gap_fill_seconds:
                return False
        i = bisect.bisect_left(self.starts, a)
        self.entries.insert(i, _Entry(a, b, p, method, members or []))
        self.starts.insert(i, a)
        return True


# ---------------------------------------------------------------- field merge


def _resolve(entry: _Entry, contributors: list[Prog], opts: MergeOptions) -> tuple[dict, dict[str, int]]:
    data: dict = {}
    prov: dict[str, int] = {}

    for f in SCALAR_FIELDS:
        for c in contributors:
            v = c.data.get(f)
            if v not in (None, "", [], {}):
                data[f], prov[f] = v, c.source_id
                break

    # Majority mode: vote on the title and episode numbering among agreeing sources.
    if len(entry.members) >= 2:
        votes = Counter(normalize_title(m.data.get("title")) for m in entry.members if m.data.get("title"))
        if votes:
            top = max(votes.values())
            winners = {t for t, n in votes.items() if n == top}
            for m in entry.members:  # members are in rank order, so ties go to priority
                if normalize_title(m.data.get("title")) in winners:
                    data["title"], prov["title"] = m.data["title"], m.source_id
                    break
        se_votes = Counter(
            (m.data.get("season"), m.data.get("episode")) for m in entry.members if m.data.get("episode")
        )
        if se_votes:
            top = max(se_votes.values())
            for m in entry.members:
                key = (m.data.get("season"), m.data.get("episode"))
                if m.data.get("episode") and se_votes[key] == top:
                    data["season"], data["episode"] = key
                    prov["season"] = prov["episode"] = m.source_id
                    break

    descs = [(c, c.data["desc"]) for c in contributors if c.data.get("desc")]
    if descs:
        c, d = max(descs, key=lambda x: len(x[1])) if opts.description_strategy == "longest" else descs[0]
        data["desc"], prov["desc"] = d, c.source_id

    for list_field in ("categories", "keywords"):
        merged: list[str] = []
        seen: set[str] = set()
        for c in contributors:
            for v in c.data.get(list_field) or []:
                if v.lower() not in seen:
                    seen.add(v.lower())
                    merged.append(v)
        if merged:
            data[list_field] = merged

    for f in FLAG_FIELDS:
        if opts.flag_strategy == "any":
            hit = next((c for c in contributors if c.data.get(f)), None)
            if hit:
                data[f], prov[f] = True, hit.source_id
        elif contributors[0].data.get(f):
            data[f], prov[f] = True, contributors[0].source_id

    repeat = next((c for c in contributors if c.data.get("previously_shown")), None)
    if repeat and data.get("is_live") and not data.get("is_new"):
        # One source's Live against another's Repeat: the better source's word, or Repeat when it says both.
        ranks = [c.source_id for c in contributors]
        if ranks.index(repeat.source_id) <= ranks.index(prov["is_live"]):
            del data["is_live"], prov["is_live"]
        else:
            repeat = None
    if repeat and not data.get("is_new"):
        data["previously_shown"], prov["previously_shown"] = True, repeat.source_id
    else:
        data.pop("previously_shown_date", None)
    if _is_tba(data):
        alts = [{"title": c.data.get("title"), "sub_title": c.data.get("sub_title"), "source": c.source_id}
                for c in contributors if c.source_id != prov.get("title")]
        if alts:
            data["_alts"] = alts
    return data, prov


ALIGNED = 0.9  # overlap, as a share of the longer programme, for the same slot under another title


def _aligned_categories(entry: _Entry, contributors: list[Prog], indexed: list[_SortedProgs]) -> tuple[list[str], int] | None:
    """Categories from another source's programme filling the same slot, whatever its title."""
    have = {c.source_id for c in contributors}
    for idx in indexed:  # rank order
        if idx.source_id in have:
            continue
        for p in idx.overlapping(entry.start, entry.stop):
            longer = max(entry.stop - entry.start, p.stop - p.start)
            if p.data.get("categories") and longer > 0 and \
                    overlap(entry.start, entry.stop, p.start, p.stop) >= ALIGNED * longer:
                return list(p.data["categories"]), p.source_id
    return None


def _never(a: dict, b: dict) -> bool:
    return False


def _is_tba(d: dict) -> bool:
    return bool(_TBA_HINT.search(f"{d.get('title') or ''} {d.get('sub_title') or ''}"))


def _contributors(entry: _Entry, indexed: list[_SortedProgs], opts: MergeOptions, apart: Apart) -> list[Prog]:
    """The entry's base programme plus the best matching programme from each other source, none of
    them of a different game than a better source's. (Not for a "Teams TBA" listing: whether the
    others agree on its teams decides if they're used.)"""
    if entry.members:
        found = list(entry.members)
    else:
        found = [entry.base]
    have = {p.source_id for p in found}
    title, tba = entry.base.data.get("title"), _is_tba(entry.base.data)
    for idx in indexed:
        if idx.source_id in have:
            continue
        best, best_ov = None, 0.0
        for p in idx.overlapping(entry.start, entry.stop):
            ov = overlap_ratio(entry.start, entry.stop, p.start, p.stop)
            if ov >= opts.min_overlap and ov > best_ov and titles_match(title, p.data.get("title"), opts.title_similarity) \
                    and (tba or not any(apart(q.data, p.data) for q in found)):
                best, best_ov = p, ov
        if best is not None:
            found.append(best)
            have.add(best.source_id)
    found.sort(key=lambda p: (p is not entry.base, p.rank))
    return found


# ---------------------------------------------------------------- modes


def _majority_timeline(indexed: list[_SortedProgs], opts: MergeOptions, apart: Apart) -> _Timeline:
    clusters: list[list[Prog]] = []
    reps: list[tuple[int, int]] = []  # (rep start, cluster index), kept sorted
    max_dur = max((idx.max_dur for idx in indexed), default=0)

    for idx in indexed:  # rank order: the first member of a cluster is its best-ranked
        for p in idx.progs:
            lo = bisect.bisect_left(reps, (p.start - max_dur, -1))
            hi = bisect.bisect_left(reps, (p.stop, -1))
            best, best_ov = None, 0.0
            for _, ci in reps[lo:hi]:
                rep = clusters[ci][0]
                if any(m.source_id == p.source_id for m in clusters[ci]):
                    continue
                ov = overlap_ratio(rep.start, rep.stop, p.start, p.stop)
                if ov >= opts.min_overlap and ov > best_ov and titles_match(
                    rep.data.get("title"), p.data.get("title"), opts.title_similarity
                ) and not any(apart(m.data, p.data) for m in clusters[ci]):
                    best, best_ov = ci, ov
            if best is None:
                clusters.append([p])
                bisect.insort(reps, (p.start, len(clusters) - 1))
            else:
                clusters[best].append(p)

    accepted = []
    for members in clusters:
        support = len(members)
        if support < 2:
            continue
        rep = members[0]
        covering = sum(1 for idx in indexed if idx.coverage(rep.start, rep.stop) >= 0.5)
        if support * 2 <= covering:
            continue
        accepted.append(members)

    def consensus(values: list[int]) -> int:
        counts = Counter(values)
        top = max(counts.values())
        return next(v for v in values if counts[v] == top)  # values are in rank order

    timeline = _Timeline()
    accepted.sort(key=lambda m: (-len(m), m[0].rank, m[0].start))
    for members in accepted:
        start = consensus([m.start for m in members])
        stop = consensus([m.stop for m in members])
        if stop <= start:
            start, stop = members[0].start, members[0].stop
        timeline.place(members[0], "majority", opts, members=members, start=start, stop=stop)
    return timeline


def merge_channel(sources: list[list[Prog]], opts: MergeOptions, apart: Apart = _never) -> list[Merged]:
    """`sources` is one programme list per source, in rank order (best first)."""
    indexed = [_SortedProgs(clean_source(progs)) for progs in sources if progs]
    if not indexed:
        return []

    if opts.mode == "majority" and len(indexed) >= 2:
        timeline = _majority_timeline(indexed, opts, apart)
        fill_method = "fallback"
    else:
        timeline = _Timeline()
        fill_method = None

    for n, idx in enumerate(indexed):
        method = fill_method or ("primary" if n == 0 else "gap")
        for p in idx.progs:
            timeline.place(p, method, opts)

    out: list[Merged] = []
    for entry in timeline.entries:
        contributors = _contributors(entry, indexed, opts, apart)
        data, prov = _resolve(entry, contributors, opts)
        if not data.get("categories") and (aligned := _aligned_categories(entry, contributors, indexed)):
            data["_aligned"] = {"categories": aligned[0], "source": aligned[1]}
        cleaned = [(rule, c.source_id, cut) for c in contributors for rule, cut in c.data.get("_cleaned") or []]
        out.append(Merged(entry.start, entry.stop, data, prov, [c.source_id for c in contributors], entry.method,
                          cleaned))
    return out
