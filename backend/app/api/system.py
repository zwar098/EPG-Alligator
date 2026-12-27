"""Status, login, first-run setup, settings, dashboard and global actions."""

from __future__ import annotations

import re
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import alerts, auth, config, cron, ignore, pipeline, rulebook, scheduler, settings_store
from ..db import get_session, session_scope
from ..dispatcharr.client import DispatcharrClient, DispatcharrError
from ..dispatcharr.sync import sync_channels
from ..formatting import notetext
from ..models import BuildRun, ChannelMapping, OutputChannel, Source
from ..sources.ingest import is_stale

router = APIRouter(prefix="/api")
protected = [Depends(auth.require_user)]

# Settings the UI may change through PUT /api/settings.
EDITABLE = set(settings_store.DEFAULTS) - {
    "setup_complete", "auth_enabled", "auth_username", "auth_password_hash", "dispatcharr_epg_source_id",
    "formats",  # saved through /api/formats, which validates templates
    "sponsor_changes",  # saved as the text of sponsors_to_drop
    *rulebook.SETTING_KEYS,  # saved through /api/rules, which rebuilds the guide
} | {"sponsors_to_drop"}
WRITE_ONLY = {"dispatcharr_api_key", "dispatcharr_password", "notify_urls", "tmdb_api_key"}
# Alert settings: (lowest, highest, label).
ALERT_LIMITS = {
    "alert_down_hours": (0.25, 24 * 14, "Alert after"),
    "alert_guide_left_hours": (1, 24 * 14, "Guide left"),
    "alert_reminder_hours": (0, 24 * 14, "Reminders every"),
}


@router.get("/health")
def health():
    return {"ok": True, "version": config.APP_VERSION}


