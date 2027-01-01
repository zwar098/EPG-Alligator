"""Exporting and importing the whole setup, and the automatic backups (`/config/backups`).

An export is one JSON file of what the user set up, keyed so it works on a fresh install too:
settings (passwords and keys only when asked for), formats, sources (by name), the channels' choices
and mappings (by Dispatcharr channel id, then uuid, then name; mappings by source name and the
source's channel id; not channels Dispatcharr no longer has or Channels › Ignored channels hides),
with the guide Dispatcharr had picked for each before auto-assign (`epg_hint`, which a fresh install
can't learn: Dispatcharr points at this app by then) and each channel's logo choice (with the
images uploaded for them, in `logo_files`), and TMDB fixes. Downloaded data, caches and history are left out: the app
rebuilds them.

Importing either replaces the setup (what the file lacks is removed, deselected or reset) or merges
(only what the file holds is applied). Secrets the file doesn't carry are kept either way, and the
login comes only with a file exported with its secrets. A preview runs the whole import and rolls
it back, so it counts exactly what the import would do; before a real import the current setup is
saved to the backups folder.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config, cron, logos, settings_store, updates
from .fixes import channel_of
from .formatting.formats import normalize_formats, validate_formats
from .models import ChannelMapping, OutputChannel, Source, TmdbTitle
from .redact import HIDDEN, hide

log = logging.getLogger(__name__)

APP = "epg-alligator"
OLD_APPS = {"epg-aggregator"}  # files from before the app was renamed
FORMAT = 1
MODES = ("replace", "merge")

# Settings that belong to this install, not to the setup.
LOCAL_KEYS = {"setup_complete", "session_secret", "dispatcharr_epg_source_id"}
CONNECTION_KEYS = ("dispatcharr_url", "dispatcharr_auth_mode", "dispatcharr_username", "dispatcharr_api_key",
                   "dispatcharr_password")
LOGIN_KEYS = {"auth_enabled", "auth_username", "auth_password_hash"}
SECRETS = settings_store.SECRET_KEYS - {"session_secret", "revoked_sessions"}  # the Dispatcharr key/password, TMDB key, alert URLs, login
SOURCE_FIELDS = ("kind", "location", "enabled", "priority", "refresh_hours", "stale_after_hours",
                 "time_offset_minutes", "user_agent", "dispatcharr_id", "dispatcharr_url", "dispatcharr_unlinked")

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # as datetime.weekday counts
BEFORE_IMPORT_KEEP = 5  # safety copies kept
_NAME = re.compile(r"^(auto|before-import)-[\d-]+\.json$")


class ImportProblem(ValueError):
    """The file can't be imported; the message says why."""


def _portable_keys() -> set[str]:
    return set(settings_store.DEFAULTS) - LOCAL_KEYS


# ------------------------------------------------------------------ export


def export(s: Session, include_secrets: bool = False, hide_in_addresses: bool = False) -> dict[str, Any]:
    """`hide_in_addresses`: without the passwords in sources' addresses, for a file to share. The
    app's own backups keep them, or a source deleted since couldn't be restored (`to_download`
    takes them out)."""
    values = settings_store.get_all(s)
    keep = _portable_keys() - (set() if include_secrets else SECRETS | LOGIN_KEYS)
    settings = {k: values.get(k) for k in sorted(keep)}

    sources = s.scalars(select(Source).order_by(Source.priority, Source.id)).all()
    names = {src.id: src.name for src in sources}
    channels = []
    uploads: set[str] = set()
    for ch in s.scalars(select(OutputChannel).order_by(OutputChannel.number, OutputChannel.name)):
        if not ch.present or ch.ignored or not (ch.selected or ch.mappings or ch.mapping_edited or ch.logo):
            continue  # gone from Dispatcharr, hidden by Channels › Ignored channels (Teamarr's), or nothing to keep
        channels.append({
            "dispatcharr_id": ch.dispatcharr_id, "uuid": ch.uuid, "name": ch.name, "selected": bool(ch.selected),
            "manual": bool(ch.mapping_edited),
            **({"dispatcharr_pick": ch.epg_hint} if ch.epg_hint else {}),
            "mappings": [{"source": names.get(m.source_id), "xmltv_id": m.xmltv_id, "auto": bool(m.auto)}
                         for m in ch.mappings if m.source_id in names],
            **({"logo": _logo_out(ch.logo, names)} if ch.logo else {}),
        })
        if ch.logo and ch.logo.get("kind") == "upload":
            uploads.add(ch.logo["file"])
    fixes = [{"key": t.key, "title": t.title, "media": t.media, "pin": t.pin}
             for t in s.scalars(select(TmdbTitle).where(TmdbTitle.pin.is_not(None)).order_by(TmdbTitle.key))]
    data = {
        "app": APP, "format": FORMAT, "version": config.APP_VERSION,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "secrets_included": include_secrets,
        "settings": settings,
        "sources": [{"name": src.name, **{f: getattr(src, f) for f in SOURCE_FIELDS}}
                    for src in sources],
        "channels": channels,
        "logo_files": {name: base64.b64encode(path.read_bytes()).decode("ascii")
                       for name in sorted(uploads) if (path := logos.upload_path(name))},
        "tmdb_fixes": fixes,
    }
    return _hide_addresses(data) if hide_in_addresses else data


