"""The guide's rebuild schedule: a standard five-part cron expression ("15 * * * *": at 15 minutes
past every hour), run in the guide's time zone.

APScheduler reads crontab lines a little differently from cron itself, so expressions are turned
into its terms here rather than handed over as they are:

- Days of the week count from Sunday (0 or 7) as in cron, not from Monday as APScheduler's
  `from_crontab` does: "0 6 * * 0" is Sunday at 6 AM. They're spelled out as names ("sun,tue").
- Cron runs when *either* the day of the month or the day of the week matches if both are set;
  APScheduler needs both. Rather than run on fewer days than written, setting both is refused.

A schedule that runs more often than every `MIN_GAP_MINUTES` is refused too, as the minutes box
it replaced refused less than 5.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger

DEFAULT = "0 * * * *"
MIN_GAP_MINUTES = 5
RECENT_MINUTES = 15  # a scheduled build this soon after another is skipped (when that's turned on)

_DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
_DAY_NUMBERS = {name: i for i, name in enumerate(_DAYS)}
_FULL = {d[:3]: d for d in ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")}
_PART = re.compile(r"^(\*|[0-9a-z]+(?:-[0-9a-z]+)?)(?:/(\d+))?$")


class CronError(ValueError):
    """An expression that can't be used, with why in words."""


def zone(name: str | None):
    try:
        return ZoneInfo(name or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone falls back to UTC, as elsewhere
        return ZoneInfo("UTC")


def _day(token: str) -> int:
    if token.isdigit():
        n = int(token)
        if n > 7:
            raise CronError(f"Days of the week are 0–7 (0 and 7 are Sunday), not {n}")
        return n % 7
    full = _FULL.get(token[:3])
    if full and len(token) >= 3 and full.startswith(token):  # "mon", "monday"
        return _DAY_NUMBERS[token[:3]]
    raise CronError(f"“{token}” isn't a day of the week")


def _weekdays(field: str) -> str:
    """Cron's day-of-week field as APScheduler day names: "1-5" -> "mon,tue,wed,thu,fri"."""
    days: set[int] = set()
    for part in field.lower().split(","):
        m = _PART.match(part)
        if not m:
            raise CronError(f"“{part}” isn't a day of the week")
        span, step = m.group(1), int(m.group(2) or 1)
        if step < 1:
            raise CronError("A step (the number after /) must be at least 1")
        if span == "*":
            first, last = 0, 6
        elif "-" in span:
            a, b = span.split("-")
            first, last = _day(a), 7 if b == "7" else _day(b)  # "5-7": Friday to Sunday
            if last < first:
                raise CronError(f"“{part}” runs backwards")
        else:
            first = _day(span)
            last = 6 if m.group(2) else first  # "1/2": from Monday on, every other day
        days.update(d % 7 for d in range(first, last + 1, step))
    return ",".join(_DAYS[d] for d in sorted(days))


def normalize(expr: str | None) -> str:
    return " ".join((expr or "").split())


class _Trigger(CronTrigger):
    """APScheduler's cron trigger, past the hour that repeats when the clocks go back. In the second
    01:00 it gives that same 01:00 as the next run, for ever: the scheduler then spins on the one
    job and runs nothing else."""

    def get_next_fire_time(self, previous_fire_time, now):
        nxt = super().get_next_fire_time(previous_fire_time, now)
        if previous_fire_time is None or nxt is None:
            return nxt
        last = previous_fire_time.astimezone(timezone.utc)
        for minute in range(1, 181):  # a schedule is in whole minutes, and no clock goes back further
            if nxt is None or nxt.astimezone(timezone.utc) > last:
                return nxt
            nxt = super().get_next_fire_time(None, (last + timedelta(minutes=minute)).astimezone(self.timezone))
        return nxt


def trigger(expr: str | None, tz_name: str | None = None) -> CronTrigger:
    """The APScheduler trigger for a cron expression. Raises CronError."""
    expr = normalize(expr)
    parts = expr.split(" ") if expr else []
    if len(parts) != 5:
        raise CronError("A cron expression has five parts: minute, hour, day of the month, month and "
                        "day of the week, such as “0 * * * *”")
    minute, hour, dom, month, dow = parts
    if dom not in ("*", "?") and dow not in ("*", "?"):
        raise CronError("Set the day of the month or the day of the week, not both")
    try:
        return _Trigger(minute=minute, hour=hour, day="*" if dom == "?" else dom, month=month,
                        day_of_week=None if dow in ("*", "?") else _weekdays(dow), timezone=zone(tz_name))
    except CronError:
        raise
    except ValueError as exc:
        raise CronError(f"That isn't a cron expression this can run: {exc}") from exc


def next_runs(expr: str | None, tz_name: str | None = None, count: int = 3,
              after: datetime | None = None) -> list[datetime]:
    trig = trigger(expr, tz_name)
    now = after or datetime.now(timezone.utc)
    out: list[datetime] = []
    prev = None
    while len(out) < count:
        try:
            nxt = trig.get_next_fire_time(prev, prev + timedelta(microseconds=1) if prev else now)
        except (OverflowError, OSError, ValueError):  # centuries away
            break
        if nxt is None:
            break
        out.append(nxt)
        prev = nxt
    return out


def check(expr: str | None, tz_name: str | None = None) -> str:
    """The expression tidied, if it can be used. Raises CronError: unreadable, or more often
    than every MIN_GAP_MINUTES (looked at over two days of runs, or 600 of them)."""
    expr = normalize(expr)
    trig = trigger(expr, tz_name)
    try:
        prev = trig.get_next_fire_time(None, datetime.now(timezone.utc))
    except (OverflowError, OSError, ValueError):
        prev = None
    if prev is None:
        raise CronError("That schedule never runs")
    end = prev + timedelta(days=2)
    for _ in range(600):
        try:
            nxt = trig.get_next_fire_time(prev, prev + timedelta(microseconds=1))
        except (OverflowError, OSError, ValueError):  # years away (29 February): far enough
            break
        if nxt is None or nxt > end:
            break
        if nxt - prev < timedelta(minutes=MIN_GAP_MINUTES):
            raise CronError(f"Rebuilding more often than every {MIN_GAP_MINUTES} minutes isn't allowed")
        prev = nxt
    return expr


_HOURLY = [1, 2, 3, 4, 6, 8, 12, 24]


def from_minutes(minutes) -> str:
    """The schedule for the old "rebuild every N minutes" setting: 60 -> "0 * * * *", 30 ->
    "*/30 * * * *", 120 -> "0 */2 * * *". Anything else, the nearest of those every-N-hours ones."""
    try:
        n = max(int(minutes), MIN_GAP_MINUTES)
    except (TypeError, ValueError):
        return DEFAULT
    if n < 60 and 60 % n == 0:
        return f"*/{n} * * * *"
    hours = min(_HOURLY, key=lambda h: abs(h * 60 - n))
    if hours == 1:
        return DEFAULT
    if hours == 24:
        return "0 0 * * *"
    return f"0 */{hours} * * *"
