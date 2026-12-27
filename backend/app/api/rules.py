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

from .. import auth, fixes, history, rulebook, scheduler, settings_store, trial
from ..db import get_session
from ..formatting import lists
from ..formatting.formats import normalize_formats
from ..models import BuildRun, OutputChannel, OutputProgramme

router = APIRouter(prefix="/api/rules", dependencies=[Depends(auth.require_user)])

EVERY = {"merged", "sorted"}  # steps every listing has, so they aren't stored
AIRINGS = 25  # shown per title
STEPS = func.json_extract(OutputProgramme.data, "$._steps")  # just the steps, not whole listings
# Read together: getting at anything in 10,000 listings takes the better part of a second.
TITLES = select(OutputProgramme.id, func.json_extract(OutputProgramme.data, "$.title"), STEPS)


@router.get("")
def rules(s: Session = Depends(get_session)):
    values = settings_store.get_all(s)
    counts: Counter = Counter()
    told, titles = False, {}
    for pid, title, steps in s.execute(TITLES):
        told = told or steps is not None
        steps = json.loads(steps or "[]")
        titles[pid] = fixes.title_of({"title": title}, steps)
        counts.update({x["r"] for x in steps if history.shown(x)})
    listings = len(titles)
    fixed = _count(s, values.get("fixes") or [], titles)
    how = rulebook.explain(values)
    built = s.scalar(select(BuildRun.finished_at).where(BuildRun.status == "ok").order_by(BuildRun.id.desc()).limit(1))
    return {
        "listings": listings, "built": built, "settings": _settings(values),
        "counted": told,  # False: the guide was built before listings kept their steps
        "fixes": [{**f, "key": k, "count": fixed[k]} for f in values.get("fixes") or [] for k in [fixes.key(f)]],
        "types": _types(values),
        "groups": [{
            "id": g.id, "name": g.name, "about": g.about,
            "rules": [{
                "id": r, "name": history.RULES[r].name, "about": history.RULES[r].about,
                "setting": history.setting(r), "on": rulebook.is_on(r, values), "switch": rulebook.switch(r),
                "count": None if r in EVERY else counts[r], **how[r],
            } for r in g.rules],
        } for g in rulebook.GROUPS],
    }


def _types(values: dict) -> list[dict]:
    """The content types a fix can pick, by the user's names for them."""
    names = {t["id"]: t["name"] for t in normalize_formats(values.get("formats"))["types"]}
    return [{"id": t, "name": names[t]} for t in fixes.TYPES if t in names]


def _count(s: Session, saved: list[dict], titles: dict[int, str]) -> Counter:
    """How many of the guide's listings each fix is for, by its key. `titles`: every listing's, as
    its sources give it."""
    out: Counter = Counter()
    if not saved:
        return out
    found, channels = fixes.Fixes(saved), {c.id: c for c in s.scalars(select(OutputChannel))}
    likely = [pid for pid, t in titles.items() if fixes.title_key(t) in found.by_title]
    for at in range(0, len(likely), 500):
        for p in s.scalars(select(OutputProgramme).where(OutputProgramme.id.in_(likely[at:at + 500]))):
            if ch := channels.get(p.channel_id):
                out.update(fixes.key(f) for f in found.matching(ch, p.data, p.data.get("_steps")))
    return out


def _settings(values: dict) -> dict[str, Any]:
    """What the page edits: the rules switched off, the limits and choices, the leagues, and the lists as text."""
    return {"rules_off": values.get("rules_off") or [], **{k: values[k] for k in (*rulebook.NUMBERS, *rulebook.CHOICES)},
            **rulebook.texts(values), "league_names": lists.league_rows(values.get("league_names")), "remove_fixes": []}


class RulesBody(BaseModel):
    add_fix: dict | None = None  # one more, from a listing in the Guide
    remove_fixes: list[str] | None = None  # their keys: not the whole list, which may be newer than the page's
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
    league_names: list[dict] | None = None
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
        add, remove = given.pop("add_fix", None), set(given.pop("remove_fixes", []))
        if add or remove:
            kept = [f for f in before.get("fixes") or [] if fixes.key(f) not in remove]
            given["fixes"] = fixes.with_added(kept, fixes.check([add], rulebook.OFF)[0]) if add else kept
        values = rulebook.check(given)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    before = {**before, "league_names": lists.league_rows(before.get("league_names"))}  # text in 0.4.0
    return {k: v for k, v in values.items() if before.get(k) != v}


class LeaguesBody(BaseModel):
    rows: list[dict]
    added_leagues: str | None = None  # the page's, maybe not saved yet


@router.post("/leagues/shows")
def league_shows(body: LeaguesBody, s: Session = Depends(get_session)):
    """What the page's league names make {league_name} and {league_title} show, as they're typed."""
    try:
        rulebook.check({"league_names": body.rows})
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    values = settings_store.get_all(s)
    added = values.get("added_leagues") if body.added_leagues is None else body.added_leagues
    return lists.league_shows(body.rows, values.get("sport_naming") or "viewer", added)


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


@router.get("/fix/{programme_id}")
def fix_for(programme_id: int, s: Session = Depends(get_session)):
    """What a listing's fix window offers: the show it's for, the types and rules to pick from,
    and how many listings each choice of "applies to" has."""
    p = s.get(OutputProgramme, programme_id)
    ch = s.get(OutputChannel, p.channel_id) if p else None
    if p is None or ch is None:
        raise HTTPException(404, "This listing is gone: the guide was rebuilt. Open it again from the Guide.")
    values = settings_store.get_all(s)
    steps = p.data.get("_steps") or []
    title, teams, channel = fixes.title_of(p.data, steps), fixes.teams_of(p.data), fixes.channel_of(ch)
    scopes = [{"title": title, "teams": t, "channel": c} for t in ([teams, None] if teams else [None]) for c in (None, channel)]
    titles = {pid: fixes.title_of({"title": t}, json.loads(x or "[]")) for pid, t, x in s.execute(TITLES)}
    counts = _count(s, [{**x, "type": "other"} for x in scopes], titles)
    read = next((x.get("x") or {} for x in steps if x["r"] == "read_game"), {})
    done = {x["r"]: history.RULES[x["r"]].name for x in steps if x["r"] in rulebook.OFF and history.shown(x)}
    return {
        "title": title, "teams": teams, "channel": channel,
        "counts": [{"teams": bool(x["teams"]), "channel": bool(x["channel"]), "count": counts[fixes.key({**x, "type": "other"})]}
                   for x in scopes],
        "types": _types(values), "type": (p.data.get("_out") or {}).get("_type"),
        "rules": [{"id": r, "name": name} for r, name in done.items()],
        "names": {"league": read.get("name"), "teams": [t for t in (read.get("away"), read.get("home")) if t] or teams or []},
        "fixes": [{**f, "key": fixes.key(f)} for f in fixes.Fixes(values.get("fixes")).matching(ch, p.data, steps)],
    }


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