ADDRESSES = ("location", "dispatcharr_url")


def _hide_addresses(data: dict[str, Any]) -> dict[str, Any]:
    """The file without the passwords in its sources' addresses."""
    def hidden(item: dict, fields: tuple[str, ...]) -> dict:
        return {**item, **{f: hide(item[f]) for f in fields if isinstance(item.get(f), str)}}

    return {**data, "sources": [hidden(src, ADDRESSES) for src in data.get("sources") or []],
            "channels": [{**ch, "dispatcharr_pick": hidden(ch["dispatcharr_pick"], ("source_url",))} if ch.get("dispatcharr_pick") else ch
                         for ch in data.get("channels") or []]}


def load(name: str) -> dict[str, Any] | None:
    """What a backup in the folder holds; None when there's no such backup."""
    path = path_of(name)
    if path is None or updates.NAME.match(name):  # those are databases, with passwords and keys
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ImportProblem("This backup is damaged") from exc
    return read(data)


def to_download(data: dict[str, Any], login: bool) -> dict[str, Any]:
    """A backup as the app gives it out, the same as an export: with passwords and keys only if it was
    saved with them and a login keeps others from downloading it."""
    if login and data.get("secrets_included"):
        return data
    settings = {k: v for k, v in (data.get("settings") or {}).items() if k not in SECRETS | LOGIN_KEYS}
    return _hide_addresses({**data, "secrets_included": False, "settings": settings})


def _addresses_in(name: str, fields: dict[str, Any], existing: dict[str, Source], warnings: list[str]) -> None:
    """Put back the passwords a file leaves out, from the source here with the same address."""
    for f in ADDRESSES:
        value = fields.get(f)
        if not isinstance(value, str) or HIDDEN not in value:
            continue
        here = [existing[name]] if name in existing else []
        real = next((v for src in [*here, *existing.values()] if (v := getattr(src, f)) and hide(v) == value), None)
        if real:
            fields[f] = real
        elif f == "location":
            warnings.append(f"{name}: the file leaves out the password in its address. Add it on the Sources page")


def _logo_out(choice: dict, source_names: dict[int, str]) -> dict:
    """A logo choice for the file: a source by its name, as mappings are."""
    if choice.get("kind") == "source":
        return {"kind": "source", "source": source_names.get(choice.get("source_id")), "xmltv_id": choice.get("xmltv_id"),
                **({"twin": choice["twin"]} if choice.get("twin") else {})}
    return dict(choice)


def _logo_in(item: Any, source_ids: dict[str, int], files: dict[str, str]) -> dict | None:
    """A logo choice from the file, or None (automatic) when it can't be used here."""
    if not isinstance(item, dict):
        return None
    item = dict(item)
    if item.get("kind") == "source":
        item["source_id"] = source_ids.get(item.pop("source", None))
    elif item.get("kind") == "upload":
        item["file"] = files.get(item.get("file"))
    try:
        return logos.clean_choice(item)
    except logos.LogoError:
        return None


