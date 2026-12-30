"""Build the final guide: merge every selected channel and write the XMLTV output."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import selectinload

from . import errors, fixes, history, logos, preview, progress, rulebook, search, settings_store
from .db import session_scope
from .fixes import Fixes
from .formatting import flags, guessing, lists, notetext, sports, sportsort
from .formatting.formats import checks_thumbs
from .formatting.formats import Formatter, normalize_formats
from .ignore import apply_ignore_rules
from .merge.engine import Merged, MergeOptions, Prog, find_outliers, merge_channel
from .metadata import enrich as tmdb_enrich
from .metadata import matching as tmdb_matching
from .metadata import store as tmdb_store
from .metadata import tmdb
from .metadata.tmdb import Tmdb
from .models import BuildRun, OutputChannel, OutputProgramme, Source, SourceProgramme
from .output.xmltv_writer import OutChannel, write_xmltv
from .sources import ingest
from .sources.ingest import guide_window, is_stale, load_lock, look_back
from .sportsdata import espn, teamindex
from .sportsdata import encores as encore_memory
from .sportsdata import oneoff, thumbs
from .sportsdata.college import CollegeFinder
from .sportsdata.encores import EncoreFiller
from .sportsdata.ranks import Ranker
from .sportsdata.notes import NoteFinder
from .sportsdata.othergame import other_game
from .sportsdata.replays import ReplayFinder, as_live, dated_before, live_in_title
from .sportsdata.tba import TbaFiller, teams_from_sources

log = logging.getLogger(__name__)
_build_lock = threading.Lock()
# Held while a guide is made, by a build or a trial of rule changes (trial.py): they take turns. Not
# the lock above, as a build asked for while one runs is dropped, but one during a trial must wait.
making = threading.Lock()
# What the running (or last) build read: "settings_at", when it read settings and formats, and
# "saves", how many source saves it saw (ingest.saves()). The scheduler compares these with
# changes made during the build to decide whether another build should follow.
_inputs: dict[str, float] = {}

# formatting/guessing.py's clues -> their rules in the listing's history.
GUESS_RULES = {
    guessing.SAME_SLOT: "guess_slot", guessing.SAME_TITLE: "guess_title", guessing.KNOWN_SHOW: "guess_known",
    guessing.SPORTS_CHANNEL: "guess_sports_channel", guessing.SPORTS_TITLE_WHY: "guess_sports_title",
    guessing.NEWS_CHANNEL_WHY: "guess_news_channel", guessing.NEWS_TITLE: "guess_news_title", guessing.AD_TITLE: "guess_ad",
}


def is_running() -> bool:
    return _build_lock.locked()


def inputs() -> dict[str, float]:
    return dict(_inputs)


def merge_options(values: dict) -> MergeOptions:
    return MergeOptions(
        mode=values.get("merge_mode") or "priority",
        title_similarity=int(values.get("title_similarity") or 80),
        min_overlap=float(values.get("min_overlap") or 0.5),
        min_gap_fill_seconds=int(float(values.get("min_gap_fill_minutes") or 5) * 60),
        description_strategy=values.get("description_strategy") or "priority",
        flag_strategy=values.get("flag_strategy") or "any",
    )


def formatter_inputs(values: dict, formats: dict | None = None) -> dict:
    """Everything a Formatter is made from: the formats and the settings it reads."""
    rules = rulebook.Choices(values)
    return {
        "formats": formats or normalize_formats(values.get("formats")),
        "timezone": values.get("timezone") or "UTC",
        "gamethumbs_base_url": values.get("gamethumbs_base_url") or "",
        "new_film_years": values.get("new_film_years", 1) if rules.on("old_film") else 10_000,
        "matchup_style": values.get("matchup_style", "listing"),
        "rank_style": values.get("rank_style", "hash"),
        "sport_naming": values.get("sport_naming", "viewer"),
        "event_note_source": values.get("event_note_source", "listing"),
        "drop_sponsors": rules.on("sponsors"),
        "sponsor_lines": notetext.sponsor_lines(values),
        "live_replaces_new": rules.on("live_replaces_new"),
        "premiere_replaces_new": rules.on("premiere_replaces_new"),
        "own_team_names": values.get("own_team_names") or "",
        "league_names": lists.league_rows(values.get("league_names")),
        "added_leagues": values.get("added_leagues") or "",
    }


def make_formatter(values: dict, formats: dict | None = None) -> Formatter:
    i = dict(formatter_inputs(values, formats))
    # The user's leagues and team names count wherever listings are read, not just in formats.
    sports.set_added_leagues(lists.added_leagues(i.pop("added_leagues")))
    if espn.set_own_names(dict(lists.pairs(i["own_team_names"]))):
        teamindex.rebuild()
    return Formatter(i.pop("formats"), i.pop("timezone"), i.pop("gamethumbs_base_url"), **i)


def _fmt_number(n: float | None) -> str | None:
    if n is None:
        return None
    return str(int(n)) if float(n).is_integer() else str(n)

# The flag rules' reasons, as the Guide page shows them beside each field.
FLAG_REASONS = {
    "same_episode": "same episode on another channel", "aired_live": "aired live earlier",
    "desc_dated": "the description says when it's from", "first_aired": "first aired before this day",
    "live_news": "a new newscast", "live_title": "the title says Live",
    "simulcast": "the same broadcast on another channel", "dated_game": "the source dates it before this day",
    "aired_earlier": "the game aired earlier", "classic": "a classic",
    "timed_news": "a newscast at its own time",
    "placeholder_repeat": "nothing to repeat",
}


def _source_text(d: dict) -> dict:
    """A source's listing with its description tidied: genres and a date at its end ("… (Crime
    drama, Action) - 2026-11-28") and a matchup run into its start ("Tottenham Hotspur v
    ArsenalBitter north London …") moved to their own fields. What moved is kept in `_cleaned`."""
    tidy = guessing.from_description(d)
    out = sports.matchup_in_description(tidy)
    cleaned = []
    if tidy is not d:
        cleaned.append(("desc_tags", (d.get("desc") or "")[len(tidy.get("desc") or ""):].strip()))
    if out is not tidy:
        cleaned.append(("desc_matchup", out["sub_title"]))
    return {**out, "_cleaned": cleaned} if cleaned else out


