"""Background jobs: source refreshes, builds, Dispatcharr sync and auto-assign."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import func, select

from . import alerts, cron, pipeline, progress, settings_store
from .automap import auto_map
from .db import session_scope
from .dispatcharr.client import DispatcharrError
from .dispatcharr.sync import auto_assign, restore_previous, sync_channels
from .models import BuildRun, Source
from .sources import ingest
from .sources.ingest import Outcome, load_lock, refresh_source, reload_needed

log = logging.getLogger(__name__)
# In UTC, as a local clock repeats an hour in autumn: a job due "now" would then be an hour late, and
# one every 15 minutes would wait for an hour. The rebuild schedule has its own time zone (cron.py).
scheduler = BackgroundScheduler(timezone=timezone.utc, job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def activity() -> list[dict]:
    """Running jobs, in the shape the dashboard used before the activity panel existed."""
    return [{"job": t["key"], "since": int(t["started_at"])} for t in progress.snapshot()["running"]]


def _source_names(ids: list[int] | None = None) -> dict[int, str]:
    with session_scope() as s:
        stmt = select(Source.id, Source.name)
        if ids is not None:
            stmt = stmt.where(Source.id.in_(ids))
        return dict(s.execute(stmt).all())


def _enabled_source_ids() -> list[int]:
    with session_scope() as s:
        return list(s.scalars(select(Source.id).where(Source.enabled.is_(True)).order_by(Source.priority, Source.id)))


def _load(source_id: int, download: bool, parent: str | None = None,
          map_channels: Callable[[], int] | None = None, force: bool = False) -> Outcome:
    name = _source_names([source_id]).get(source_id, f"source {source_id}")
    key = f"{'refresh' if download else 'reload'}-source-{source_id}"
    label = f"{'Updating' if download else 'Reloading'} {name}{' (full refresh)' if force else ''}"
    with source_work(), progress.track(key, label, parent=parent):
        outcome = refresh_source(source_id, download, map_channels, force)
    if download and outcome is not Outcome.BUSY:  # a request while it's already updating isn't a failure
        _after_download(source_id, outcome)
    return outcome


RETRY_FIRST_SECONDS = 15 * 60  # then 30 min, 1 h, 2 h... never longer than the refresh interval
ALERT_CHECK_MINUTES = 15


def _after_download(source_id: int, outcome: Outcome) -> None:
    try:
        if outcome is Outcome.FAILED or _cut_off(source_id):
            _schedule_retry(source_id)
        elif scheduler.get_job(f"retry-source-{source_id}"):
            scheduler.remove_job(f"retry-source-{source_id}")
        alerts.check([source_id])
    except Exception:  # noqa: BLE001 - never let this break a refresh
        log.exception("After-download checks for source %s failed", source_id)


def _cut_off(source_id: int) -> bool:
    """Whether the source's download was cut off partway (and used, with no recent complete copy):
    it's tried again like a failed one."""
    with session_scope() as s:
        src = s.get(Source, source_id)
        return src is not None and src.failing_since is not None