def _restore_logo_files(data: dict[str, Any], warnings: list[str]) -> dict[str, str]:
    """Save the file's uploaded logos here: the file's name -> the name it has here."""
    out: dict[str, str] = {}
    bad = 0
    for name, encoded in (data.get("logo_files") or {}).items():
        try:
            out[name] = logos.save_upload(base64.b64decode(str(encoded), validate=True))
        except (binascii.Error, ValueError):
            bad += 1
    if bad:
        warnings.append(f"{bad} uploaded logo{'s' if bad != 1 else ''} in the file couldn't be read; "
                        "those channels use their automatic logo")
    return out


def file_name(kind: str = "setup") -> str:
    return f"epg-alligator-{kind}-{datetime.now():%Y-%m-%d}.json"


# ------------------------------------------------------------------ reading a file


def read(data: Any) -> dict[str, Any]:
    """The file's contents, checked enough to import: ImportProblem when it isn't an export."""
    if not isinstance(data, dict) or (data.get("app") != APP and data.get("app") not in OLD_APPS):
        raise ImportProblem("This isn't an EPG Alligator setup file")
    if not isinstance(data.get("format"), int) or data["format"] > FORMAT:
        raise ImportProblem("This file comes from a newer version of EPG Alligator; update this one first")
    for key, kind in (("settings", dict), ("sources", list), ("channels", list), ("tmdb_fixes", list),
                      ("logo_files", dict)):
        if not isinstance(data.get(key, kind()), kind):
            raise ImportProblem(f"The file's {key} are damaged")
    names = [src.get("name") for src in data.get("sources") or [] if isinstance(src, dict)]
    if len(names) != len(data.get("sources") or []) or not all(isinstance(n, str) and n.strip() for n in names):
        raise ImportProblem("Every source in the file needs a name")
    if len(set(names)) != len(names):
        raise ImportProblem("The file names a source twice")
    return data


def keeps_connection(s: Session, data: dict[str, Any], first_run: bool = False) -> bool:
    """Whether this app's Dispatcharr connection stays as it is. Its parts only work together, so it's
    never mixed with the file's: it stays when it's complete and the file's isn't, and on a first run
    always, as it was entered minutes ago."""
    if not can_reach_dispatcharr(settings_store.get_all(s)):
        return False
    file_settings = data.get("settings") or {}
    return first_run or not data.get("secrets_included") or not can_reach_dispatcharr(file_settings)


def connection(s: Session, data: dict[str, Any], first_run: bool = False) -> dict[str, Any]:
    """The settings Dispatcharr would be reached with after importing `data` (for the sync before
    the channels are matched)."""
    values = settings_store.get_all(s)
    if keeps_connection(s, data, first_run):
        return values
    file_settings = data.get("settings") or {}
    for k in CONNECTION_KEYS:
        if file_settings.get(k) not in (None, "") and (k not in SECRETS or data.get("secrets_included")):
            values[k] = file_settings[k]
    return values


def can_reach_dispatcharr(values: dict[str, Any]) -> bool:
    if not values.get("dispatcharr_url"):
        return False
    if (values.get("dispatcharr_auth_mode") or "api_key") == "password":
        return bool(values.get("dispatcharr_username") and values.get("dispatcharr_password"))
    return bool(values.get("dispatcharr_api_key"))


# ------------------------------------------------------------------ importing