def _record_tmdb(steps: list, before: dict, after: dict) -> None:
    """TMDB's steps: a "Show - Episode" title split in two, then the details filled in."""
    split = tmdb_matching.split_episode(before.get("title"), before.get("sub_title"))
    if split and after.get("title") == split[0] != before.get("title"):
        parts = {**before, "title": split[0], "sub_title": before.get("sub_title") or split[1]}
        history.record(steps, "tmdb_split", before, parts)
        before = parts
    history.record(steps, "tmdb_fill", before, after)


def _tmdb_stage(ready: list, formatter: Formatter, opts: tmdb_enrich.Options, warnings: list[str],
                shown: Callable[[Merged], bool], trial: bool = False) -> int:
    """Fill listings in from TMDB, in place. Returns how many listings in the guide it filled."""
    progress.update(stage="Looking up shows on TMDB", done=None, total=None, unit="")
    try:
        with session_scope() as s:
            pins = tmdb_store.pins(s)
        with Tmdb(opts.key, opts.language) as api:
            enricher = tmdb_enrich.Enricher(api, opts, pins)
            changed = enricher.run(
                [data for _, _, _, data, _ in ready],
                classify=lambda i, d: formatter.classify(d, ready[i][2].start, ready[i][2].stop)["id"],
                is_skipped=lambda d: formatter.is_ad(d) or guessing.is_placeholder(d.get("title")),
                sports_types=set(sportsort.SPORTS_TYPES),
                progress=lambda done, total: progress.update(done=done, total=total, unit="titles"),
                span=lambda i: (ready[i][2].start, ready[i][2].stop),
                shown=lambda i: shown(ready[i][2]),
            )
            calls = api.calls
        for i, (data, filled) in changed.items():
            ch, number, mp, before, prov = ready[i]
            _record_tmdb(mp.steps, before, data)
            ready[i] = (ch, number, mp, data, {**prov, **filled})
        titles = [t for t in enricher.titles.values() if t.shown]
        if not trial:
            with session_scope() as s:
                tmdb_store.record(s, titles, {t["id"]: t["name"] for t in formatter.types})
        if enricher.error:
            warnings.append(f"TMDB: {enricher.error}. Lookups stopped part way; the rest wait for the next build.")
        matched = sum(t.status == "matched" for t in titles)
        log.info("TMDB: %d of %d titles matched, %d listings filled (%d with their episode), %d requests",
                 matched, len(titles), enricher.filled, enricher.episodes, calls)
        return enricher.filled
    except Exception:  # noqa: BLE001 - TMDB must never stop a build
        log.exception("TMDB lookups failed")
        warnings.append("TMDB lookups failed; see the log")
        return 0
    finally:
        if not trial:
            tmdb.save_cache()


STOPPED_MESSAGE = "The app restarted before this build finished. The guide still comes from the last finished build."


def mark_stopped() -> int:
    """At startup: builds still "running" were cut short by a restart or crash. Returns how many."""
    with session_scope() as s:
        runs = s.scalars(select(BuildRun).where(BuildRun.status == "running")).all()
        for run in runs:
            run.status = "stopped"
            run.message = STOPPED_MESSAGE
    if runs:
        log.info("Marked %d build(s) interrupted by a restart as stopped", len(runs))
    return len(runs)


def build() -> int | None:
    """Run a build. Returns the BuildRun id, or None if a build is already running."""
    if not _build_lock.acquire(blocking=False):
        log.info("Build already running")
        return None
    try:
        if making.locked():
            progress.update(stage="Waiting for the rules being tried out")
        with making:
            run_id = _build()
        preview.warm()  # the Formats page's preview of the new guide, ready before it's opened
        search.warm()  # and the Guide page's search
        return run_id
    finally:
        _build_lock.release()