def _schedule_retry(source_id: int) -> None:
    """Try a failed source again soon, sooner than its next regular refresh: a one-off failure
    shouldn't leave a source that refreshes daily on its old copy for a day."""
    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is None or not src.enabled:
            return
        failures = max(src.fail_count or 1, 1)
        interval = max(float(src.refresh_hours or 12), 0.25) * 3600
    delay = min(RETRY_FIRST_SECONDS * 2 ** min(failures - 1, 20), interval)
    job_id = f"retry-source-{source_id}"
    regular = scheduler.get_job(f"source-{source_id}")
    regular_at = regular.next_run_time if regular is not None else None
    if regular_at is not None and regular_at <= datetime.now(regular_at.tzinfo) + timedelta(seconds=delay):
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)
        return  # the regular refresh comes first anyway
    log.info("Trying source %s again in %d min (failure %d in a row)", source_id, delay // 60, failures)
    scheduler.add_job(job_refresh_source, args=[source_id], id=job_id, replace_existing=True,
                      next_run_time=_now() + timedelta(seconds=delay))


def job_backup() -> None:
    """The automatic backup of the setup (Settings › Backup), if one is due."""
    from . import backup

    try:
        with session_scope() as s:
            name = backup.automatic(s)
        if name:
            log.info("Saved the automatic backup %s", name)
    except Exception:  # noqa: BLE001 - a failed backup must not stop anything else
        log.exception("Saving the automatic backup failed")


def job_old_update_copies() -> None:
    """Delete the database copies from before updates that are past their time (Settings › Backup)."""
    from . import updates

    try:
        with session_scope() as s:
            for name in updates.delete_old(s):
                log.info("Deleted the database copy %s: it's past the time set in Settings › Backup", name)
    except Exception:  # noqa: BLE001 - one that can't be deleted must not stop anything else
        log.exception("Deleting old database copies failed")


def check_logos_soon() -> None:
    """Run the logo checks in a few seconds instead of at the next hour."""
    try:
        scheduler.modify_job("logo-checks", next_run_time=_now() + timedelta(seconds=3))
    except Exception:  # noqa: BLE001 - not scheduled (tests, or before start): the next start runs it
        pass


def job_check_logos() -> None:
    """Check the logos the channels could use (logos.check_logos); rebuild when that changes the
    logo an automatic channel gets."""
    from . import logos

    try:
        with session_scope() as s:
            before = logos.guide_logos(s)
            if not logos.check_logos(s):
                return
            after = logos.guide_logos(s)
        if after != before:
            log.info("%d channels get a different logo after the logo checks", sum(before.get(k) != v for k, v in after.items()))
            request_build(delay=5)
    except Exception:  # noqa: BLE001 - the checks so far (or none) will do
        log.exception("Checking logos failed")


def job_iptv_logos() -> None:
    """iptv-org's logo list and tv-logos' list of stations' logos, downloaded again once a day old."""
    from . import logos, stationlogos

    try:
        logos.refresh_iptv()
    except Exception:  # noqa: BLE001 - the copy already here (or none) will do
        log.exception("Updating iptv-org's logo list failed")
    try:
        if stationlogos.refresh():
            check_logos_soon()  # they're used once checked
    except Exception:  # noqa: BLE001 - the same
        log.exception("Updating tv-logos' list of station logos failed")


def job_check_alerts() -> None:
    try:
        alerts.check()
    except Exception:  # noqa: BLE001
        log.exception("Checking for alerts failed")


# ------------------------------------------------------------------ jobs


def map_new_channels(source_ids: list[int] | None = None) -> int:
    """Fill in mappings that are still missing, e.g. a team channel that only appears in a
    source on game days. Channels the user mapped by hand are left alone."""
    with session_scope() as s:
        threshold = int(settings_store.get(s, "auto_map_threshold") or 88)
        created = auto_map(s, threshold, only_unmapped=True, source_ids=source_ids, include_edited=False)["created"]
    if created:
        log.info("Auto-mapped %d more source channel(s)", created)
    return created


def _refresh_and_map(source_id: int, parent: str | None = None, force: bool = False) -> Outcome:
    """Download and read a source, mapping its new channels as soon as its channel list is read
    (an unchanged source isn't read, and has no new channels to map, unless `force`)."""
    return _load(source_id, True, parent, map_channels=lambda: map_new_channels([source_id]), force=force)


def job_refresh_source(source_id: int, then_build: bool = True, force: bool = False) -> None:
    """`force`: download the whole file and read it, changed or not ("Force full refresh")."""
    with source_work():
        loaded = _refresh_and_map(source_id, force=force) is Outcome.LOADED
    if loaded and then_build:
        request_build(changed=False)  # its save is counted


def job_reload_sources() -> None:
    """Reload sources from their cached copies after channel selection or mapping changes. Only
    sources that should now keep a channel they weren't read for are read again."""
    ids = _enabled_source_ids()
    with source_work(), progress.track("reload-sources", "Reloading sources"):
        for i, sid in enumerate(ids):
            progress.update(stage="Reloading sources", done=i, total=len(ids), unit="sources", key="reload-sources")
            if reload_needed(sid):
                _load(sid, False, parent="reload-sources")
        progress.update(done=len(ids), key="reload-sources")
    request_build(delay=0, changed=False)


PARALLEL_DOWNLOADS_LIMIT = 10  # hard ceiling, whatever the setting says


def parallel_downloads() -> int:
    with session_scope() as s:
        value = settings_store.get(s, "max_parallel_downloads")
    try:
        return max(1, min(int(value or 3), PARALLEL_DOWNLOADS_LIMIT))
    except (TypeError, ValueError):
        return 3


def job_refresh_all(force: bool = False) -> None:
    """Download several sources at once (the max_parallel_downloads setting); each is read and saved
    in turn as its download finishes. `force`: every source is downloaded whole and read."""
    ids = _enabled_source_ids()
    finished = 0
    count_lock = threading.Lock()

    def one(sid: int) -> Outcome:
        nonlocal finished
        try:
            outcome = _refresh_and_map(sid, parent="refresh-all", force=force)
        except Exception:  # noqa: BLE001 - one source must not stop the others
            log.exception("Updating source %s failed", sid)
            outcome = Outcome.FAILED
        if outcome is Outcome.LOADED:  # waits for the others, but not for ever
            request_build(delay=0, changed=False)
        with count_lock:
            finished += 1
            progress.update(done=finished, key="refresh-all")
        return outcome

    with source_work(), progress.track("refresh-all", "Fully refreshing all sources" if force else "Updating all sources"):
        progress.update(stage="Updating sources", done=0, total=len(ids), unit="sources")
        outcomes: list[Outcome] = []
        if ids:
            with ThreadPoolExecutor(min(len(ids), parallel_downloads()), thread_name_prefix="source") as pool:
                outcomes = list(pool.map(one, ids))
        loaded = outcomes.count(Outcome.LOADED)
        same = outcomes.count(Outcome.UNCHANGED)
        busy = outcomes.count(Outcome.BUSY)
        failed = outcomes.count(Outcome.FAILED)
        parts = ([f"{loaded} updated", f"{same} unchanged"] + ([f"{busy} already updating"] if busy else [])
                 + ([f"{failed} failed"] if failed else []))
        progress.set_result(message=", ".join(parts) + ("" if loaded else "; the guide is already up to date"))
    if loaded:
        request_build(delay=0, changed=False)  # the saves are counted; waits for any other updates


IMPORT_MAPPING = ("manual", "unfilled", "all")


def job_import_sources(source_ids: list[int], mapping: str = "unfilled") -> None:
    """Download sources just imported from Dispatcharr, then map channels as the user chose:
    "manual" leaves mapping to them, "unfilled" fills channel/source pairs without a mapping
    (channels mapped by hand are left alone, as for any new source), "all" redoes every automatic
    mapping in every source (mappings picked by hand are kept)."""
    with session_scope() as s:
        enabled = set(s.scalars(select(Source.id).where(Source.id.in_(source_ids), Source.enabled.is_(True))))
    ids = [sid for sid in source_ids if sid in enabled]
    finished = 0
    count_lock = threading.Lock()

    def one(sid: int) -> Outcome:
        nonlocal finished
        try:
            # "unfilled" maps each source as its channel list is read; the pass below catches the rest.
            fill = (lambda: map_new_channels([sid])) if mapping == "unfilled" else None
            outcome = _load(sid, True, parent="import-sources", map_channels=fill)
        except Exception:  # noqa: BLE001 - one source must not stop the others
            log.exception("Downloading imported source %s failed", sid)
            outcome = Outcome.FAILED
        with count_lock:
            finished += 1
            progress.update(done=finished, key="import-sources")
        return outcome

    with source_work(), progress.track("import-sources", "Adding sources from Dispatcharr"):
        progress.update(stage="Downloading the new sources", done=0, total=len(ids), unit="sources")
        outcomes: list[Outcome] = []
        if ids:
            with ThreadPoolExecutor(min(len(ids), parallel_downloads()), thread_name_prefix="source") as pool:
                outcomes = list(pool.map(one, ids))
        created = 0
        if mapping != "manual" and Outcome.LOADED in outcomes:
            progress.update(stage="Mapping channels", done=None, total=None, unit="")
            with load_lock, session_scope() as s:
                threshold = int(settings_store.get(s, "auto_map_threshold") or 88)
                if mapping == "all":
                    created = auto_map(s, threshold, only_unmapped=False, include_edited=True)["created"]
                else:
                    created = auto_map(s, threshold, only_unmapped=True, include_edited=False)["created"]
        failed = outcomes.count(Outcome.FAILED)
        parts = [f"{len(ids) - failed} of {len(ids)} downloaded"] if ids else ["nothing to download"]
        if mapping != "manual":
            parts.append(f"{created} mapping{'' if created == 1 else 's'} made")
        progress.set_result(message=", ".join(parts))
    if created or mapping == "all":
        request_reload(delay=0)  # loads keep only mapped channels' programmes: read them again
    elif Outcome.LOADED in outcomes:
        request_build(delay=0, changed=False)


def job_build() -> None:
    """Build now (call through the queue: request_build). Whatever was asked for before it starts is
    in it; afterwards, another build follows only for a change it didn't see."""
    global _waiting
    with _gate:
        _waiting = False
    _cancel("build-soon")
    _cancel("build-waited")
    with progress.track("build", "Building the guide"):
        ran = pipeline.build() is not None
    if not ran:
        return  # one was already running; its own end decides what follows
    _after_build()
    with session_scope() as s:
        assign = settings_store.get(s, "auto_assign_enabled")
    if assign:
        # Its own job: the build's job ends now, so a build asked for meanwhile isn't skipped as
        # "already running".
        run_now(job_auto_assign, job_id="auto-assign-after-build")


def _after_build() -> None:
    seen = pipeline.inputs()
    with _gate:
        changed_at = _changed_at
    newer_saves = ingest.saves() > seen.get("saves", 0)
    newer_settings = changed_at is not None and changed_at >= seen.get("settings_at", 0)
    if newer_saves or newer_settings:
        log.info("Building again for changes made during the build (%s)",
                 "a source saved" if newer_saves else "settings or formats")
        _schedule_build(FOLLOW_UP_DELAY)
    else:
        _cancel("build-soon")  # asked for during the build, but nothing it didn't already include


def job_auto_assign() -> None:
    try:
        with progress.track("auto-assign", "Assigning the guide in Dispatcharr"):
            auto_assign()
    except DispatcharrError as exc:
        log.warning("Auto-assign failed: %s", exc)
        with session_scope() as s:
            settings_store.set_many(s, {"auto_assign_last": {"at": int(time.time()), "error": str(exc)}})


def job_restore_guides() -> None:
    try:
        with progress.track("restore-guides", "Putting back the previous guides in Dispatcharr"):
            restore_previous()
    except DispatcharrError as exc:
        log.warning("Putting back the previous guides failed: %s", exc)


def job_sync_dispatcharr() -> None:
    try:
        with progress.track("dispatcharr-sync", "Syncing channels from Dispatcharr"):
            sync_channels()
    except DispatcharrError as exc:
        log.warning("Dispatcharr sync failed: %s", exc)
        return
    if map_new_channels():  # new guide hints from Dispatcharr can fill gaps
        request_reload()


# ------------------------------------------------------------------ scheduling


def run_now(fn, *args, job_id: str | None = None) -> None:
    scheduler.add_job(fn, args=args, id=job_id, replace_existing=bool(job_id), next_run_time=_now())


# ------------------------------------------------------------------ the build queue
#
# Every build goes through request_build: changes, Build now, the timer, the end of an update and
# the startup build. A build waits while sources are downloading, saving or reloading, and runs
# once they've all finished, or after BUILD_WAIT_SECONDS with the copies there are. While a build runs, requests are dropped, except that one more build
# follows it when something changed that it didn't see (a source saved after it read the sources,
# or settings and formats saved after it read them).

BUILD_WAIT_SECONDS = 120  # the longest a build waits for source updates
FOLLOW_UP_DELAY = 3  # seconds after a build, or after the last source update, before the next build
_gate = threading.Lock()
_busy = 0  # source updates, reloads and imports in progress
_waiting = False  # a build is due once they've finished
_changed_at: float | None = None  # when settings, formats or source options last changed


@contextmanager
def source_work() -> Iterator[None]:
    """Around work that downloads, saves or reloads sources: builds wait until none is going on."""
    global _busy, _waiting
    with _gate:
        _busy += 1
    try:
        yield
    finally:
        with _gate:
            _busy -= 1
            go = _busy == 0 and _waiting
            if go:
                _waiting = False
        if go:
            _cancel("build-waited")
            log.info("Source updates finished; building")
            _schedule_build(FOLLOW_UP_DELAY)


def sources_busy() -> bool:
    with _gate:
        return _busy > 0


def _cancel(job_id: str) -> None:
    try:
        scheduler.remove_job(job_id)
    except JobLookupError:
        pass


def _start_waiting() -> None:
    """A build is due but sources are updating: it runs once they finish, or after BUILD_WAIT_SECONDS
    with the copies there are. Call with _gate held."""
    global _waiting
    if not _waiting:
        log.info("Build waits for the source updates in progress")
        scheduler.add_job(_job_build_waited, id="build-waited", replace_existing=True,
                          next_run_time=_now() + timedelta(seconds=BUILD_WAIT_SECONDS))
    _waiting = True


def _job_build_waited() -> None:
    """The wait is over: one slow source mustn't hold up the guide. Each source's save is one
    transaction and a build reads between them, so it sees whole copies; a source that saves later
    asks for another build."""
    global _waiting
    with _gate:
        if not _waiting:
            return
        _waiting = False
    if pipeline.is_running():
        return  # the running build's end decides whether another follows
    log.info("Building without waiting longer for the source updates")
    job_build()


def _schedule_build(delay: float) -> None:
    scheduler.add_job(_job_build_soon, id="build-soon", replace_existing=True,
                      next_run_time=_now() + timedelta(seconds=delay))


def _job_build_soon() -> None:
    with _gate:
        if _busy:
            _start_waiting()
            return
    if pipeline.is_running():
        return  # the running build's end decides whether another follows
    job_build()


def _job_build_on_timer() -> None:
    """The rebuild schedule's time has come. With "Skip a scheduled build right after another" on,
    a build that finished in the last few minutes (after a source update, say), or one running
    now, already made this guide."""
    with session_scope() as s:
        skip = settings_store.get(s, "skip_build_if_recent")
        last = s.scalar(select(func.max(BuildRun.finished_at)).where(BuildRun.status == "ok")) if skip else None
    if skip and pipeline.is_running():
        log.info("Scheduled rebuild skipped: a build is running")
        return
    if skip and last and time.time() - last < cron.RECENT_MINUTES * 60:
        log.info("Scheduled rebuild skipped: the guide was built %d minutes ago", (time.time() - last) // 60)
        return
    request_build(delay=0, changed=False)


def request_build(delay: float = 30, changed: bool = True) -> None:
    """Ask for a build soon; requests within `delay` seconds collapse into one. `changed`: this
    request is for a change the build reads at its start (settings, formats, a source's options),
    so a build already running without it is followed by another. Sources' saves are counted on
    their own; Build now, the timer and the end of an update pass False."""
    global _changed_at
    if changed:
        with _gate:
            _changed_at = time.time()
    _schedule_build(delay)


def request_reload(delay: int = 10) -> None:
    """Reload sources from cache soon (collapses repeated requests), then build."""
    scheduler.add_job(job_reload_sources, id="reload-sources", replace_existing=True,
                      next_run_time=_now() + timedelta(seconds=delay))


# One-off jobs that wait a little so several requests collapse into one run.
PENDING_LABELS = {"reload-sources": "Reload sources", "build-soon": "Rebuild the guide"}


def pending() -> list[dict]:
    """Queued one-off jobs and when they will start; a build waiting for source updates has no time."""
    out = []
    for job_id, label in PENDING_LABELS.items():
        job = scheduler.get_job(job_id)
        when = getattr(job, "next_run_time", None) if job else None
        if when is not None:
            out.append({"id": job_id, "label": label, "at": when.timestamp()})
    with _gate:
        waiting = _waiting
    if waiting and not any(p["id"] == "build-soon" for p in out):
        out.append({"id": "build-soon", "label": "Rebuild the guide after the source updates", "at": None})
    return out


def next_run_at(job_id: str) -> float | None:
    job = scheduler.get_job(job_id)
    when = getattr(job, "next_run_time", None) if job else None
    return when.timestamp() if when else None


def start_pending_now(job_id: str) -> bool:
    """Start a queued job immediately instead of waiting for its delay."""
    job = scheduler.get_job(job_id) if job_id in PENDING_LABELS else None
    if job is None:
        return False  # a build waiting for source updates waits: it would read half-saved sources
    job.modify(next_run_time=datetime.now(job.next_run_time.tzinfo) if job.next_run_time else _now())
    return True


def reschedule() -> None:
    """(Re)create the recurring jobs from current settings and sources."""
    with session_scope() as s:
        values = settings_store.get_all(s)
        sources = [(src.id, src.refresh_hours, src.last_success_at) for src in
                   s.scalars(select(Source).where(Source.enabled.is_(True)))]

    enabled = {f"retry-source-{sid}" for sid, _, _ in sources}
    for job in scheduler.get_jobs():
        if job.id.startswith("source-") or job.id in ("build-interval", "dispatcharr-sync", "alerts-check", "backup", "backup-missed", "old-update-copies",
                                                     "iptv-logos", "logo-checks"):
            job.remove()
        elif job.id.startswith("retry-source-") and job.id not in enabled:
            job.remove()  # the source was turned off or deleted
    if not values.get("setup_complete"):
        return

    now = time.time()
    for sid, hours, last in sources:
        interval = max(float(hours or 12), 0.25) * 3600
        due = (last or 0) + interval
        first = _now() + timedelta(seconds=max(5, due - now))
        scheduler.add_job(job_refresh_source, "interval", seconds=interval, args=[sid],
                          id=f"source-{sid}", next_run_time=first)

    scheduler.add_job(job_check_alerts, "interval", minutes=ALERT_CHECK_MINUTES, id="alerts-check")
    scheduler.add_job(job_old_update_copies, "interval", hours=6, id="old-update-copies",
                      next_run_time=_now() + timedelta(minutes=5))
    if values.get("auto_backup"):
        hour, minute = values["backup_time"].split(":")
        day = "*" if values["backup_day"] == "daily" else values["backup_day"]
        scheduler.add_job(job_backup, cron.trigger(f"{int(minute)} {int(hour)} * * {day}", values.get("timezone")), id="backup")
        # Also looked at now and every few hours, for one missed while the computer was off or asleep.
        scheduler.add_job(job_backup, "interval", hours=3, id="backup-missed", next_run_time=_now() + timedelta(minutes=2))
    # iptv-org's logo list, for the Channels page's logo picker and filling in missing logos: looked
    # at every few hours, downloaded once a day (logos.refresh_iptv). The next build uses it.
    scheduler.add_job(job_iptv_logos, "interval", hours=4, id="iptv-logos",
                      next_run_time=_now() + timedelta(seconds=30))
    # Each logo the channels could use, checked once (and weekly): does it load, is it readable.
    scheduler.add_job(job_check_logos, "interval", hours=1, id="logo-checks",
                      next_run_time=_now() + timedelta(seconds=90))
    try:
        build_times = cron.trigger(values.get("build_cron") or cron.DEFAULT, values.get("timezone"))
    except cron.CronError as exc:  # saved before it was checked, or by hand: the default will do
        log.warning("Rebuild schedule %r can't be used (%s); rebuilding on the hour", values.get("build_cron"), exc)
        build_times = cron.trigger(cron.DEFAULT, values.get("timezone"))
    scheduler.add_job(_job_build_on_timer, build_times, id="build-interval")
    if values.get("dispatcharr_url"):
        sync_minutes = max(int(values.get("dispatcharr_sync_minutes") or 60), 5)
        scheduler.add_job(job_sync_dispatcharr, "interval", minutes=sync_minutes, id="dispatcharr-sync",
                          next_run_time=_now() + timedelta(seconds=10))


def start() -> None:
    if not scheduler.running:
        scheduler.start()
    interrupted = ingest.recover_interrupted()
    reschedule()
    with session_scope() as s:
        if settings_store.get(s, "setup_complete"):
            for sid in interrupted:
                scheduler.modify_job(f"source-{sid}", next_run_time=_now() + timedelta(seconds=5))
            request_build(delay=20, changed=False)  # waits for sources due now


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