def apply(s: Session, data: dict[str, Any], mode: str, check_settings=None,
          first_run: bool = False) -> dict[str, Any]:
    """Import `data` into the session (not committed). Returns what changed. `check_settings`
    validates settings as the Settings page would (api/system.py); it raises on a bad value.
    `first_run`: it's the setup wizard's restore (see keeps_connection)."""
    if mode not in MODES:
        raise ImportProblem("Import as replace or merge")
    data = read(data)
    replace = mode == "replace"
    out: dict[str, Any] = {"mode": mode, "warnings": []}

    # Settings
    portable = _portable_keys()
    from_file = settings_store.upgrade_settings(  # an older version's names
        data.get("settings") or {}, None if replace else settings_store.get(s, "rules_off"))
    given = {k: v for k, v in from_file.items() if k in portable}
    unknown = sorted(set(from_file) - portable - LOCAL_KEYS)
    if unknown:
        out["warnings"].append(f"{len(unknown)} setting{'s' if len(unknown) != 1 else ''} this version doesn't know "
                               f"were skipped ({', '.join(unknown[:5])}{'…' if len(unknown) > 5 else ''})")
    with_secrets = bool(data.get("secrets_included"))
    secrets = {k: v for k, v in given.items() if k in SECRETS - LOGIN_KEYS and v not in (None, "")}
    login = {k: given[k] for k in LOGIN_KEYS if k in given} if with_secrets else {}
    if login.get("auth_enabled") and not login.get("auth_password_hash"):
        login = {}  # a login without its password would lock everyone out
    plain = {k: v for k, v in given.items() if k not in SECRETS | LOGIN_KEYS}
    formats = plain.pop("formats", None)
    sponsor_changes = plain.pop("sponsor_changes", None)
    if sponsor_changes is not None and not (isinstance(sponsor_changes, dict)
                                            and all(isinstance(sponsor_changes.get(k, []), list) for k in ("removed", "added"))):
        raise ImportProblem("The file's sponsor list is damaged")
    if check_settings:
        try:
            plain = check_settings(plain)
        except Exception as exc:  # HTTPException from the Settings page's checks
            raise ImportProblem(f"A setting in the file can't be used: {getattr(exc, 'detail', exc)}") from exc
    if formats is not None:
        problems = validate_formats(normalize_formats(formats))
        if problems:
            raise ImportProblem(f"The file's formats have a problem: {problems[0]}")
    new = {**plain, **secrets, **login}
    if "sponsor_changes" in given:
        new["sponsor_changes"] = sponsor_changes
    if formats is not None or replace:
        new["formats"] = formats
    if replace:  # what the file lacks goes back to its default (secrets and the login stay)
        for k in portable - SECRETS - LOGIN_KEYS:
            new.setdefault(k, settings_store.DEFAULTS[k])
    before = settings_store.get_all(s)
    if keeps_connection(s, data, first_run):
        theirs = str(new.get("dispatcharr_url") or "").strip().rstrip("/")
        if theirs and theirs != str(before["dispatcharr_url"]).strip().rstrip("/"):
            out["warnings"].append(f"The Dispatcharr connection set here is kept; the file's address was {theirs}")
        for k in CONNECTION_KEYS:
            new.pop(k, None)
    changed = {k for k, v in new.items() if before.get(k) != v}
    settings_store.set_many(s, {k: new[k] for k in changed})
    out["settings"] = {"changed": len(changed - SECRETS - LOGIN_KEYS - {"formats"}),
                       "formats": "formats" in changed, "secrets": len(set(secrets) & changed),
                       "login": bool(login) and bool(set(login) & changed)}

    # Sources, by name
    existing = {src.name: src for src in s.scalars(select(Source))}
    added, updated, removed = [], [], []
    for item in data.get("sources") or []:
        fields = {f: item[f] for f in SOURCE_FIELDS if f in item}
        _addresses_in(item["name"], fields, existing, out["warnings"])
        src = existing.get(item["name"])
        if src is None:
            src = Source(name=item["name"], **fields)
            s.add(src)
            added.append(item["name"])
        elif any(getattr(src, f) != v for f, v in fields.items()):
            for f, v in fields.items():
                setattr(src, f, v)
            updated.append(item["name"])
    if replace:
        wanted = {item["name"] for item in data.get("sources") or []}
        removed = [name for name in existing if name not in wanted]
        gone = [existing[n].id for n in removed]
        if gone:  # their mappings first, so no loaded channel still holds one
            s.execute(delete(ChannelMapping).where(ChannelMapping.source_id.in_(gone)))
            for n in removed:
                s.delete(existing[n])
    s.flush()
    s.expire_all()
    out["sources"] = {"added": added, "updated": updated, "removed": removed}
    out["removed_source_ids"] = [existing[n].id for n in removed]
    source_ids = {src.name: src.id for src in s.scalars(select(Source))}

    # Channels: Dispatcharr id, then uuid, then a name only one channel has
    channels = list(s.scalars(select(OutputChannel)))
    by_id = {c.dispatcharr_id: c for c in channels}
    by_uuid = {c.uuid: c for c in channels if c.uuid}
    by_name: dict[str, list[OutputChannel]] = {}
    for c in channels:
        by_name.setdefault(c.name.strip().lower(), []).append(c)
    matched, unmatched, missing_sources = set(), [], set()
    selected = mappings = logo_choices = 0
    logo_files = _restore_logo_files(data, out["warnings"])

    def here(item: dict, id_key: str = "dispatcharr_id") -> OutputChannel | None:
        """The channel in this app that the file's is."""
        if ch := by_id.get(item.get(id_key)) or by_uuid.get(item.get("uuid")):
            return ch
        same = by_name.get(str(item.get("name") or "").strip().lower()) or []
        return same[0] if len(same) == 1 else None

    if new.get("fixes"):  # those for one channel: Dispatcharr may know it by another id here
        settings_store.set_many(s, {"fixes": [
            {**f, "channel": channel_of(ch)} if f.get("channel") and (ch := here(f["channel"], "id")) else f
            for f in new["fixes"]]})
    for item in data.get("channels") or []:
        if not isinstance(item, dict):
            continue
        ch = here(item)
        if ch is None or ch.id in matched:
            unmatched.append(str(item.get("name") or item.get("dispatcharr_id")))
            continue
        matched.add(ch.id)
        ch.selected = bool(item.get("selected"))
        ch.mapping_edited = bool(item.get("manual"))
        pick = item.get("dispatcharr_pick")
        if not ch.epg_hint and isinstance(pick, dict) and isinstance(pick.get("tvg_id"), str) and pick["tvg_id"]:
            # Only where Dispatcharr hasn't told this install one: a current pick is newer.
            hint = {k: pick.get(k) for k in ("tvg_id", "name", "source_url", "source_name")}
            if HIDDEN in str(hint["source_url"]):  # its password was left out: a source here may have it
                hint["source_url"] = next((v for src in s.scalars(select(Source)) for v in (src.dispatcharr_url, src.location)
                                           if v and hide(v) == hint["source_url"]), hint["source_url"])
            ch.epg_hint = hint
        selected += ch.selected
        for m in list(ch.mappings):
            ch.mappings.remove(m)
        s.flush()
        seen = set()
        for m in item.get("mappings") or []:
            sid = source_ids.get(m.get("source"))
            if sid is None:
                missing_sources.add(str(m.get("source")))
                continue
            if sid in seen or not m.get("xmltv_id"):
                continue
            seen.add(sid)
            ch.mappings.append(ChannelMapping(source_id=sid, xmltv_id=str(m["xmltv_id"]), rank=len(ch.mappings),
                                              auto=bool(m.get("auto"))))
            mappings += 1
        if "logo" in item or replace:
            ch.logo = _logo_in(item.get("logo"), source_ids, logo_files)
            logo_choices += ch.logo is not None
    cleared = 0
    if replace:
        for ch in channels:
            if ch.id not in matched and ch.present and not ch.ignored and (ch.selected or ch.mappings or ch.mapping_edited
                                                                             or ch.logo):
                ch.selected, ch.mapping_edited, ch.logo = False, False, None
                for m in list(ch.mappings):
                    ch.mappings.remove(m)
                cleared += 1
    s.flush()
    out["channels"] = {"matched": len(matched), "selected": selected, "mappings": mappings, "logos": logo_choices,
                       "unmatched": unmatched,
                       "cleared": cleared, "in_app": len(channels)}
    if missing_sources:
        out["warnings"].append("Mappings to sources the file doesn't have were skipped: " + ", ".join(sorted(missing_sources)))

    # TMDB fixes
    fixes = {f["key"]: f for f in data.get("tmdb_fixes") or [] if isinstance(f, dict) and f.get("key") and f.get("pin")}
    rows = {t.key: t for t in s.scalars(select(TmdbTitle).where(
        (TmdbTitle.key.in_(list(fixes))) | TmdbTitle.pin.is_not(None)))}
    pinned = unpinned = 0
    for key, f in fixes.items():
        row = rows.get(key)
        if row is None:
            s.add(TmdbTitle(key=key, title=str(f.get("title") or key), media=str(f.get("media") or "tv"),
                            status="pending", pin=f["pin"]))
            pinned += 1
        elif row.pin != f["pin"]:
            row.pin = f["pin"]
            pinned += 1
    if replace:
        for key, row in rows.items():
            if key not in fixes and row.pin is not None:
                row.pin = None
                unpinned += 1
    settings_store.rename_old_defaults(s)  # a file from before the rename brings the old guide name
    s.flush()
    out["tmdb"] = {"fixes": len(fixes), "changed": pinned, "cleared": unpinned}
    return out


