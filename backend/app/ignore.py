"""Channels the app leaves out entirely, such as the event channels Teamarr creates.

An ignored channel is hidden from the channel list, gets no guide in the output, and is never
touched by auto-assign. The reason is stored on the channel (`OutputChannel.ignored`) so every
query can filter on it cheaply; it is recomputed after each Dispatcharr sync, each build, and
whenever the settings below change.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import settings_store
from .models import OutputChannel

SETTING_KEYS = ("ignore_teamarr_created", "ignore_teamarr_guides")
CREATED_BY_TEAMARR = "Created by Teamarr"
GUIDE_FROM_TEAMARR = "Guide comes from Teamarr"


def teamarr_kind(ch: OutputChannel) -> str | None:
    """'created' for channels Teamarr made (tvg_id 'teamarr-event-…'), 'guide' for channels whose
    Dispatcharr guide comes from a Teamarr EPG source, else None."""
    hint = ch.epg_hint or {}
    if any((i or "").lower().startswith("teamarr-") for i in (ch.tvg_id, hint.get("tvg_id"))):
        return "created"
    if "teamarr" in (hint.get("source_name") or "").lower():
        return "guide"
    return None


def ignore_reason(ch: OutputChannel, values: dict) -> str | None:
    kind = teamarr_kind(ch)
    if kind == "created" and values.get("ignore_teamarr_created"):
        return CREATED_BY_TEAMARR
    if kind and values.get("ignore_teamarr_guides"):
        return CREATED_BY_TEAMARR if kind == "created" else GUIDE_FROM_TEAMARR
    return None


def apply_ignore_rules(s: Session, values: dict | None = None) -> int:
    """Update every channel's `ignored` reason. Returns how many changed."""
    values = values if values is not None else settings_store.get_all(s)
    changed = 0
    for ch in s.scalars(select(OutputChannel)):
        reason = ignore_reason(ch, values)
        if ch.ignored != reason:
            ch.ignored = reason
            changed += 1
    s.flush()
    return changed