@dataclass
class Made:
    """A guide as a build makes it, before anything is saved."""

    channels: list[OutChannel]
    programmes: list[tuple[str, int, int, dict]]  # for the guide file
    rows: list[dict]  # for the Guide page
    note: str  # what ESPN and TMDB added, for the build's message
    stats: dict
    encores: EncoreFiller | None
    # In a trial: listing -> the game-thumbs answers its picture needs that aren't known yet.
    unasked: dict[int, set[str]]


def make(values: dict, window: tuple[int, int], warnings: list[str], trial: bool = False) -> Made:
    """Make the guide for `window` from the sources with these settings. Listings from up to two
    days before it are read too (ingest.look_back): they go through every stage up to the flags,
    which look at what aired earlier, then are left out, and aren't in any count. `trial`: to see what they'd do
    (trial.py), so nothing is kept for later builds and game-thumbs isn't asked anything new."""
    opts = merge_options(values)
    since = look_back(window)

    def shown(mp: Merged) -> bool:
        """Whether a listing is in the guide, not only looked back at."""
        return mp.stop > window[0]

    formatter = make_formatter(values)
    choices = rulebook.Choices(values)  # the Rules page's switches and limits
    # What ESPN is asked depends on the rules that use its answers.
    tba = TbaFiller(choices.tba_window) if choices.on("espn_teams") or choices.on("espn_encore") else None
    replays = ReplayFinder(values.get("timezone"), choices.live_early_start, *choices.game_hours) \
        if any(choices.on(r) for r in ("espn_live", "espn_replay", "espn_joined")) else None
    college = CollegeFinder() if choices.on("college_league") else None
    note_finder = NoteFinder() if formatter.uses("event_note") else None  # ESPN's notes, only when a format shows them
    encores = EncoreFiller(encore_memory.load(window[0]), values.get("timezone")) if tba else None
    tmdb_opts = tmdb_enrich.options(values)
    out_channels: list[OutChannel] = []
    out_rows: list[dict] = []
    xml_progs: list[tuple[str, int, int, dict]] = []
    merged_all: list[tuple[OutputChannel, str | None, list]] = []
    unasked: dict[int, set[str]] = {}

    if any(choices.on(r) for r in rulebook.ESPN) and not trial:
        progress.update(stage="Checking games with ESPN", done=None, total=None, unit="")
        try:
            teamindex.refresh()  # once a week: tells a listing's league from its team names
        except Exception:  # noqa: BLE001 - the saved index (or none) will do
            log.warning("Couldn't refresh the team index", exc_info=True)
    # Sources can't save while their programmes are read, so the build sees each one whole.
    # (Downloads go on; only saving waits, a few seconds.)
    with load_lock, session_scope() as s:
        if not trial:
            _inputs["saves"] = ingest.saves()
        sports.make_room(s.scalar(select(func.count()).select_from(SourceProgramme)))
        sources = {src.id: src for src in s.scalars(select(Source))}
        channels = s.scalars(
            select(OutputChannel)
            .where(OutputChannel.selected.is_(True), OutputChannel.present.is_(True), OutputChannel.ignored.is_(None))
            .options(selectinload(OutputChannel.mappings))
            .order_by(OutputChannel.number, OutputChannel.name)
        ).all()
        icons = logos.icon_lookup(s, channels)
        enabled = {sid for sid, src in sources.items() if src.enabled}
        logo_prefs = logos.Prefs.of(values)
        logo_base = values.get("public_base_url") or ""

        progress.update(stage="Merging channels", done=0, total=len(channels), unit="channels")
        for n, ch in enumerate(channels):
            if n % 5 == 0:
                progress.update(done=n)
            mappings = [m for m in ch.mappings if m.source_id in sources and sources[m.source_id].enabled]
            fresh = [m for m in mappings if not is_stale(sources[m.source_id])]
            if mappings and not fresh:
                warnings.append(f"{ch.name}: every source is outdated, using the last good data")
            use = fresh or mappings

            per_source: list[list[Prog]] = []
            for rank, m in enumerate(use):
                rows = s.execute(
                    select(SourceProgramme.start, SourceProgramme.stop, SourceProgramme.data).where(
                        SourceProgramme.source_id == m.source_id,
                        SourceProgramme.xmltv_id == m.xmltv_id,
                        SourceProgramme.stop > since,
                        SourceProgramme.start < window[1],
                    )
                ).all()
                per_source.append([Prog(m.source_id, rank, r.start, r.stop, _source_text(r.data)) for r in rows])

            # Drop a source whose schedule clearly belongs to a different channel.
            unused: list[dict] = []  # for each listing's history
            for m in mappings:
                if m not in use:
                    history.record(unused, "stale", force=True, source=m.source_id)
            outliers = find_outliers(per_source, opts.title_similarity)
            if outliers:
                for i, best in sorted(outliers.items()):
                    name = sources[use[i].source_id].name
                    history.record(unused, "left_out", force=True, source=use[i].source_id, agree=round(best * 100))
                    warnings.append(
                        f"{ch.name}: left out {name} ({use[i].xmltv_id}); its schedule matches the other "
                        f"sources only {best:.0%} of the time. Check the mapping or the source's time offset."
                    )
                per_source = [p for i, p in enumerate(per_source) if i not in outliers]

            merged = merge_channel(per_source, opts, other_game)
            for mp in merged:
                mp.steps.extend(unused)
                for rule, source_id, cut in mp.cleaned:
                    moved = ("sub_title", "desc") if rule == "desc_matchup" else ("desc", "original_air_date")
                    if any(mp.provenance.get(f) == source_id for f in moved):
                        history.record(mp.steps, rule, force=True, source=source_id, cut=cut[:200])
            if not mappings:
                warnings.append(f"{ch.name}: no source channel mapped")
            elif not any(shown(mp) for mp in merged):
                warnings.append(f"{ch.name}: sources have no listings in the guide window")

            # Its logo: the one picked on the Channels page, or its best-ranked source's (logos.py).
            logo = logos.for_channel(ch, enabled, icons, logo_prefs, base=logo_base)
            if logo.note:
                warnings.append(f"{ch.name}: {logo.note}")
            number = _fmt_number(ch.number)
            out_channels.append(OutChannel(ch.output_id, ch.name, logo.url, number))
            merged_all.append((ch, number, merged))

    # "Teams TBA" in the top source, the teams in another: take them from there.
    from_sources = 0
    for _, _, merged in merged_all:
        for mp in merged:
            if "_alts" not in mp.data:
                continue
            data = {k: v for k, v in mp.data.items() if k != "_alts"}
            found = teams_from_sources(data, mp.data["_alts"])
            if found:
                data, fld, src = found
                history.record(mp.steps, "tba_sources", mp.data, data, source=src)
                mp.provenance = {**mp.provenance, fld: src}
                from_sources += shown(mp)
            mp.data = data
    if from_sources:
        log.info("Filled %d TBA listings from other sources", from_sources)

    # A show's league, from its listings that say it, for its listings that don't.
    sports.set_show_leagues(sports.learn_show_leagues(mp.data for _, _, merged in merged_all for mp in merged))

    # Your fixes: what each says about its show goes with the listing from here on.
    fixer = Fixes(values.get("fixes"))

    def fix(ch: OutputChannel, mp, data: dict) -> dict:
        notes = fixer.notes(ch, data, mp.steps)
        if notes == {k: data[k] for k in fixes.NOTES if k in data}:
            return data
        mp.steps[:] = [x for x in mp.steps if x["r"] != "fixed"]
        if notes:
            history.record(mp.steps, "fixed", force=True, type=notes.get("_sort_as"), skip=notes.get("_skip"))
        return {**{k: v for k, v in data.items() if k not in fixes.NOTES}, **notes}

    if fixer:
        for ch, _, merged in merged_all:
            for mp in merged:
                mp.data = fix(ch, mp, mp.data)

    def uses(rule: str, d: dict) -> bool:
        """Whether a rule is used on a listing: it's on, and no fix keeps it off."""
        return choices.on(rule) and not fixes.skips(d, rule)

    # A one-off event whose source names its teams on some channels only.
    if choices.on("same_event"):
        everything = [(ch, mp) for ch, _, merged in merged_all for mp in merged]
        for i, (sub_title, givers) in oneoff.find_teams([(mp.start, mp.stop, mp.data) for _, mp in everything]).items():
            ch, mp = everything[i]
            if not uses("same_event", mp.data):
                continue
            data = {**mp.data, "sub_title": sub_title}
            history.record(mp.steps, "same_event", mp.data, data, **{
                "from": [[everything[j][0].id, everything[j][1].start] for j in givers[:3]]})
            mp.data = fix(ch, mp, data) if fixer else data
            mp.provenance = {**mp.provenance, "sub_title": "guess:same event on another channel"}

    if tba or replays or college:
        progress.update(stage="Checking games with ESPN", done=None, total=None, unit="")
    college_found = encored = 0
    if college:
        college.prefetch([(mp.data, mp.start, mp.stop) for _, _, merged in merged_all for mp in merged])
        for _, _, merged in merged_all:
            for mp in merged:
                if uses("college_league", mp.data) and (code := college.league(mp.data, mp.start, mp.stop)):
                    # "Drake at Michigan State": no league said. _espn_league: for the ESPN page.
                    mp.data = {**mp.data, "_league": code, "_espn_league": code}
                    history.record(mp.steps, "college_league", force=True)
                    college_found += shown(mp)
    if tba or replays:
        listings = [(mp.data, mp.start, mp.stop) for _, _, merged in merged_all for mp in merged]
        if replays:
            replays.prefetch(listings)
        elif tba:
            espn.fetch_days(tba.days_needed(listings))
    if note_finder:
        progress.update(stage="Checking games with ESPN", done=None, total=None, unit="")
        note_finder.prefetch([(mp.data, mp.start, mp.stop) for _, _, merged in merged_all for mp in merged])
    teams_filled, marked = 0, {"espn_live": 0, "espn_replay": 0}
    ready = []  # (channel, number, programme, data, provenance): filled in, not yet formatted
    live_titles = tba_live = joined_live = 0
    try:
        tz = ZoneInfo(values.get("timezone") or "UTC")
    except Exception:  # noqa: BLE001 - a bad setting shouldn't stop the build
        tz = ZoneInfo("UTC")

    def with_aligned(d: dict) -> dict:
        """`d` with the categories another source gives the slot, when it has none (Sky's "Live
        Abu Dhabi F1 GP: Practice 3"): the guessing stage adds them later."""
        if d.get("categories") or not (cats := (d.get("_aligned") or {}).get("categories")):
            return d
        return {**d, "categories": cats}

    def local_day(ts: int) -> str:
        return datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")

    for ch, number, merged in merged_all:
        for mp in sorted(merged, key=lambda m: m.start):  # encores look back at earlier airings
            data, prov = mp.data, mp.provenance
            if uses("repeat_date", data) and (dated := flags.own_day(data, local_day(mp.start))) and \
                    formatter.classify(with_aligned(data), mp.start, mp.stop)["id"] not in sportsort.SPORTS_TYPES:
                # Not a game: one replayed the same evening was played that day.
                history.record(mp.steps, "repeat_date", data, dated[0])
                data = dated[0]
            check = {}  # why ESPN changed nothing, for the ESPN page
            filled = tba.fill(data, mp.start, mp.stop, ch.name) if tba else None
            if filled and uses("espn_teams", data):
                teams_filled += shown(mp)
                before = data
                data, field = filled
                history.record(mp.steps, "espn_teams", before, data)
                prov = {**prov, field: "espn"}
                if uses("espn_live", data) and not data.get("is_live") and not dated_before(data, local_day(mp.start)):
                    # ESPN has the game at the listing's time: the live airing.
                    before = data
                    data, fields = as_live(data)
                    history.record(mp.steps, "espn_live", before, data)
                    prov = {**prov, **{f: "espn" for f in fields}}
                    tba_live += shown(mp)
            elif tba and tba.last_reason and not filled:
                # A TBA game ESPN couldn't place: maybe an encore of one this channel aired.
                encore = encores.fill(data, mp.start, mp.stop, ch.id, tba.last_reason) \
                    if uses("espn_encore", data) else None
                if encore:
                    before = data
                    data, fields = encore
                    encored += shown(mp)
                    history.record(mp.steps, "espn_encore", before, data)
                    prov = {**prov, **{f: "espn" for f in fields}}
                else:
                    check["tba"] = tba.last_reason
            if tba and tba.last_reason and shown(mp):  # earlier ones are remembered (encores.py)
                encores.record(ch.id, mp.start, mp.stop, mp.data, data.get("_espn"))
            replay = replays.check(data, mp.start, mp.stop) if replays else None
            by = "espn_live" if replays and replays.last_reason == "live" else "espn_replay"
            if replay and uses(by, data):
                before = data
                data, fields = replay
                marked[by] += shown(mp)
                history.record(mp.steps, by, before, data)
                prov = {**prov, **{f: "espn" for f in fields}}
            elif replays and replays.last_reason and not replay:
                check["replay"] = replays.last_reason
            if (uses("espn_joined", data) and replays.last_reason == "in_progress" and data.get("is_new")
                    and not data.get("previously_shown")):
                # ESPN has the game on now, and the source calls this New: coverage joined in
                # progress (TSN's 30 minutes of Texans at Steelers), not a replay.
                before = data
                data, fields = as_live(data)
                history.record(mp.steps, "espn_joined", before, data)
                prov = {**prov, **{f: "guess:the game is on now" for f in fields}}
                joined_live += shown(mp)
            elif uses("live_title", data) and not (
                    replays and (replays.last_reason == "marked" or replay and uses(by, data))):
                # "Live EFL: Bolton v Blackburn", "Live Abu Dhabi F1 GP: Qualifying": live by
                # its title, ESPN covering it or not.
                titled = live_in_title(data, local_day(mp.start), lambda d=data, mp=mp: formatter.classify(
                    with_aligned(d), mp.start, mp.stop)["id"] in sportsort.SPORTS_TYPES)
                if titled:
                    history.record(mp.steps, "live_title", data, titled[0])
                    data, fields = titled
                    prov = {**prov, **{f: "guess:the title says Live" for f in fields}}
                    live_titles += shown(mp)
            if check:
                data = {**data, "_espn_check": check}
            if note_finder and (note := note_finder.note(data, mp.start, mp.stop)):
                data = {**data, "_espn_note": note}  # for {event_note}
            if fixer.any_teams:
                data = fix(ch, mp, data)  # a fix for two teams ESPN has just named
            ready.append((ch, number, mp, data, prov))

    # Categories for listings that would otherwise fall into Other (and ads' other airings).
    def kind(d):
        tid = formatter.classify(d)["id"]
        if tid == "other":
            return "ad" if formatter.is_ad(d) else "other"
        return "sport" if tid in sportsort.SPORTS_TYPES else "typed"

    classic_cats = formatter.sorter.cats[sportsort.CLASSICS]  # one airing's, not the title's
    news_channels = {ch.id for ch, *_ in ready if guessing.NEWS_CHANNEL.search(ch.name or "")}
    for i, (cats, why) in guessing.guess([(ch.id, data) for ch, _, _, data, _ in ready], kind,
                                         classic_cats, choices.known, news_channels).items():
        ch, number, mp, data, prov = ready[i]
        history.record(mp.steps, GUESS_RULES[why], data, {**data, "categories": cats},
                       source=(data.get("_aligned") or {}).get("source") if why == guessing.SAME_SLOT else None)
        ready[i] = (ch, number, mp, {**data, "categories": cats}, {**prov, "categories": f"guess:{why}"})

    # Details from TMDB, after the guesses: news and sports channels' shows are typed by then,
    # and its genres can still take what's left in Other out of it.
    tmdb_filled = _tmdb_stage(ready, formatter, tmdb_opts, warnings, shown, trial) if tmdb_opts.enabled else None
    tmdb_note = f", {tmdb_filled} filled from TMDB" if tmdb_filled else ""

    # Flags beyond what sources say, now that TMDB has added episodes and dates: the same
    # episode on other channels, replays of a show that aired live, repeats by the date their
    # description says they're from or their first-aired date, and live newscasts; for games and events with no flags, the same
    # broadcast on another channel, a date before today, an earlier showing, and classics.
    # First, air dates that are only a previous showing's (when the game was played: {played},
    # and whether it's a classic).
    echoes = flags.previous_showings([(data, mp.start, local_day(mp.start)) for _, _, mp, data, _ in ready]) \
        if choices.on("previous_showing") else {}
    for i, played in echoes.items():
        if fixes.skips(ready[i][3], "previous_showing"):
            continue
        ch, number, mp, data, prov = ready[i]
        history.record(mp.steps, "previous_showing", force=True, played=played)
        ready[i] = (ch, number, mp, {**data, "_played": played}, prov)
    types = [formatter.classify(data, mp.start, mp.stop)["id"] for _, _, mp, data, _ in ready]
    competitions =[t in (sportsort.GAMES, sportsort.EVENTS) for t in types]
    lent: dict[str, dict[int, set[int]]] = defaultdict(dict)  # rule -> listing -> the ones it went by

    def lenders(found: set[int] | None) -> list[list[int]]:
        """Which airings those were: [[channel id, start], …], the first few."""
        return [[ready[j][0].id, ready[j][2].start] for j in sorted(found or ())[:3]]

    simulcasts = flags.share_simulcasts([(data, mp.start) for _, _, mp, data, _ in ready], competitions,
                                        lent["simulcast"], choices.simulcast_within) if choices.on("simulcast") else {}
    reaired = flags.reaired_games([(data, mp.start) for _, _, mp, data, _ in ready],
                                  [t == sportsort.GAMES for t in types], lent["aired_earlier"],
                                  choices.aired_earlier_within,
                                  [(ch.id, mp.stop) for ch, _, mp, _, _ in ready]) if choices.on("aired_earlier") else {}
    shared = flags.share_episodes([(data, mp.start) for _, _, mp, data, _ in ready],
                                  [t not in sportsort.SPORTS_TYPES and t != "news" for t in types],
                                  lent["same_episode"]) if choices.on("same_episode") else {}
    replayed = flags.replays_of_live([(data, mp.start) for _, _, mp, data, _ in ready],
                                     [t in (sportsort.SHOWS, "news") for t in types], lent["aired_live"]) \
        if choices.on("aired_live") else {}
    simulcasts, reaired, shared, replayed = (
        {i: got for i, got in found.items() if not fixes.skips(ready[i][3], rule)}
        for rule, found in (("simulcast", simulcasts), ("aired_earlier", reaired), ("same_episode", shared),
                            ("aired_live", replayed)))
    def minutes(ts: int) -> int:
        t = datetime.fromtimestamp(ts, tz)
        return t.hour * 60 + t.minute

    newscasts: dict[int, list[tuple[str | None, int]]] = defaultdict(list)
    for (ch, _, mp, data, _), t in zip(ready, types):
        if t == "news" and data.get("is_new"):
            newscasts[ch.id].append((data.get("title"), minutes(mp.start)))
    behind = {cid: flags.news_clock(found) for cid, found in newscasts.items()}
    flagged = {"on time": 0, "shared": len(shared), "replays": len(replayed), "repeats": 0, "live news": 0,
               "simulcasts": len(simulcasts), "dated games": 0, "re-aired games": 0, "classics": 0,
               "live titles": 0}

    def flag(i: int, rule: str, got: tuple[dict, list[str]], why: dict[str, str], **details) -> dict:
        """Listing i after a flag rule: noted in its history, and in `why` for each field."""
        new, fields = got
        history.record(ready[i][2].steps, rule, data, new, **{"from": lenders(lent[rule].get(i))}, **details)
        why.update({f: f"guess:{FLAG_REASONS[rule]}" for f in fields})
        return new

    for i, (ch, number, mp, data, prov) in enumerate(ready):
        why: dict[str, str] = {}
        day, aired = local_day(mp.start), data.get("original_air_date")
        if i in shared:
            data = flag(i, "same_episode", shared[i], why)
            aired = data.get("original_air_date")
        if uses("placeholder_repeat", data) and (guessing.is_placeholder(data.get("title")) or formatter.is_ad(data)) \
                and (got := flags.nothing_to_repeat(data)):
            data = flag(i, "placeholder_repeat", got, why)
            aired = None
        if i not in replayed and uses("timed_news", data) and (got := flags.news_on_time(
                data, types[i], minutes(mp.start), behind.get(ch.id, 0), choices.taped)):
            data = flag(i, "timed_news", got, why)
            flagged["on time"] += 1
        if i in replayed:  # not New, and not flagged Repeat either
            data = flag(i, "aired_live", replayed[i], why)
        elif uses("desc_dated", data) and (got := flags.dated_in_desc(data, day)):
            data = flag(i, "desc_dated", got, why)
            flagged["repeats"] += 1
        elif uses("first_aired", data) and (got := flags.repeat_by_date(data, day)):
            data = flag(i, "first_aired", got, why, aired=aired)
            flagged["repeats"] += 1
        if uses("live_news", data) and (got := flags.live_news(data, types[i], choices.taped)):
            data = flag(i, "live_news", got, why)
            flagged["live news"] += 1
        if uses("live_title", data) and types[i] in sportsort.SPORTS_TYPES and \
                (got := live_in_title(data, day, lambda: True)):
            # Sport only by the categories guessed since the ESPN check ("Live Bobsleigh").
            data = flag(i, "live_title", got, why)
            flagged["live titles"] += 1
        elif i in simulcasts:
            data = flag(i, "simulcast", simulcasts[i], why)
        elif uses("dated_game", data) and competitions[i] and (got := flags.dated_replay(data, day)):
            data = flag(i, "dated_game", got, why, aired=aired)
            flagged["dated games"] += 1
        elif i in reaired:
            data = flag(i, "aired_earlier", reaired[i], why)
            flagged["re-aired games"] += 1
        elif uses("classic", data) and types[i] in (sportsort.CLASSICS, *sportsort.REPLAYS) \
                and (got := flags.classic_repeat(data)):
            data = flag(i, "classic", got, why, category=types[i] != sportsort.CLASSICS and sportsort.replay_category(data))
            flagged["classics"] += 1
        if why:
            ready[i] = (ch, number, mp, data, {**prov, **why})
    log.info("Flags: %d listings filled from the same episode elsewhere, %d replays of a live show, "
             "%d repeats by date, %d live newscasts and %d more by their time; games and events: %d from the same broadcast "
             "elsewhere, %d dated before today, %d aired earlier, %d classics, %d more live from their titles; "
             "%d air dates that were a previous showing's",
             flagged["shared"], flagged["replays"], flagged["repeats"], flagged["live news"], flagged["on time"],
             flagged["simulcasts"], flagged["dated games"], flagged["re-aired games"], flagged["classics"],
             flagged["live titles"], len(echoes))

    # College teams' poll ranks ({away_rank}, {home_rank}, {matchup_ranked}), from ESPN.
    if choices.on("ranks"):
        progress.update(stage="Looking up college rankings", done=None, total=None, unit="")
        ranker = Ranker(tz)
        for i, (ch, number, mp, data, prov) in enumerate(ready):
            if not shown(mp) or fixes.skips(data, "ranks"):
                continue
            try:
                got = ranker.ranks(data, mp.start, types[i])
            except Exception:  # noqa: BLE001 - ranks must never stop a build
                log.exception("Looking up ranks for %r failed", data.get("sub_title") or data.get("title"))
                got = None
            if got:
                info = sports.parse_sports(data.get("title"), data.get("sub_title"), data.get("categories") or [],
                                           data.get("_league"))
                history.record(mp.steps, "ranks", force=True, **got, away_name=info.away_team, home_name=info.home_team)
                ready[i] = (ch, number, mp, {**data, "_ranks": got}, prov)
        log.info("Ranks: %d games ranked from ESPN's game, %d from the current poll",
                 ranker.from_games, ranker.from_polls)

    # What a game is ({event_note}), for its listings on other channels that don't say:
    # ESPNews's "Command Center: Indiana at BYU" gets ESPN's "CFP First Round".
    if formatter.uses("event_note"):
        notes = formatter.share_notes([(data, mp.start) for _, _, mp, data, _ in ready],
                                      [t in (sportsort.GAMES, sportsort.GAME_REPLAYS) for t in types],
                                      lent["event_note"])
        for i, note in notes.items():
            ch, number, mp, data, prov = ready[i]
            ready[i] = (ch, number, mp, {**data, "_shared_note": note,
                                         "_shared_from": lenders(lent["event_note"].get(i))}, prov)
        log.info("Event notes: %d games given the note of the same game on another channel", len(notes))

    # What aired before the guide starts has done its part.
    ready = [r for r in ready if shown(r[2])]

    # Artwork: ask game-thumbs about the teams as they'll be formatted (after ESPN's fills).
    if formatter.art_base:
        progress.update(stage="Formatting" if trial else "Checking artwork with game-thumbs", done=None, total=None, unit="")
        try:
            keys = set()
            for i, (_, _, mp, data, _) in enumerate(ready):
                # Only the listings whose artwork goes by the answers.
                if checks_thumbs(formatter.classify(data, mp.start, mp.stop)):
                    info = espn.with_school_names(sports.parse_sports(
                        data.get("title"), data.get("sub_title"), data.get("categories"), data.get("_league")))
                    wanted = thumbs.wanted(info.league, info.away_team, info.home_team)
                    keys |= wanted
                    if trial and (new := thumbs.unknown(wanted)):
                        unasked[i] = new
            if not trial:
                thumbs.prefetch(formatter.art_base, keys)
        except Exception:  # noqa: BLE001 - art checks must never stop a build
            log.exception("Checking artwork with game-thumbs failed")

    for ch, number, mp, data, prov in ready:
        out = formatter.format(data, mp.start, mp.stop, mp.steps)
        xml_progs.append((ch.output_id, mp.start, mp.stop, out))
        out_rows.append({
            "channel_id": ch.id,
            "start": mp.start,
            "stop": mp.stop,
            "data": {**data, "_prov": prov, "_sources": mp.sources, "_method": mp.method, "_out": out,
                     "_steps": mp.steps},
        })

    notes = []
    tba_filled = (teams_filled + encored) if tba else 0
    if tba_filled:
        notes.append(f"{tba_filled} TBA game{'' if tba_filled == 1 else 's'} filled")
    if college_found:
        notes.append(f"{college_found} college league{'' if college_found == 1 else 's'} added")
    if replayed_games := marked["espn_replay"]:
        notes.append(f"{replayed_games} replay{'' if replayed_games == 1 else 's'} marked")
    live = (marked["espn_live"] + tba_live + joined_live) if replays else 0
    if live:
        notes.append(f"{live} live game{'' if live == 1 else 's'} marked")
    espn_note = (f", {' and '.join(notes)} from ESPN" if notes else "") + tmdb_note
    if tba and tba.checked:
        log.info("ESPN: filled %d of %d TBA listings, and %d encores from earlier airings", teams_filled,
                 tba.checked, encored)
    if note_finder:
        log.info("ESPN: notes for %d games", note_finder.found)
    if live_titles or joined_live:
        log.info("Marked %d games and events live from their titles, %d joined in progress", live_titles,
                 joined_live)
    if replays and replays.checked:
        log.info("ESPN: marked %d replays (%d dated) of %d games checked", replayed_games, replays.dated,
                 replays.checked)
    return Made(out_channels, xml_progs, out_rows, espn_note, {
        "tba": tba_filled if tba else None,
        "college": college_found if college else None,
        "replays": replayed_games if replays else None,
        "tmdb": tmdb_filled,
    }, encores, unasked)