# ------------------------------------------------------------------ backups folder


def folder() -> Path:
    return config.backups_dir()


def save(s: Session, kind: str, now: datetime | None = None) -> str:
    """Save the current setup to the backups folder; returns the file's name."""
    auto = kind == "auto"
    now = (now or datetime.now(timezone.utc)).astimezone(cron.zone(settings_store.get(s, "timezone")) if auto else None)
    stamp = now.strftime("%Y-%m-%d-%H%M%S")
    name = f"{kind}-{stamp}.json"
    path = folder() / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(export(s, include_secrets=settings_store.get(s, "backup_secrets")), indent=1), encoding="utf-8")
    config.private(tmp)
    tmp.replace(path)
    keep = settings_store.get(s, "backup_keep") if auto else BEFORE_IMPORT_KEEP
    for old in sorted(folder().glob(f"{kind}-*.json"), key=lambda p: p.stem, reverse=True)[keep:]:
        old.unlink(missing_ok=True)
    return name


def last_due(day: str, at: str, tz_name: str | None, now: datetime) -> datetime:
    """When the schedule last called for an automatic backup."""
    today = now.astimezone(cron.zone(tz_name))
    hour, minute = map(int, at.split(":"))
    for back in range(9):
        date = today.date() - timedelta(days=back)
        due = datetime(date.year, date.month, date.day, hour, minute, tzinfo=today.tzinfo)
        if due.timestamp() <= now.timestamp() and day in ("daily", DAYS[date.weekday()]):
            return due
    raise ValueError(f"no such day: {day}")


