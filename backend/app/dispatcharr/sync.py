"""Keep the local channel list in step with Dispatcharr, and push guide assignments back."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
import time

from sqlalchemy import select

from .. import progress, settings_store
from ..db import session_scope
from ..ignore import apply_ignore_rules
from ..models import OutputChannel, OutputProgramme
from .client import DispatcharrClient, DispatcharrError
from . import sources as dispatcharr_sources

log = logging.getLogger(__name__)


def _eff(ch: dict, field: str):
    value = ch.get(f"effective_{field}")
    return value if value is not None else ch.get(field)


def _epg_hints(client: DispatcharrClient, values: dict) -> dict[int, dict] | None:
    """Dispatcharr guide entry id -> what it is, for every entry that isn't this app's own."""
    try:
        sources = {e["id"]: e for e in client.list_epg_sources()}
        entries = client.list_epg_data()
    except DispatcharrError as exc:
        log.warning("Could not read Dispatcharr's guide entries: %s", exc)
        return None
    own = values.get("dispatcharr_epg_source_id")
    hints: dict[int, dict] = {}
    for e in entries:
        tvg_id = e.get("tvg_id")
        src = sources.get(e.get("epg_source")) or {}
        if not tvg_id or tvg_id.startswith("epgagg.") or (own and src.get("id") == own):
            continue
        hints[e["id"]] = {"tvg_id": tvg_id, "name": e.get("name"), "source_url": src.get("url") or None,
                          "source_name": src.get("name")}
    return hints


def _made_again(channels: list[dict], existing: dict[int, OutputChannel]) -> dict[int, OutputChannel]:
    """Channels deleted in Dispatcharr and made again there: new id -> the channel it was, which keeps
    its selection, sources and logo. By name, when just one new channel and one that's gone have it;
    the number, then the tvg-id, tell several apart."""
    def name(x: str | None) -> str:
        return " ".join((x or "").lower().split())

    here = {ch.get("id") for ch in channels}
    new: dict[str, list[dict]] = defaultdict(list)
    for ch in channels:
        if ch.get("id") is not None and ch["id"] not in existing and name(_eff(ch, "name")):
            new[name(_eff(ch, "name"))].append(ch)
    gone: dict[str, list[OutputChannel]] = defaultdict(list)
    for did, row in existing.items():
        if did not in here:
            gone[name(row.name)].append(row)
    out: dict[int, OutputChannel] = {}
    for key, made in new.items():
        rows = gone.get(key, [])
        if len(made) == len(rows) == 1:
            out[made[0]["id"]] = rows[0]
            continue
        for ch in made if rows else ():
            number, tvg = _eff(ch, "channel_number"), _eff(ch, "tvg_id")
            for same in (lambda r: number is not None and r.number == float(number), lambda r: tvg and r.tvg_id == tvg):
                hits = [r for r in rows if same(r) and r not in out.values()]
                rivals = [c for c in made if c is not ch and c["id"] not in out
                          and (_eff(c, "channel_number"), _eff(c, "tvg_id")) == (number, tvg)]
                if len(hits) == 1 and not rivals:
                    out[ch["id"]] = hits[0]
                    break
    return out


def sync_channels(values: dict | None = None) -> dict:
    """Pull channels from Dispatcharr into output_channels. Selection is preserved. `values`: the
    settings to use instead of the saved ones (an import syncs with the connection it brings)."""
    if values is None:
        with session_scope() as s:
            values = settings_store.get_all(s)
    with DispatcharrClient.from_settings(values) as client:
        channels = client.list_channels()
        groups = client.list_groups()
        try:
            in_profiles: dict[int, list[str]] | None = defaultdict(list)
            for p in client.list_profiles():
                for did in p.get("channels") or []:
                    if isinstance(did, int) and p.get("name"):
                        in_profiles[did].append(p["name"])
        except DispatcharrError as exc:  # an older Dispatcharr: the Guide page's filter just has none
            log.warning("Could not read Dispatcharr's channel profiles: %s", exc)
            in_profiles = None
        hints = _epg_hints(client, values) if any(_eff(ch, "epg_data_id") for ch in channels) else {}
        try:
            with session_scope() as s:
                dispatcharr_sources.refresh(s, client, values)  # for the Sources page's notices
        except DispatcharrError as exc:
            log.warning("Could not read Dispatcharr's EPG sources: %s", exc)

    added = updated = removed = 0
    with session_scope() as s:
        existing = {c.dispatcharr_id: c for c in s.scalars(select(OutputChannel))}
        seen: set[int] = set()
        back = _made_again(channels, existing)
        for did, row in back.items():
            existing.pop(row.dispatcharr_id)
            row.dispatcharr_id = did
            existing[did] = row
        s.flush()
        for ch in channels:
            did = ch.get("id")
            if did is None:
                continue
            seen.add(did)
            number = _eff(ch, "channel_number")
            fields = {
                "uuid": ch.get("uuid"),
                "name": _eff(ch, "name") or f"Channel {did}",
                "number": float(number) if number is not None else None,
                "group_name": groups.get(_eff(ch, "channel_group_id")),
                "tvg_id": _eff(ch, "tvg_id"),
                "epg_data_id": _eff(ch, "epg_data_id"),
                "dispatcharr_logo_id": _eff(ch, "logo_id"),  # shown beside ours; never changed from here
                "present": True,
            }
            # Remember the guide the user had picked. Once auto-assign points the channel at this app,
            # there is no new hint and the old one stays.
            if in_profiles is not None:
                fields["profiles"] = in_profiles.get(did, [])
            hint = (hints or {}).get(fields["epg_data_id"])
            if hint:
                fields["epg_hint"] = hint
            row = existing.get(did)
            if row is None:
                s.add(OutputChannel(dispatcharr_id=did, selected=False, **fields))
                added += 1
            else:
                for k, v in fields.items():
                    setattr(row, k, v)
                updated += 1
        for did, row in existing.items():
            if did not in seen and row.present:
                row.present = False
                removed += 1
        s.flush()
        apply_ignore_rules(s, values)
        settings_store.set_many(s, {"dispatcharr_last_sync": int(time.time())})
    log.info("Dispatcharr sync: %d added, %d updated, %d removed", added, updated, removed)
    again = f", {len(back)} made again" if back else ""
    progress.set_result(message=f"{len(channels)} channels ({added} new, {removed} removed{again})")
    return {"added": added, "updated": updated, "removed": removed, "total": len(channels)}


PREVIOUS_KEY = "auto_assign_previous"  # Dispatcharr channel id (str) -> guide entry id it had before


def auto_assign(only: set[int] | None = None, overwrite: bool | None = None) -> dict:
    """Register our output as an EPG source in Dispatcharr and link each selected channel to it.
    `only` limits linking to these Dispatcharr channel ids (to try it on a few first); `overwrite`
    overrides the setting for this run."""
    with session_scope() as s:
        values = settings_store.get_all(s)
    base = (values.get("public_base_url") or "").rstrip("/")
    if not base:
        raise DispatcharrError("Set the app's address (as Dispatcharr sees it) before auto-assigning")
    epg_url = f"{base}/epg.xml"
    name = values.get("dispatcharr_epg_source_name") or settings_store.DEFAULTS["dispatcharr_epg_source_name"]
    if overwrite is None:
        overwrite = bool(values.get("auto_assign_overwrite"))

    with DispatcharrClient.from_settings(values) as client:
        source = None
        known_id = values.get("dispatcharr_epg_source_id")
        for src in client.list_epg_sources():
            if src.get("id") == known_id or src.get("url") == epg_url or src.get("name") == name:
                source = src
                break
        if source is None:
            source = client.create_epg_source(name, epg_url)
        else:
            # Found by its id: the address or name may have changed since (the app was renamed).
            changed = {k: v for k, v in (("url", epg_url), ("name", name)) if source.get(k) != v}
            if changed:
                source = client.update_epg_source(source["id"], changed)
        sid = source["id"]
        with session_scope() as s:
            settings_store.set_many(s, {"dispatcharr_epg_source_id": sid})

        progress.update(stage="Waiting for Dispatcharr to read the guide")
        before = client.get_epg_source(sid).get("updated_at")
        client.refresh_epg_source(sid)
        try:
            client.wait_for_epg_source(sid, before)
        except DispatcharrError as exc:
            if not re.search(r"connect|time.?out|resolve|40[34]|50[234]", str(exc), re.I):
                raise
            raise DispatcharrError(f"{exc}. Check that Dispatcharr can open {epg_url}; the address is set in "
                                   "Settings › Dispatcharr, This app's address") from exc
        progress.update(stage="Linking channels")

        by_tvg = {d["tvg_id"]: d["id"] for d in client.list_epg_data() if d.get("epg_source") == sid}
        current = {ch["id"]: _eff(ch, "epg_data_id") for ch in client.list_channels()}

        with session_scope() as s:
            # Only channels that actually have guide data; linking an empty guide helps nobody.
            selected = s.scalars(
                select(OutputChannel).where(
                    OutputChannel.selected.is_(True),
                    OutputChannel.present.is_(True),
                    OutputChannel.ignored.is_(None),
                    OutputChannel.id.in_(select(OutputProgramme.channel_id).distinct()),
                )
            ).all()
            targets = [(c.dispatcharr_id, c.output_id) for c in selected if only is None or c.dispatcharr_id in only]

        associations, skipped, missing, linked = [], 0, 0, 0
        for did, output_id in targets:
            epg_id = by_tvg.get(output_id)
            if epg_id is None:
                missing += 1
                continue
            have = current.get(did)
            if have == epg_id:
                linked += 1
                continue
            if have and not overwrite:
                skipped += 1
                continue
            associations.append({"channel_id": did, "epg_data_id": epg_id})
        if associations:
            # Remember what each channel had before this app first relinked it, so it can be put back.
            with session_scope() as s:
                previous = dict(settings_store.get(s, PREVIOUS_KEY) or {})
                for a in associations:
                    previous.setdefault(str(a["channel_id"]), current.get(a["channel_id"]))
                settings_store.set_many(s, {PREVIOUS_KEY: previous})
            client.batch_set_epg(associations)

    result = {
        "at": int(time.time()),
        "assigned": len(associations),
        "already_linked": linked,
        "skipped_existing": skipped,
        "not_in_dispatcharr_guide": missing,
        "epg_source_id": sid,
    }
    with session_scope() as s:
        settings_store.set_many(s, {"auto_assign_last": result})
    log.info("Auto-assign: %s", result)
    parts = [f"{len(associations)} newly linked"] * bool(associations) + [f"{linked} already linked"] * bool(linked) +         [f"{skipped} kept their own guide"] * bool(skipped) + [f"{missing} not in Dispatcharr's copy yet"] * bool(missing)
    progress.set_result(message=", ".join(parts) or "No channels to link")
    return result


def restore_previous() -> dict:
    """Undo auto-assign: turn it off and give channels back the guide they had before this app
    linked them. Channels pointed somewhere else since then are left alone."""
    with session_scope() as s:
        values = settings_store.get_all(s)
        settings_store.set_many(s, {"auto_assign_enabled": False})  # or the next build relinks them
    previous: dict[str, int | None] = dict(values.get(PREVIOUS_KEY) or {})
    if not previous:
        progress.set_result(message="Nothing to put back")
        return {"restored": 0, "changed_since": 0, "gone": 0}
    ours_source = values.get("dispatcharr_epg_source_id")

    with DispatcharrClient.from_settings(values) as client:
        progress.update(stage="Reading Dispatcharr's channels")
        entries = client.list_epg_data()
        ours = {e["id"] for e in entries if e.get("epg_source") == ours_source}
        exists = {e["id"] for e in entries}
        current = {ch["id"]: _eff(ch, "epg_data_id") for ch in client.list_channels()}

        associations, changed_since, gone = [], 0, 0
        for key, old in previous.items():
            did = int(key)
            if did not in current:
                continue  # channel deleted in Dispatcharr
            if current[did] not in ours:
                changed_since += 1  # someone picked another guide since; leave it
                continue
            if old is not None and old not in exists:
                gone += 1  # that guide entry no longer exists in Dispatcharr
                continue
            associations.append({"channel_id": did, "epg_data_id": old})
        if associations:
            progress.update(stage="Putting back the previous guides")
            client.batch_set_epg(associations)

    result = {"restored": len(associations), "changed_since": changed_since, "gone": gone}
    with session_scope() as s:  # the last run's outcome no longer holds
        settings_store.set_many(s, {PREVIOUS_KEY: {}, "auto_assign_last": {"at": int(time.time()), **result}})
    log.info("Restored previous guides: %s", result)
    extra = [f"{changed_since} changed since, left alone"] * bool(changed_since) +             [f"{gone} whose old guide no longer exists"] * bool(gone)
    progress.set_result(message=", ".join([f"{len(associations)} channels back on their previous guide", *extra]))
    return result
