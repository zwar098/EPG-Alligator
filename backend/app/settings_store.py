"""App-wide settings kept in the `settings` table, with defaults."""

import os
import secrets
from typing import Any

from sqlalchemy.orm import Session

from .models import Setting

DEFAULTS: dict[str, Any] = {
    # First run
    "setup_complete": False,
    # Web UI login (optional)
    "auth_enabled": False,
    "auth_username": "",
    "auth_password_hash": "",
    # Dispatcharr connection
    "dispatcharr_url": "",
    "dispatcharr_auth_mode": "api_key",  # api_key | password
    "dispatcharr_api_key": "",
    "dispatcharr_username": "",
    "dispatcharr_password": "",
    "dispatcharr_sync_minutes": 60,
    # Guide window
    "guide_days": 7,
    "guide_past_hours": 6,
    # When the guide rebuilds on its own: a cron expression in the guide's time zone (see cron.py).
    # Builds also run after source updates and changes; with skip_build_if_recent, a scheduled
    # one is skipped when a build finished in the last 15 minutes or is running.
    "build_cron": "0 * * * *",
    "skip_build_if_recent": True,
    # Sources downloaded at the same time by "Refresh all" (each is still read and saved one at a time)
    "max_parallel_downloads": 3,
    # Merging
    "merge_mode": "priority",  # priority | majority (majority falls back to priority)
    "title_similarity": 80,  # 0-100, how alike titles must be to count as the same programme
    "min_overlap": 0.5,  # share of the shorter programme that must overlap
    "min_gap_fill_minutes": 5,  # smallest gap a lower-ranked source may fill
    "description_strategy": "priority",  # priority | longest
    "flag_strategy": "any",  # any | priority  (new / live / premiere)
    # The Rules page (rulebook.py): rules switched off, and what some of them go by. All of these are
    # saved through /api/rules.
    "rules_off": [],
    "fixes": [],  # exceptions for one show, made from its listing (fixes.py)
    "tba_minutes": 30,  # how far a "Teams TBA" listing may start from the game that fills it in
    "game_hours": 3,  # a game may still be on this long after it starts, so a listing then isn't a repeat
    "long_game_hours": 4,  # the same for football and baseball
    "live_early_minutes": 45,  # a game ESPN has on is live when it starts up to this long before the listing
    "aired_earlier_hours": 12,  # a game shown again within this long of a showing is a repeat
    "simulcast_minutes": 15,  # how far apart two channels' listings of one broadcast may start
    "taped_changes": None,  # to the taped news shows: {"removed": [...], "added": [...]} (None: none)
    "new_film_years": 1,  # a film keeps "Premiere" only if released this many years before its showing, or since
    "event_note_source": "listing",  # {event_note}: listing (ESPN fills gaps) | espn (the listing fills gaps)
    # Changes to the built-in sponsors to drop: {"removed": [...], "added": [...]} lines (None: none
    # yet; the old comma-separated "own_sponsors" are then the additions). Edited as text, sponsors_to_drop.
    "sponsor_changes": None,
    # Leagues' names in the guide (lists.league_rows): [{"league", "name", "sport"}]; text in 0.4.0
    "league_names": [],
    # Lists of "this = that" lines (formatting/lists.py)
    "added_leagues": "",  # leagues the app doesn't know, and their words: "United Cup = United Cup, World Team Cup"
    "own_team_names": "",  # "Short = Full", for |fullteams (before ESPN's names) and matching games at ESPN
    "known_changes": None,  # to the well-known shows' categories: {"removed": [...], "added": [...]} (None: none)
    # Auto-mapping
    "auto_map_threshold": 88,
    # Channels left out entirely (hidden, no guide, never auto-assigned)
    "ignore_teamarr_created": True,  # event channels Teamarr creates in Dispatcharr (tvg_id teamarr-event-...)
    "ignore_teamarr_guides": False,  # also channels whose Dispatcharr guide comes from Teamarr
    # Output + Dispatcharr auto-assign
    "public_base_url": "",  # how Dispatcharr reaches this app, e.g. http://epg-alligator:8080
    "auto_assign_enabled": False,
    "auto_assign_overwrite": False,
    # Channel logos (logos.py): a channel none of whose sources has a logo gets iptv-org's
    "logo_fill_iptv": True,
    "logo_newest_gracenote": False,  # Gracenote logos' newest versions (logos.find_newest)
    "logo_prefer_iptv": False,  # iptv-org's logos ahead of the sources' non-Gracenote ones
    # Automatic backups of the setup (backup.automatic), in the "timezone" below's time.
    "auto_backup": True,
    "backup_day": "daily",  # daily, or the day of a weekly one: sun … sat
    "backup_time": "03:00",
    "backup_keep": 7,
    "backup_secrets": False,  # with passwords and keys; also for the ones saved before imports
    "update_copy_days": 30,  # database copies from before updates are deleted after this; 0: never
    "logo_stations": False,  # local stations' own logos ahead of their network's (stationlogos.py)
    "logo_background": "dark",  # the player's guide the logos are for: dark | light
    "dispatcharr_epg_source_name": "EPG Alligator",
    "dispatcharr_epg_source_id": None,
    # Output formatting
    "sport_naming": "viewer",  # {sport}: viewer (as said where you watch, US: Soccer) | league (where the league plays: Football in England)
    "rank_style": "hash",  # ranks in {matchup_ranked} and {*_team_ranked}: hash ("#7 Wake Forest") | no ("No. 7 Wake Forest")
    "matchup_style": "listing",  # {matchup}: listing (as the listing writes it) | sport (home first for soccer, rugby, cricket)
    "gamethumbs_base_url": "",  # prefix for relative artwork paths in format templates
    # TMDB (see metadata/enrich.py): off until turned on with a key
    "tmdb_enabled": False,
    "tmdb_api_key": "",  # v3 API key or v4 read access token; secret
    "tmdb_language": "en-US",  # also picks the country for ratings (TV-14, PG-13)
    "tmdb_types": ["movie", "series", "kids", "other"],  # content types looked up
    "tmdb_artwork": "poster",  # poster | landscape | none
    "tmdb_always_artwork": False,  # replace the sources' artwork too, not just fill where there's none
    "tmdb_prefer_details": False,  # TMDB's plot, episode title, numbers and air date over the sources'
    "timezone": os.environ.get("TZ") or "UTC",  # for {start|time} and similar in templates
    "formats": None,  # content types + templates; None = built-in defaults
    # Alerts when a source stays down (see alerts.py)
    "notify_urls": "",  # Apprise URLs, one per line; secret
    "alert_down_hours": 6,  # alert once a source has failed this long
    "alert_guide_left_hours": 24,  # alert once channels relying on it have less guide than this left
    "alert_reminder_hours": 24,  # repeat until it recovers or is acknowledged; 0 = no reminders
}

