"""The Rules page: every rule that can change a listing, how it decides, and what it did in the
last build (from the steps kept with each listing, history.py)."""

from __future__ import annotations

import json
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import auth, history, rulebook, settings_store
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
        "listings": listings, "built": built,
        "counted": told,  # False: the guide was built before listings kept their steps
        "groups": [{
            "id": g.id, "name": g.name, "about": g.about,
            "rules": [{
                "id": r, "name": history.RULES[r].name, "about": history.RULES[r].about,
                "setting": history.setting(r), "on": rulebook.is_on(r, values),
                "count": None if r in EVERY else counts[r], **how[r],
            } for r in g.rules],
        } for g in rulebook.GROUPS],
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
