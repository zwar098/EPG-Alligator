"""Alerts when a source stays down, sent through Apprise (Discord, Telegram, ntfy, Pushover, email…).

A source is down from its first failed download after a success (`failing_since`) until a
download works again. For each outage:

- **Down**: once it has failed for `alert_down_hours` (default 6).
- **Guide running out**: once the channels that rely on it alone (no other working source) have
  less than `alert_guide_left_hours` of guide data left (default 24). Not before a second failed
  download, so a one-off blip that the 15-minute retry fixes stays quiet.
- **Reminders**: every `alert_reminder_hours` (default 24; 0 = none) after the last alert, until it
  recovers or the user acknowledges it. Acknowledging also skips the down alert if it hasn't
  been sent yet; the guide alert still comes, as it's news.
- **Recovered**: when it works again, if anything was sent about it.

What was sent is kept on the source (`alert`), tied to the outage's start, so nothing is sent
twice. A send that fails is tried again at the next check. Nothing is tracked while no
notification URL is set.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import settings_store
from .db import session_scope
from .models import ChannelMapping, OutputChannel, Source
from .sources.ingest import is_stale

log = logging.getLogger(__name__)

LAST_KEY = "alerts_last"  # {"at", "ok", "message"}: the last send, for the Settings page
MAX_NAMED_CHANNELS = 8


def urls(values: dict) -> list[str]:
    return [u for u in re.split(r"\s+", values.get("notify_urls") or "") if u]


def _apprise(values: dict):
    import apprise

    a = apprise.Apprise()
    for u in urls(values):
        a.add(u)
    return a


def services(values: dict) -> list[str]:
    """The services the saved URLs point at, e.g. ["Discord", "ntfy"] (URLs themselves stay secret)."""
    try:
        return [getattr(server, "service_name", None) or type(server).__name__ for server in _apprise(values)]
    except Exception:  # noqa: BLE001
        return []


def send(values: dict, title: str, body: str) -> None:
    """Send one notification to every URL. Raises when nothing could be sent."""
    a = _apprise(values)
    if not len(a):
        raise ValueError("No valid notification URL is set" if urls(values) else "No notification URL is set")
    if not a.notify(title=title, body=body):
        raise RuntimeError("The notification service didn't accept the message (see the log for details)")


def _record(s: Session, ok: bool, message: str) -> None:
    settings_store.set_many(s, {LAST_KEY: {"at": int(time.time()), "ok": ok, "message": message}})


# ------------------------------------------------------------------ wording


def _duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    if hours < 48:
        return f"{hours:.0f} h"
    return f"{hours / 24:.0f} days"


def _when(epoch: int, tz: str) -> str:
    try:
        zone = ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001
        zone = ZoneInfo("UTC")
    dt = datetime.fromtimestamp(epoch, zone)
    return f"{dt:%a %b} {dt.day} at {dt.hour % 12 or 12}:{dt:%M %p}"


def _channel_list(names: list[str]) -> str:
    shown = ", ".join(names[:MAX_NAMED_CHANNELS])
    return shown + (f" and {len(names) - MAX_NAMED_CHANNELS} more" if len(names) > MAX_NAMED_CHANNELS else "")


def reliant_channels(s: Session, src: Source) -> tuple[list[str], int | None]:
    """Selected channels mapped to this source with no other working source, and when the guide
    data they have runs out (the latest end among their enabled sources' last good copies)."""
    rows = s.execute(
        select(OutputChannel.id, OutputChannel.name, ChannelMapping.source_id)
        .join(ChannelMapping, ChannelMapping.channel_id == OutputChannel.id)
        .where(OutputChannel.selected.is_(True), OutputChannel.present.is_(True), OutputChannel.ignored.is_(None))
    ).all()
    by_channel: dict[int, tuple[str, set[int]]] = {}
    for cid, name, sid in rows:
        by_channel.setdefault(cid, (name, set()))[1].add(sid)
    sources = {x.id: x for x in s.scalars(select(Source).where(Source.enabled.is_(True)))}
    names, ends = [], []
    for name, sids in by_channel.values():
        if src.id not in sids:
            continue
        others = [sources[i] for i in sids if i != src.id and i in sources]
        if any(o.failing_since is None and not is_stale(o) for o in others):
            continue
        names.append(name)
        end = max((x.data_end for x in [src, *others] if x.data_end), default=None)
        if end:
            ends.append(end)
    return sorted(names, key=str.lower), (min(ends) if ends else None)


def _impact(src: Source, names: list[str], runs_out: int | None, values: dict) -> str:
    if not names:
        return "No channel relies on it alone: other sources cover all of its channels."
    when = f" Their guide data runs out {_when(runs_out, values.get('timezone'))}." if runs_out else ""
    n = len(names)
    return f"{n} channel{'' if n == 1 else 's'} rel{'ies' if n == 1 else 'y'} on it alone: {_channel_list(names)}.{when}"


def _down_message(src: Source, names, runs_out, values, now, still: bool) -> tuple[str, str]:
    since = _when(src.failing_since, values.get("timezone"))
    title = f"{'Still down' if still else 'EPG source down'}: {src.name}"
    body = (f"{src.name} has failed to download for {_duration(now - src.failing_since)} (since {since}).\n"
            f"Last error: {src.last_error or 'unknown'}\n{_impact(src, names, runs_out, values)}")
    return title, body


# ------------------------------------------------------------------ checking


def _due(src: Source, state: dict, values: dict, s: Session, now: int) -> tuple[str, str, str] | None:
    """The one alert this source is due (kind, title, body), if any."""
    down_for = now - src.failing_since
    down_after = float(values.get("alert_down_hours") or 6) * 3600
    guide_left = float(values.get("alert_guide_left_hours") or 24) * 3600
    remind = float(values.get("alert_reminder_hours") or 0) * 3600
    names, runs_out = reliant_channels(s, src)
    if (not state.get("guide_at") and (src.fail_count or 0) >= 2 and names and runs_out is not None
            and runs_out - now < guide_left):
        left = f"in {_duration(runs_out - now)}" if runs_out > now else "now"
        return ("guide", f"Guide running out: {src.name}",
                f"{src.name} has been down for {_duration(down_for)}, and the guide for the channels that rely on "
                f"it runs out {left} ({_when(runs_out, values.get('timezone'))}).\n"
                f"Last error: {src.last_error or 'unknown'}\n{_impact(src, names, None, values)}")
    if state.get("acknowledged"):
        return None
    if not state.get("down_at") and down_for >= down_after:
        return ("down", *_down_message(src, names, runs_out, values, now, still=False))
    if state.get("last_sent") and remind > 0 and now - state["last_sent"] >= remind:
        return ("reminder", *_down_message(src, names, runs_out, values, now, still=True))
    return None


def check(source_ids: list[int] | None = None, now: int | None = None) -> list[str]:
    """Send the alerts that are due. Returns the titles sent (for tests and the log)."""
    now = now or int(time.time())
    sent = []
    with session_scope() as s:
        values = settings_store.get_all(s)
        if not urls(values):
            return sent
        stmt = select(Source)
        if source_ids is not None:
            stmt = stmt.where(Source.id.in_(source_ids))
        for src in s.scalars(stmt):
            state = dict(src.alert or {})
            if state and (not src.enabled or src.failing_since is None):
                # Turned off (nothing to say), or working again.
                if src.enabled and (state.get("down_at") or state.get("guide_at")):
                    downtime = _duration(now - state["since"]) if state.get("since") else "a while"
                    message = (f"EPG source back: {src.name}", f"{src.name} downloads again, after being down for {downtime}.")
                    if not _try_send(s, values, *message):
                        continue
                    sent.append(message[0])
                src.alert = None
                continue
            if not src.enabled or src.failing_since is None:
                continue
            if state.get("since") != src.failing_since:
                state = {"since": src.failing_since}  # a new outage
            due = _due(src, state, values, s, now)
            if due is not None:
                kind, title, body = due
                if not _try_send(s, values, title, body):
                    continue
                sent.append(title)
                if kind != "reminder":
                    state[f"{kind}_at"] = now
                state["last_sent"] = now
            if state != (src.alert or {}):
                src.alert = state
    return sent


def _try_send(s: Session, values: dict, title: str, body: str) -> bool:
    try:
        send(values, title, body)
    except Exception as exc:  # noqa: BLE001 - tried again at the next check
        log.warning("Sending the alert %r failed: %s", title, exc)
        _record(s, False, f"{title}: {exc}")
        return False
    log.info("Alert sent: %s", title)
    _record(s, True, title)
    return True


def acknowledge(s: Session, src: Source) -> None:
    """The user knows: no down alert or reminders for this outage (it's still tracked for recovery)."""
    if src.failing_since is None:
        return
    state = dict(src.alert or {})
    if state.get("since") != src.failing_since:
        state = {"since": src.failing_since}
    state["acknowledged"] = True
    src.alert = state