# Never sent to the browser.
SECRET_KEYS = {"auth_password_hash", "dispatcharr_api_key", "dispatcharr_password", "session_secret", "notify_urls",
               "tmdb_api_key", "revoked_sessions"}


# Saved values that were the defaults under the app's old name ("EPG Aggregator"): they follow the
# new one. A name the user chose stays.
OLD_DEFAULTS = {"dispatcharr_epg_source_name": "EPG Aggregator"}


# On/off settings that became rules' own switches (rules_off) -> the rules each one switched. The
# college leagues and the rankings ran while either ESPN setting was on.
NOW_RULES = {
    "espn_fill_tba": ("espn_teams", "espn_encore"),
    "espn_mark_replays": ("espn_live", "espn_replay", "espn_joined"),
    "drop_sponsors": ("sponsors",),
    "live_replaces_new": ("live_replaces_new",),
    "premiere_replaces_new": ("premiere_replaces_new",),
}
_EITHER_ESPN = ("college_league", "ranks")


def _to_rules_off(old: dict[str, Any], off: list[str]) -> list[str]:
    """`off` with the rules the settings in `old` switched as those had them."""
    now = {r: bool(v) for k, v in old.items() for r in NOW_RULES[k]}
    if "espn_fill_tba" in old or "espn_mark_replays" in old:
        either = bool(old.get("espn_fill_tba", True) or old.get("espn_mark_replays", True))
        now.update(dict.fromkeys(_EITHER_ESPN, either))
    return sorted({r for r in off if r not in now} | {r for r, on in now.items() if not on})


def rename_old_defaults(s: Session) -> None:
    for key, old in OLD_DEFAULTS.items():
        row = s.get(Setting, key)
        if row is not None and row.value == old:
            row.value = DEFAULTS[key]
    # "Rebuild every N minutes" became a cron schedule.
    old = s.get(Setting, "build_interval_minutes")
    if old is not None:
        if s.get(Setting, "build_cron") is None:
            s.add(Setting(key="build_cron", value=upgrade_settings({"build_interval_minutes": old.value})["build_cron"]))
        s.delete(old)
    # On/off settings that moved to the Rules page.
    rows = [row for key in NOW_RULES if (row := s.get(Setting, key)) is not None]
    if rows:
        set_many(s, {"rules_off": _to_rules_off({r.key: r.value for r in rows}, get(s, "rules_off") or [])})
        for row in rows:
            s.delete(row)
    s.flush()


def upgrade_settings(values: dict[str, Any], rules_off: list[str] | None = None) -> dict[str, Any]:
    """Settings saved by an older version (a backup file's), in this version's terms. `rules_off`:
    the rules off now, for the ones an older file says nothing about."""
    values = dict(values)
    if "build_interval_minutes" in values:
        from .cron import from_minutes

        minutes = values.pop("build_interval_minutes")
        values.setdefault("build_cron", from_minutes(minutes))
    old = {k: values.pop(k) for k in NOW_RULES if k in values}
    if old:
        values["rules_off"] = _to_rules_off(old, values.get("rules_off") or rules_off or [])
    return values


def get_all(s: Session) -> dict[str, Any]:
    values = dict(DEFAULTS)
    for row in s.query(Setting).all():
        values[row.key] = row.value
    return values


def get(s: Session, key: str) -> Any:
    row = s.get(Setting, key)
    return row.value if row is not None else DEFAULTS.get(key)


def set_many(s: Session, values: dict[str, Any]) -> None:
    for key, value in values.items():
        row = s.get(Setting, key)
        if row is None:
            s.add(Setting(key=key, value=value))
        else:
            row.value = value
    s.flush()


def public_view(values: dict[str, Any]) -> dict[str, Any]:
    """Settings safe to show in the UI; secrets become a has_<key> flag."""
    out = {k: v for k, v in values.items() if k not in SECRET_KEYS}
    for k in SECRET_KEYS:
        out[f"has_{k}"] = bool(values.get(k))
    return out


def session_secret(s: Session) -> str:
    value = get(s, "session_secret")
    if not value:
        value = secrets.token_urlsafe(48)
        set_many(s, {"session_secret": value})
    return value
