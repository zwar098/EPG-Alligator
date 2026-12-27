"""The Rules page: every rule that can change a listing, how it decides, and what it did in the
last build (from the steps kept with each listing, history.py)."""

from __future__ import annotations

import json
from collections import Counter

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import auth, history, rulebook, scheduler, settings_store, trial
from ..db import get_session
from ..models import BuildRun, OutputChannel, OutputProgramme

router = APIRouter(prefix="/api/rules", dependencies=[Depends(auth.require_user)])

EVERY = {"merged", "sorted"}  # steps every listing has, so they aren't stored
AIRINGS = 25  # shown per title
STEPS = func.json_extract(OutputProgramme.data, "$._steps")  # just the steps, not whole listings


@router.get("")
def rules(s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    counts: Counter = Counter()
    listings, told = 0, False
    for steps in s.scalars(select(STEPS)):
        listings += 1
        told = told or steps is not None
        counts.update({x["r"] for x in json.loads(steps or "[]") if history.shown(x)})
    how = rulebook.explain(values)
    built = s.scalar(select(BuildRun.finished_at).where(BuildRun.status == "ok").order_by(BuildRun.id.desc()).limit(1))
    return {
        "listings": listings, "built": built, "settings": _settings(values),
        "counted": told,  # False: the guide was built before listings kept their steps
        "groups": [{
            "id": g.id, "name": g.name, "about": g.about,
            "rules": [{
                "id": r, "name": history.RULES[r].name, "about": history.RULES[r].about,
                "setting": history.setting(r), "on": rulebook.is_on(r, values), "switch": rulebook.switch(r),
                "count": None if r in EVERY else counts[r], **how[r],
            } for r in g.rules],
        } for g in rulebook.GROUPS],
    }


def _settings(values: dict) -> dict[str, Any]:
    """What the page edits: the rules switched off, the limits and choices, and the lists as text."""
    return {"rules_off": values.get("rules_off") or [], **{k: values[k] for k in (*rulebook.NUMBERS, *rulebook.CHOICES)},
            **rulebook.texts(values)}


class RulesBody(BaseModel):
    rules_off: list[str] | None = None
    tba_minutes: float | None = None
    live_early_minutes: float | None = None
    game_hours: float | None = None
    long_game_hours: float | None = None
    aired_earlier_hours: float | None = None
    simulcast_minutes: float | None = None
    new_film_years: float | None = None
    event_note_source: str | None = None
    taped_shows: str | None = None
    sponsors_to_drop: str | None = None
    known_shows: str | None = None
    league_names: str | None = None
    added_leagues: str | None = None
    own_team_names: str | None = None


@router.put("")
def save(body: RulesBody, s: Session = Depends(get_session)):
    """Save changes from the page and rebuild the guide with them."""
    before = settings_store.get_all(s)
    changed = _changed(body, before)
    if changed:
        settings_store.set_many(s, changed)
        s.commit()
        scheduler.request_build(delay=2)
    return _settings({**before, **changed})


@router.post("/try")
def try_out(body: RulesBody, s: Session = Depends(get_session)):
    """What the page's changes would do to the guide, without saving them. Takes some seconds."""
    before = settings_store.get_all(s)
    changed = _changed(body, before)
    s.rollback()  # the runs read for themselves
    try:
        return trial.run(before, {**before, **changed})
    except trial.Busy as exc:
        raise HTTPException(409, str(exc)) from exc


def _changed(body: RulesBody, before: dict) -> dict[str, Any]:
    """The settings the page's changes change. HTTPException for one that can't be used."""
    given = body.model_dump(exclude_none=True)
    try:
        for key, now in rulebook.texts(before).items():
            text = given.pop(key, now)
            if text != now:
                setting, value = rulebook.from_text(key, text)
                given[setting] = value
        values = rulebook.check(given)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {k: v for k, v in values.items() if before.get(k) != v}


@router.get("/leagues")
def leagues(s: Session = Depends(get_session)):
    """The last build's leagues, as League names takes them, and the titles of games with none:
    what the Rules page offers beside its lists. Most listings first."""
    names: Counter = Counter()
    without: Counter = Counter()
    title = func.json_extract(OutputProgramme.data, "$._out.title")
    for steps, shown in s.execute(select(STEPS, title).where(STEPS.contains('"read_game"', autoescape=True))):
        x = next((x.get("x") or {} for x in json.loads(steps) if x["r"] == "read_game"), {})
        if x.get("name"):
            names[x["name"]] += 1
        elif x.get("home") and not x.get("league"):
            without[shown or "To Be Announced"] += 1
    return {k: [{"name": n, "count": c} for n, c in sorted(found.items(), key=lambda x: (-x[1], x[0].lower()))]
            for k, found in (("names", names), ("without", without))}


@router.get("/{rule}/listings")
def listings(rule: str, s: Session = Depends(get_session)):
    """The last build's listings the rule applied to, by title, most airings first."""
    if rule not in history.RULES or rule in EVERY:
        raise HTTPException(404, "No listings for this rule")
    titles: dict[str, dict] = {}
    for p, channel in s.execute(
        select(OutputProgramme, OutputChannel.name).join(OutputChannel, OutputChannel.id == OutputProgramme.channel_id)
        .where(STEPS.contains(f'"{rule}"', autoescape=True))  # the likely ones; checked below
        .order_by(OutputProgramme.start, OutputChannel.number, OutputChannel.name)
    ):
        if not any(x["r"] == rule and history.shown(x) for x in p.data.get("_steps") or []):
            continue
        out = p.data.get("_out") or p.data
        t = titles.setdefault(out.get("title") or "To Be Announced", {"count": 0, "airings": []})
        t["count"] += 1
        if len(t["airings"]) < AIRINGS:
            t["airings"].append({"id": p.id, "channel": channel, "start": p.start, "sub_title": out.get("sub_title")})
    return {"titles": [{"title": k, **v} for k, v in sorted(titles.items(), key=lambda x: (-x[1]["count"], x[0].lower()))]}