@router.get("/status")
def status(request: Request, s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    return {
        "version": config.APP_VERSION,
        "setup_complete": values["setup_complete"],
        "auth_enabled": values["auth_enabled"],
        "tmdb_enabled": bool(values.get("tmdb_enabled")),
        "espn_enabled": bool(values.get("espn_fill_tba", True) or values.get("espn_mark_replays", True)),
        "authenticated": (not values["auth_enabled"]) or auth.current_user(request) is not None,
    }


# ------------------------------------------------------------------ auth


class LoginBody(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: LoginBody, response: Response, s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    if not values["auth_enabled"]:
        return {"ok": True}
    if body.username != values["auth_username"] or not auth.verify_password(body.password, values["auth_password_hash"]):
        raise HTTPException(401, "Wrong username or password")
    response.set_cookie(auth.COOKIE, auth.make_cookie(body.username), max_age=auth.MAX_AGE, httponly=True, samesite="lax")
    return {"ok": True}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


class AuthConfigBody(BaseModel):
    enabled: bool
    username: str = ""
    password: str = ""


@router.post("/auth/configure", dependencies=protected)
def configure_auth(body: AuthConfigBody, response: Response, s: Session = Depends(get_session)):
    if body.enabled:
        if not body.username.strip():
            raise HTTPException(400, "Username is required")
        has_hash = bool(settings_store.get(s, "auth_password_hash"))
        if not body.password and not has_hash:
            raise HTTPException(400, "Password is required")
        if body.password and len(body.password) < 8:
            raise HTTPException(400, "Password must be at least 8 characters")
        values: dict[str, Any] = {"auth_enabled": True, "auth_username": body.username.strip()}
        if body.password:
            values["auth_password_hash"] = auth.hash_password(body.password)
        settings_store.set_many(s, values)
        response.set_cookie(auth.COOKIE, auth.make_cookie(values["auth_username"]), max_age=auth.MAX_AGE,
                            httponly=True, samesite="lax")
    else:
        settings_store.set_many(s, {"auth_enabled": False})
    return {"ok": True}


# ------------------------------------------------------------------ setup + settings


@router.post("/setup/complete", dependencies=protected)
def complete_setup(s: Session = Depends(get_session)):
    settings_store.set_many(s, {"setup_complete": True})
    s.commit()
    scheduler.reschedule()
    scheduler.run_now(scheduler.job_refresh_all, job_id="refresh-all")
    return {"ok": True}


def _settings_view(values: dict[str, Any]) -> dict[str, Any]:
    """Settings for the UI. The sponsors to drop are one entry per line, the built-in list with
    the user's changes; `sponsors_to_drop_default` is the built-in list, for Reset to default."""
    out = settings_store.public_view(values)
    for k in ("sponsor_changes", "own_sponsors"):
        out.pop(k, None)
    out["sponsors_to_drop"] = "\n".join(notetext.sponsor_lines(values))
    out["sponsors_to_drop_default"] = "\n".join(notetext.default_lines())
    return out


@router.get("/settings", dependencies=protected)
def get_settings(s: Session = Depends(get_session)):
    return _settings_view(settings_store.get_all(s))


def check_settings(values: dict[str, Any]) -> dict[str, Any]:
    """Settings as they'll be saved, checked: HTTPException(400) for a bad value. Also used by the
    setup import (backup.py)."""
    values = dict(values)
    if "merge_mode" in values and values["merge_mode"] not in ("priority", "majority"):
        raise HTTPException(400, "merge_mode must be priority or majority")
    if values.get("timezone"):
        try:
            ZoneInfo(values["timezone"])
        except Exception as exc:
            raise HTTPException(400, f"Unknown time zone: {values['timezone']}") from exc
    if "gamethumbs_base_url" in values:
        url = (values["gamethumbs_base_url"] or "").strip().rstrip("/")
        if url and not url.lower().startswith(("http://", "https://")):
            raise HTTPException(400, "The game-thumbs URL must start with http:// or https://")
        values["gamethumbs_base_url"] = url
    if "tmdb_api_key" in values:
        values["tmdb_api_key"] = (values["tmdb_api_key"] or "").strip()
    if "tmdb_artwork" in values and values["tmdb_artwork"] not in ("poster", "landscape", "none"):
        raise HTTPException(400, "TMDB artwork must be poster, landscape or none")
    if "tmdb_types" in values and not (isinstance(values["tmdb_types"], list)
                                       and all(isinstance(t, str) for t in values["tmdb_types"])):
        raise HTTPException(400, "TMDB types must be a list of content type ids")
    if "tmdb_language" in values:
        lang = (values["tmdb_language"] or "").strip() or "en-US"
        if not re.fullmatch(r"[a-z]{2}(-[A-Z]{2})?", lang):
            raise HTTPException(400, "TMDB language looks like en-US or fr-CA")
        values["tmdb_language"] = lang
    if "sport_naming" in values and values["sport_naming"] not in ("viewer", "league"):
        raise HTTPException(400, "sport_naming must be viewer or league")
    if "matchup_style" in values and values["matchup_style"] not in ("listing", "sport"):
        raise HTTPException(400, "matchup_style must be listing or sport")
    if "rank_style" in values and values["rank_style"] not in ("hash", "no"):
        raise HTTPException(400, "rank_style must be hash or no")
    if "event_note_source" in values and values["event_note_source"] not in ("listing", "espn"):
        raise HTTPException(400, "event_note_source must be listing or espn")
    try:
        values.update(rulebook.check(values))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if "sponsors_to_drop" in values:
        text = values.pop("sponsors_to_drop")
        if not isinstance(text, str) or len(text) > 20000:
            raise HTTPException(400, "Sponsors to drop must be text, one per line")
        if bad := notetext.bad_lines(text):
            raise HTTPException(400, f"Sponsors to drop: “{bad[0]}” needs a name on both sides of “=”")
        values["sponsor_changes"] = notetext.changes_from_text(text)
    if "own_team_names" in values and (not isinstance(values["own_team_names"], str)
                                       or len(values["own_team_names"]) > 20000):
        raise HTTPException(400, "own_team_names must be text: one “Short = Full name” per line")
    if "new_film_years" in values:
        try:
            years = int(values["new_film_years"])
        except (TypeError, ValueError):
            years = -1
        if not 0 <= years <= 100:
            raise HTTPException(400, "Years a film counts as new must be between 0 and 100")
        values["new_film_years"] = years
    if "build_cron" in values:
        try:
            values["build_cron"] = cron.check(values["build_cron"], values.get("timezone") or _saved_timezone())
        except cron.CronError as exc:
            raise HTTPException(400, f"Rebuild schedule: {exc}") from exc
    if "skip_build_if_recent" in values:
        values["skip_build_if_recent"] = bool(values["skip_build_if_recent"])
    for key in ("logo_fill_iptv", "logo_newest_gracenote", "logo_prefer_iptv"):
        if key in values:
            values[key] = bool(values[key])
    if "guide_days" in values:
        days = float(values["guide_days"])
        if not 1 <= days <= 21:
            raise HTTPException(400, "Guide days must be between 1 and 21")
    if "max_parallel_downloads" in values:
        try:
            n = int(values["max_parallel_downloads"])
        except (TypeError, ValueError):
            n = 0
        if not 1 <= n <= scheduler.PARALLEL_DOWNLOADS_LIMIT:
            raise HTTPException(400, f"Downloads at once must be between 1 and {scheduler.PARALLEL_DOWNLOADS_LIMIT}")
        values["max_parallel_downloads"] = n
    for key, (low, high, label) in ALERT_LIMITS.items():
        if key in values:
            try:
                n = float(values[key])
            except (TypeError, ValueError):
                n = -1
            if not low <= n <= high:
                raise HTTPException(400, f"{label} must be between {low:g} and {high:g} hours")
            values[key] = n
    if "notify_urls" in values:
        values["notify_urls"] = "\n".join(alerts.urls(values))
    return values


def _saved_timezone() -> str | None:
    with session_scope() as s:
        return settings_store.get(s, "timezone")


@router.get("/settings/cron", dependencies=protected)
def cron_preview(expr: str = "", tz: str | None = None):
    """Whether a rebuild schedule can be used, and its next runs (epoch seconds): for the Settings
    page, as it's typed."""
    tz = tz or _saved_timezone()
    try:
        expr = cron.check(expr, tz)
    except cron.CronError as exc:
        return {"ok": False, "error": str(exc), "next": []}
    return {"ok": True, "error": None, "next": [int(t.timestamp()) for t in cron.next_runs(expr, tz)]}


@router.put("/settings", dependencies=protected)
def put_settings(body: dict[str, Any], s: Session = Depends(get_session)):
    unknown = set(body) - EDITABLE
    if unknown:
        raise HTTPException(400, f"Unknown or read-only settings: {', '.join(sorted(unknown))}")
    values = {k: v for k, v in body.items() if not (k in WRITE_ONLY and v in (None, ""))}
    values = check_settings(values)
    settings_store.set_many(s, values)
    s.flush()
    channels_changed = any(k in values for k in ignore.SETTING_KEYS) and ignore.apply_ignore_rules(s) > 0
    s.commit()
    scheduler.reschedule()
    if any(k in values for k in ("logo_fill_iptv", "logo_newest_gracenote", "logo_prefer_iptv", "public_base_url")):
        scheduler.request_build(delay=5)  # the guide's logos depend on them
    if values.get("logo_newest_gracenote"):
        scheduler.check_logos_soon()  # find the newest versions now, not at the next hourly check
    if channels_changed:
        # Channels came back or dropped out: map the returning ones, then reload and rebuild.
        scheduler.map_new_channels()
        scheduler.request_reload()
    return _settings_view(settings_store.get_all(s))


# ------------------------------------------------------------------ alerts


@router.get("/alerts", dependencies=protected)
def alerts_info(s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    return {"urls": len(alerts.urls(values)), "services": alerts.services(values),
            "last": settings_store.get(s, alerts.LAST_KEY)}


class AlertTestBody(BaseModel):
    notify_urls: str | None = None  # test these instead of the saved ones


@router.post("/alerts/test", dependencies=protected)
def alerts_test(body: AlertTestBody, s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    if body.notify_urls and body.notify_urls.strip():
        values["notify_urls"] = body.notify_urls
    try:
        alerts.send(values, "EPG Alligator test", "Alerts from EPG Alligator will arrive here.")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "services": alerts.services(values)}


@router.delete("/alerts/urls", dependencies=protected)
def alerts_clear_urls(s: Session = Depends(get_session)):
    settings_store.set_many(s, {"notify_urls": ""})
    s.commit()
    return {"ok": True}


# ------------------------------------------------------------------ Dispatcharr


class DispatcharrTestBody(BaseModel):
    dispatcharr_url: str | None = None
    dispatcharr_auth_mode: str | None = None
    dispatcharr_api_key: str | None = None
    dispatcharr_username: str | None = None
    dispatcharr_password: str | None = None


@router.post("/dispatcharr/test", dependencies=protected)
def dispatcharr_test(body: DispatcharrTestBody, s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    values.update({k: v for k, v in body.model_dump().items() if v})
    try:
        with DispatcharrClient.from_settings(values) as client:
            return client.test()
    except DispatcharrError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/dispatcharr/sync", dependencies=protected)
def dispatcharr_sync():
    try:
        result = sync_channels()
    except DispatcharrError as exc:
        raise HTTPException(400, str(exc)) from exc
    if scheduler.map_new_channels():  # new guide hints from Dispatcharr can fill gaps
        scheduler.request_reload()
    return result


@router.post("/dispatcharr/auto-assign", dependencies=protected)
def dispatcharr_auto_assign():
    scheduler.run_now(scheduler.job_auto_assign, job_id="auto-assign-now")
    return {"ok": True, "message": "Auto-assign started"}


@router.post("/dispatcharr/restore-guides", dependencies=protected)
def dispatcharr_restore_guides():
    scheduler.run_now(scheduler.job_restore_guides, job_id="restore-guides-now")
    return {"ok": True}


# ------------------------------------------------------------------ dashboard + actions


_STAT_WORDS = {"tba": r"TBA games? filled", "college": r"college games? recognised",
               "replays": r"replays? marked", "tmdb": r"filled from TMDB"}


def _stats_from_message(b: BuildRun) -> dict | None:
    """The counts of a build from before they were stored, read back from its message
    ("65 channels, 8278 programmes, 3 TBA games filled and 634 replays marked from ESPN")."""
    if b.status != "ok" or not b.message:
        return None
    return {k: int(m[1]) if (m := re.search(rf"(\d+) {words}", b.message)) else 0 for k, words in _STAT_WORDS.items()}


@router.get("/dashboard", dependencies=protected)
def dashboard(request: Request, s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    sources = []
    for src in s.scalars(select(Source).order_by(Source.priority, Source.id)):
        sources.append({
            "id": src.id, "name": src.name, "enabled": src.enabled, "status": src.status,
            "stale": src.enabled and is_stale(src), "last_success_at": src.last_success_at,
            "last_error": src.last_error, "channel_count": src.channel_count,
            "failing_since": src.failing_since, "retry_at": scheduler.next_run_at(f"retry-source-{src.id}"),
            "acknowledged": bool((src.alert or {}).get("acknowledged")),
        })
    builds = [
        {"id": b.id, "status": b.status, "started_at": b.started_at, "finished_at": b.finished_at,
         "channels": b.channels, "programmes": b.programmes, "message": b.message, "warnings": b.warnings,
         "stats": b.stats or _stats_from_message(b)}
        for b in s.scalars(select(BuildRun).order_by(BuildRun.id.desc()).limit(5))
    ]
    selected = s.scalar(
        select(func.count()).select_from(OutputChannel)
        .where(OutputChannel.selected.is_(True), OutputChannel.ignored.is_(None))
    ) or 0
    mapped = s.scalar(
        select(func.count(func.distinct(ChannelMapping.channel_id)))
        .join(OutputChannel, OutputChannel.id == ChannelMapping.channel_id)
        .where(OutputChannel.selected.is_(True), OutputChannel.ignored.is_(None))
    ) or 0
    base = values.get("public_base_url") or str(request.base_url).rstrip("/")
    return {
        "sources": sources,
        "builds": builds,
        "selected_channels": selected,
        "mapped_channels": mapped,
        "activity": scheduler.activity(),
        "output_url": f"{base.rstrip('/')}/epg.xml",
        "auto_assign_enabled": values.get("auto_assign_enabled"),
        "auto_assign_last": values.get("auto_assign_last"),
        "dispatcharr_last_sync": values.get("dispatcharr_last_sync"),
        "merge_mode": values.get("merge_mode"),
    }


@router.post("/actions/refresh-all", dependencies=protected)
def action_refresh_all(force: bool = False):
    """`force`: download every source whole and read it, changed or not."""
    scheduler.run_now(scheduler.job_refresh_all, force, job_id="refresh-all")
    return {"ok": True}


@router.post("/actions/build", dependencies=protected)
def action_build():
    # Waits for source updates in progress; while a build runs, that build already covers it.
    scheduler.request_build(delay=0, changed=False)
    return {"ok": True, "waiting": scheduler.sources_busy(), "running": pipeline.is_running()}