def _build() -> int:
    _inputs.clear()
    _inputs["settings_at"] = time.time()
    started = int(time.time())
    with session_scope() as s:
        run = BuildRun(started_at=started, status="running", warnings=[])
        s.add(run)
        s.flush()
        run_id = run.id
        values = settings_store.get_all(s)
        apply_ignore_rules(s, values)

    warnings: list[str] = []
    window = guide_window()
    try:
        made = make(values, window, warnings)
        progress.update(stage="Writing the guide file")
        write_xmltv(made.channels, made.programmes)
        progress.update(stage="Saving for the Guide page")

        with session_scope() as s:
            s.execute(delete(OutputProgramme))
            for i in range(0, len(made.rows), 5000):
                s.execute(insert(OutputProgramme), made.rows[i : i + 5000])
            run = s.get(BuildRun, run_id)
            run.status = "ok"
            run.finished_at = int(time.time())
            run.channels = len(made.channels)
            run.programmes = len(made.programmes)
            run.warnings = warnings[:500]
            run.message = f"{len(made.channels)} channels, {len(made.programmes)} listings" + made.note
            run.stats = made.stats
            old = s.scalars(select(BuildRun.id).order_by(BuildRun.id.desc()).offset(50)).all()
            if old:
                s.execute(delete(BuildRun).where(BuildRun.id.in_(old)))
        preview.forget()  # previews describe the old guide
        if made.encores:
            encore_memory.save(made.encores.recorded, window[0])
        log.info("Build %s finished: %d channels, %d programmes", run_id, len(made.channels), len(made.programmes))
        progress.set_result(message=f"{len(made.channels):,} channels, {len(made.programmes):,} listings{made.note}",
                            warnings=len(warnings))
    except Exception as exc:
        log.exception("Build failed")
        with session_scope() as s:
            run = s.get(BuildRun, run_id)
            run.status = "error"
            run.finished_at = int(time.time())
            run.message = errors.describe(exc)[:2000]
            run.warnings = warnings[:500]
        progress.set_result(ok=False, message=errors.describe(exc))
    try:
        espn.save_cache()  # so a restart doesn't start cold
    except Exception:  # noqa: BLE001
        log.warning("Couldn't save the ESPN cache", exc_info=True)
    return run_id
