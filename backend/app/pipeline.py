"""Build the final guide: merge every selected channel and write the XMLTV output."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import selectinload

from . import logos, preview, progress, settings_store
from .db import session_scope
from .formatting import flags, guessing, notetext, sports, sportsort
from .formatting.formats import ART_TYPES as ART_TYPE_IDS
from .formatting.formats import Formatter, normalize_formats
from .ignore import apply_ignore_rules
from .merge.engine import MergeOptions, Prog, find_outliers, merge_channel
from .metadata import enrich as tmdb_enrich
from .metadata import store as tmdb_store
from .metadata import tmdb
from .metadata.tmdb import Tmdb
from .models import BuildRun, OutputChannel, OutputProgramme, Source, SourceProgramme
from .output.xmltv_writer import OutChannel, write_xmltv
from .sources import ingest
from .sources.ingest import guide_window, is_stale, load_lock
from .sportsdata import espn, teamindex
from .sportsdata import encores as encore_memory
from .sportsdata import thumbs
from .sportsdata.college import CollegeFinder
from .sportsdata.encores import EncoreFiller
from .sportsdata.ranks import Ranker
from .sportsdata.notes import NoteFinder
from .sportsdata.replays import ReplayFinder, as_live, dated_before, live_in_title
from .sportsdata.tba import TbaFiller, teams_from_sources

log = logging.getLogger(__name__)
_build_lock = threading.Lock()
# What the running (or last) build read: "settings_at", when it read settings and formats, and
# "saves", how many source saves it saw (ingest.saves()). The scheduler compares these with
# changes made during the build to decide whether another build should follow.
_inputs: dict[str, float] = {}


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


ART_TYPES = set(ART_TYPE_IDS)


def formatter_inputs(values: dict, formats: dict | None = None) -> dict:
    """Everything a Formatter is made from: the formats and the settings it reads."""
    return {
        "formats": formats or normalize_formats(values.get("formats")),
        "timezone": values.get("timezone") or "UTC",
        "gamethumbs_base_url": values.get("gamethumbs_base_url") or "",
        "new_film_years": values.get("new_film_years", 1),
        "matchup_style": values.get("matchup_style", "listing"),
        "rank_style": values.get("rank_style", "hash"),
        "sport_naming": values.get("sport_naming", "viewer"),
        "event_note_source": values.get("event_note_source", "listing"),
        "drop_sponsors": values.get("drop_sponsors", True),
        "sponsor_lines": notetext.sponsor_lines(values),
        "live_replaces_new": values.get("live_replaces_new", True),
        "premiere_replaces_new": values.get("premiere_replaces_new", True),
        "own_team_names": values.get("own_team_names") or "",
    }


def make_formatter(values: dict, formats: dict | None = None) -> Formatter:
    i = dict(formatter_inputs(values, formats))
    return Formatter(i.pop("formats"), i.pop("timezone"), i.pop("gamethumbs_base_url"), **i)


def _fmt_number(n: float | None) -> str | None:
    if n is None:
        return None
    return str(int(n)) if float(n).is_integer() else str(n)


def _tmdb_stage(ready: list, formatter: Formatter, opts: tmdb_enrich.Options, warnings: list[str]) -> str:
    """Fill listings in from TMDB, in place. Returns how many listings it filled."""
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
            )
            calls = api.calls
        for i, (data, filled) in changed.items():
            ch, number, mp, _, prov = ready[i]
            ready[i] = (ch, number, mp, data, {**prov, **filled})
        titles = list(enricher.titles.values())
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
        run_id = _build()
        preview.warm()  # the Formats page's preview of the new guide, ready before it's opened
        return run_id
    finally:
        _build_lock.release()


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

    opts = merge_options(values)
    formatter = make_formatter(values)
    tba = TbaFiller() if values.get("espn_fill_tba", True) else None
    replays = ReplayFinder(values.get("timezone")) if values.get("espn_mark_replays", True) else None
    college = CollegeFinder() if tba or replays else None
    note_finder = NoteFinder() if formatter.uses("event_note") else None  # ESPN's notes, only when a format shows them
    window = guide_window()
    encores = EncoreFiller(encore_memory.load(window[0]), values.get("timezone")) if tba else None
    tmdb_opts = tmdb_enrich.options(values)
    warnings: list[str] = []
    out_channels: list[OutChannel] = []
    out_rows: list[dict] = []
    xml_progs: list[tuple[str, int, int, dict]] = []
    merged_all: list[tuple[OutputChannel, str | None, list]] = []

    try:
        if values.get("espn_fill_tba", True) or values.get("espn_mark_replays", True):
            progress.update(stage="Checking games with ESPN", done=None, total=None, unit="")
            try:
                teamindex.refresh()  # once a week: tells a listing's league from its team names
            except Exception:  # noqa: BLE001 - the saved index (or none) will do
                log.warning("Couldn't refresh the team index", exc_info=True)
        # Sources can't save while their programmes are read, so the build sees each one whole.
        # (Downloads go on; only saving waits, a few seconds.)
        with load_lock, session_scope() as s:
            _inputs["saves"] = ingest.saves()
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
                    warnings.append(f"{ch.name}: every source is stale, using the last good data")
                use = fresh or mappings

                per_source: list[list[Prog]] = []
                for rank, m in enumerate(use):
                    rows = s.execute(
                        select(SourceProgramme.start, SourceProgramme.stop, SourceProgramme.data).where(
                            SourceProgramme.source_id == m.source_id,
                            SourceProgramme.xmltv_id == m.xmltv_id,
                            SourceProgramme.stop > window[0],
                            SourceProgramme.start < window[1],
                        )
                    ).all()
                    # Genres and a date at the end of a description: "… (Crime drama, Action) - 2026-11-28";
                    # a matchup run into its start: "Tottenham Hotspur v ArsenalBitter north London …".
                    per_source.append([Prog(m.source_id, rank, r.start, r.stop,
                                            sports.matchup_in_description(guessing.from_description(r.data)))
                                       for r in rows])

                # Drop a source whose schedule clearly belongs to a different channel.
                outliers = find_outliers(per_source, opts.title_similarity)
                if outliers:
                    for i, best in sorted(outliers.items()):
                        name = sources[use[i].source_id].name
                        warnings.append(
                            f"{ch.name}: left out {name} ({use[i].xmltv_id}); its schedule matches the other "
                            f"sources only {best:.0%} of the time. Check the mapping or the source's time offset."
                        )
                    per_source = [p for i, p in enumerate(per_source) if i not in outliers]

                merged = merge_channel(per_source, opts)
                if not mappings:
                    warnings.append(f"{ch.name}: no source channel mapped")
                elif not merged:
                    warnings.append(f"{ch.name}: sources have no programmes in the guide window")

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
                    mp.provenance = {**mp.provenance, fld: src}
                    from_sources += 1
                mp.data = data
        if from_sources:
            log.info("Filled %d TBA listings from other sources", from_sources)

        # A show's league, from its listings that say it, for its listings that don't.
        sports.set_show_leagues(sports.learn_show_leagues(mp.data for _, _, merged in merged_all for mp in merged))
        if tba or replays:
            progress.update(stage="Checking games with ESPN", done=None, total=None, unit="")
            listings = [(mp.data, mp.start, mp.stop) for _, _, merged in merged_all for mp in merged]
            college.prefetch(listings)
            for _, _, merged in merged_all:
                for mp in merged:
                    if code := college.league(mp.data, mp.start, mp.stop):
                        # "Drake at Michigan State": no league said. _espn_league: for the ESPN page.
                        mp.data = {**mp.data, "_league": code, "_espn_league": code}
            listings = [(mp.data, mp.start, mp.stop) for _, _, merged in merged_all for mp in merged]
            if replays:
                replays.prefetch(listings)
            elif tba:
                espn.fetch_days(tba.days_needed(listings))
        if note_finder:
            progress.update(stage="Checking games with ESPN", done=None, total=None, unit="")
            note_finder.prefetch([(mp.data, mp.start, mp.stop) for _, _, merged in merged_all for mp in merged])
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
                check = {}  # why ESPN changed nothing, for the ESPN page
                filled = tba.fill(data, mp.start, mp.stop, ch.name) if tba else None
                if filled:
                    data, field = filled
                    prov = {**prov, field: "espn"}
                    if replays and not data.get("is_live") and not dated_before(data, local_day(mp.start)):
                        # ESPN has the game at the listing's time: the live airing.
                        data, fields = as_live(data)
                        prov = {**prov, **{f: "espn" for f in fields}}
                        tba_live += 1
                elif tba and tba.last_reason:
                    # A TBA game ESPN couldn't place: maybe an encore of one this channel aired.
                    encore = encores.fill(data, mp.start, mp.stop, ch.id, tba.last_reason)
                    if encore:
                        data, fields = encore
                        prov = {**prov, **{f: "espn" for f in fields}}
                    else:
                        check["tba"] = tba.last_reason
                if tba and tba.last_reason:
                    encores.record(ch.id, mp.start, mp.stop, mp.data, data.get("_espn"))
                replay = replays.check(data, mp.start, mp.stop) if replays else None
                if replay:
                    data, fields = replay
                    prov = {**prov, **{f: "espn" for f in fields}}
                elif replays and replays.last_reason:
                    check["replay"] = replays.last_reason
                if (replays and replays.last_reason == "in_progress" and data.get("is_new")
                        and not data.get("previously_shown")):
                    # ESPN has the game on now, and the source calls this New: coverage joined in
                    # progress (TSN's 30 minutes of Texans at Steelers), not a replay.
                    data, fields = as_live(data)
                    prov = {**prov, **{f: "guess:the game is on now" for f in fields}}
                    joined_live += 1
                elif not (replays and replays.last_reason in ("marked", "live")):
                    # "Live EFL: Bolton v Blackburn", "Live Abu Dhabi F1 GP: Qualifying": live by
                    # its title, ESPN covering it or not.
                    titled = live_in_title(data, local_day(mp.start), lambda d=data, mp=mp: formatter.classify(
                        with_aligned(d), mp.start, mp.stop)["id"] in sportsort.SPORTS_TYPES)
                    if titled:
                        data, fields = titled
                        prov = {**prov, **{f: "guess:the title says Live" for f in fields}}
                        live_titles += 1
                if check:
                    data = {**data, "_espn_check": check}
                if note_finder and (note := note_finder.note(data, mp.start, mp.stop)):
                    data = {**data, "_espn_note": note}  # for {event_note}
                ready.append((ch, number, mp, data, prov))

        # Categories for listings that would otherwise fall into Other (and ads' other airings).
        def kind(d):
            tid = formatter.classify(d)["id"]
            if tid == "other":
                return "ad" if formatter.is_ad(d) else "other"
            return "sport" if tid in sportsort.SPORTS_TYPES else "typed"

        classic_cats = formatter.sorter.cats[sportsort.CLASSICS]  # one airing's, not the title's
        for i, (cats, why) in guessing.guess([(ch.id, data) for ch, _, _, data, _ in ready], kind,
                                             classic_cats).items():
            ch, number, mp, data, prov = ready[i]
            ready[i] = (ch, number, mp, {**data, "categories": cats}, {**prov, "categories": f"guess:{why}"})

        # Details from TMDB, after the guesses: news and sports channels' shows are typed by then,
        # and its genres can still take what's left in Other out of it.
        tmdb_filled = _tmdb_stage(ready, formatter, tmdb_opts, warnings) if tmdb_opts.enabled else None
        tmdb_note = f", {tmdb_filled} filled from TMDB" if tmdb_filled else ""

        # Flags beyond what sources say, now that TMDB has added episodes and dates: the same
        # episode on other channels, replays of a show that aired live, repeats by the date their
        # description says they're from or their first-aired date, and live newscasts; for games and events with no flags, the same
        # broadcast on another channel, a date before today, an earlier showing, and classics.
        # First, air dates that are only a previous showing's (when the game was played: {played},
        # and whether it's a classic).
        echoes = flags.previous_showings([(data, mp.start, local_day(mp.start)) for _, _, mp, data, _ in ready])
        for i, played in echoes.items():
            ch, number, mp, data, prov = ready[i]
            ready[i] = (ch, number, mp, {**data, "_played": played}, prov)
        types = [formatter.classify(data, mp.start, mp.stop)["id"] for _, _, mp, data, _ in ready]
        competitions =[t in (sportsort.GAMES, sportsort.EVENTS) for t in types]
        simulcasts = flags.share_simulcasts([(data, mp.start) for _, _, mp, data, _ in ready], competitions)
        reaired = flags.reaired_games([(data, mp.start) for _, _, mp, data, _ in ready],
                                      [t == sportsort.GAMES for t in types])
        shared = flags.share_episodes([(data, mp.start) for _, _, mp, data, _ in ready],
                                      [t not in sportsort.SPORTS_TYPES and t != "news" for t in types])
        replayed = flags.replays_of_live([(data, mp.start) for _, _, mp, data, _ in ready],
                                         [t in (sportsort.SHOWS, "news") for t in types])
        flagged = {"shared": len(shared), "replays": len(replayed), "repeats": 0, "live news": 0,
                   "simulcasts": len(simulcasts), "dated games": 0, "re-aired games": 0, "classics": 0,
                   "live titles": 0}
        for i, (ch, number, mp, data, prov) in enumerate(ready):
            why: dict[str, str] = {}
            if i in shared:
                data, fields = shared[i]
                why.update({f: "guess:same episode on another channel" for f in fields})
            if i in replayed:  # not New, and not flagged Repeat either
                data, fields = replayed[i]
                why.update({f: "guess:aired live earlier" for f in fields})
            elif got := flags.dated_in_desc(data, local_day(mp.start)):
                data, fields = got
                why.update({f: "guess:the description says when it's from" for f in fields})
                flagged["repeats"] += 1
            elif got := flags.repeat_by_date(data, local_day(mp.start)):
                data, fields = got
                why.update({f: "guess:first aired before this day" for f in fields})
                flagged["repeats"] += 1
            if got := flags.live_news(data, types[i]):
                data, fields = got
                why.update({f: "guess:a new newscast" for f in fields})
                flagged["live news"] += 1
            if types[i] in sportsort.SPORTS_TYPES and (got := live_in_title(data, local_day(mp.start), lambda: True)):
                # Sport only by the categories guessed since the ESPN check ("Live Bobsleigh").
                data, fields = got
                why.update({f: "guess:the title says Live" for f in fields})
                flagged["live titles"] += 1
            elif i in simulcasts:
                data, fields = simulcasts[i]
                why.update({f: "guess:the same broadcast on another channel" for f in fields})
            elif competitions[i] and (got := flags.dated_replay(data, local_day(mp.start))):
                data, fields = got
                why.update({f: "guess:the source dates it before this day" for f in fields})
                flagged["dated games"] += 1
            elif i in reaired:
                data, fields = reaired[i]
                why.update({f: "guess:the game aired earlier" for f in fields})
                flagged["re-aired games"] += 1
            elif types[i] == sportsort.CLASSICS and (got := flags.classic_repeat(data)):
                data, fields = got
                why.update({f: "guess:a classic" for f in fields})
                flagged["classics"] += 1
            if why:
                ready[i] = (ch, number, mp, data, {**prov, **why})
        log.info("Flags: %d listings filled from the same episode elsewhere, %d replays of a live show, "
                 "%d repeats by date, %d live newscasts; games and events: %d from the same broadcast "
                 "elsewhere, %d dated before today, %d aired earlier, %d classics, %d more live from their titles; "
                 "%d air dates that were a previous showing's",
                 flagged["shared"], flagged["replays"], flagged["repeats"], flagged["live news"],
                 flagged["simulcasts"], flagged["dated games"], flagged["re-aired games"], flagged["classics"],
                 flagged["live titles"], len(echoes))

        # College teams' poll ranks ({away_rank}, {home_rank}, {matchup_ranked}), from ESPN.
        if tba or replays:
            progress.update(stage="Looking up college rankings", done=None, total=None, unit="")
            ranker = Ranker(tz)
            for i, (ch, number, mp, data, prov) in enumerate(ready):
                try:
                    got = ranker.ranks(data, mp.start, types[i])
                except Exception:  # noqa: BLE001 - ranks must never stop a build
                    log.exception("Looking up ranks for %r failed", data.get("sub_title") or data.get("title"))
                    got = None
                if got:
                    ready[i] = (ch, number, mp, {**data, "_ranks": got}, prov)
            log.info("Ranks: %d games ranked from ESPN's game, %d from the current poll",
                     ranker.from_games, ranker.from_polls)

        # What a game is ({event_note}), for its listings on other channels that don't say:
        # ESPNews's "Command Center: Indiana at BYU" gets ESPN's "CFP First Round".
        if formatter.uses("event_note"):
            notes = formatter.share_notes([(data, mp.start) for _, _, mp, data, _ in ready],
                                          [t in (sportsort.GAMES, sportsort.GAME_REPLAYS) for t in types])
            for i, note in notes.items():
                ch, number, mp, data, prov = ready[i]
                ready[i] = (ch, number, mp, {**data, "_shared_note": note}, prov)
            log.info("Event notes: %d games given the note of the same game on another channel", len(notes))

        # Artwork: ask game-thumbs about the teams as they'll be formatted (after ESPN's fills).
        if formatter.art_base:
            progress.update(stage="Checking artwork with game-thumbs", done=None, total=None, unit="")
            try:
                keys = set()
                for _, _, mp, data, _ in ready:
                    # The listings the formatter gives a {thumb_path}: Games, Events and Classics.
                    if formatter.classify(data, mp.start, mp.stop)["id"] in ART_TYPES:
                        info = espn.with_school_names(sports.parse_sports(
                            data.get("title"), data.get("sub_title"), data.get("categories"), data.get("_league")))
                        keys |= thumbs.wanted(info.league, info.away_team, info.home_team)
                thumbs.prefetch(formatter.art_base, keys)
            except Exception:  # noqa: BLE001 - art checks must never stop a build
                log.exception("Checking artwork with game-thumbs failed")

        for ch, number, mp, data, prov in ready:
            out = formatter.format(data, mp.start, mp.stop)
            xml_progs.append((ch.output_id, mp.start, mp.stop, out))
            out_rows.append({
                "channel_id": ch.id,
                "start": mp.start,
                "stop": mp.stop,
                "data": {**data, "_prov": prov, "_sources": mp.sources, "_method": mp.method, "_out": out},
            })

        notes = []
        tba_filled = (tba.filled + encores.filled) if tba else 0
        if tba_filled:
            notes.append(f"{tba_filled} TBA game{'' if tba_filled == 1 else 's'} filled")
        if college and college.found:
            notes.append(f"{college.found} college game{'' if college.found == 1 else 's'} recognised")
        if replays and replays.marked:
            notes.append(f"{replays.marked} replay{'' if replays.marked == 1 else 's'} marked")
        live = (replays.live + tba_live + joined_live) if replays else 0
        if live:
            notes.append(f"{live} live game{'' if live == 1 else 's'} marked")
        espn_note = (f", {' and '.join(notes)} from ESPN" if notes else "") + tmdb_note
        if tba and tba.checked:
            log.info("ESPN: filled %d of %d TBA listings, and %d encores from earlier airings", tba.filled,
                     tba.checked, encores.filled)
        if note_finder:
            log.info("ESPN: notes for %d games", note_finder.found)
        if live_titles or joined_live:
            log.info("Marked %d games and events live from their titles, %d joined in progress", live_titles,
                     joined_live)
        if replays and replays.checked:
            log.info("ESPN: marked %d replays (%d dated) of %d games checked", replays.marked, replays.dated,
                     replays.checked)
        progress.update(stage="Writing the guide file")
        write_xmltv(out_channels, xml_progs)
        progress.update(stage="Saving for the Guide page")

        with session_scope() as s:
            s.execute(delete(OutputProgramme))
            for i in range(0, len(out_rows), 5000):
                s.execute(insert(OutputProgramme), out_rows[i : i + 5000])
            run = s.get(BuildRun, run_id)
            run.status = "ok"
            run.finished_at = int(time.time())
            run.channels = len(out_channels)
            run.programmes = len(xml_progs)
            run.warnings = warnings[:500]
            run.message = f"{len(out_channels)} channels, {len(xml_progs)} programmes" + espn_note
            run.stats = {
                "tba": tba_filled if tba else None,
                "college": college.found if college else None,
                "replays": replays.marked if replays else None,
                "tmdb": tmdb_filled,
            }
            old = s.scalars(select(BuildRun.id).order_by(BuildRun.id.desc()).offset(50)).all()
            if old:
                s.execute(delete(BuildRun).where(BuildRun.id.in_(old)))
        preview.forget()  # previews describe the old guide
        if encores:
            encore_memory.save(encores.recorded, window[0])
        log.info("Build %s finished: %d channels, %d programmes", run_id, len(out_channels), len(xml_progs))
        progress.set_result(message=f"{len(out_channels):,} channels, {len(xml_progs):,} programmes{espn_note}",
                            warnings=len(warnings))
    except Exception as exc:
        log.exception("Build failed")
        with session_scope() as s:
            run = s.get(BuildRun, run_id)
            run.status = "error"
            run.finished_at = int(time.time())
            run.message = f"{type(exc).__name__}: {exc}"[:2000]
            run.warnings = warnings[:500]
        progress.set_result(ok=False, message=f"{type(exc).__name__}: {exc}")
    try:
        espn.save_cache()  # so a restart doesn't start cold
    except Exception:  # noqa: BLE001
        log.warning("Couldn't save the ESPN cache", exc_info=True)
    return run_id