_one_at_a_time = threading.Lock()


def automatic(s: Session, now: datetime | None = None) -> str | None:
    """The automatic backup, if they're on and none was made since the schedule last called for one.
    So one missed while the computer was off is made once it's back."""
    with _one_at_a_time:
        if not settings_store.get(s, "auto_backup"):
            return None
        now = now or datetime.now(timezone.utc)
        due = last_due(*(settings_store.get(s, k) for k in ("backup_day", "backup_time", "timezone")), now)
        made = max((p.stat().st_mtime for p in folder().glob("auto-*.json")), default=0)
        return save(s, "auto", now) if made < due.timestamp() else None


def files() -> list[dict[str, Any]]:
    """The setup backups, and the database copies from before updates (updates.py), newest first."""
    out = updates.files()
    for path in folder().glob("*.json"):
        if _NAME.match(path.name):
            st = path.stat()
            with path.open(encoding="utf-8") as f:
                secrets = '"secrets_included": true' in f.read(500)  # near the top, before anything the user typed
            out.append({"name": path.name, "secrets": secrets, "kind": path.name.split("-")[0] if path.name.startswith("auto") else "before-import",
                        "size": st.st_size, "created": int(st.st_mtime)})
    return sorted(out, key=lambda f: f["created"], reverse=True)


def path_of(name: str) -> Path | None:
    """A backup's path, for a name `files` lists; None for anything else."""
    if "/" in (name or "") or "\\" in (name or "") or not (_NAME.match(name or "") or updates.NAME.match(name or "")):
        return None
    path = folder() / name
    return path if path.is_file() else None
