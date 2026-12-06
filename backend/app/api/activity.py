"""What the app is doing right now, for the activity indicator."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, progress, scheduler
from ..db import get_session
from ..models import BuildRun

router = APIRouter(prefix="/api/activity", dependencies=[Depends(auth.require_user)])


@router.get("")
def activity(s: Session = Depends(get_session)):
    # The guide comes from the last build that finished: one a restart stopped doesn't count.
    last = s.scalars(select(BuildRun).where(BuildRun.status.not_in(("running", "stopped")))
                     .order_by(BuildRun.id.desc()).limit(1)).first()
    return {
        "now": time.time(),
        **progress.snapshot(),
        "pending": scheduler.pending(),
        "next_build_at": scheduler.next_run_at("build-interval"),
        "last_build": last and {
            "id": last.id, "status": last.status, "finished_at": last.finished_at, "channels": last.channels,
            "programmes": last.programmes, "message": last.message, "warnings": len(last.warnings or []),
        },
    }


class RunNowBody(BaseModel):
    id: str


@router.post("/run-now")
def run_now(body: RunNowBody):
    if not scheduler.start_pending_now(body.id):
        raise HTTPException(404, "Nothing queued under that name")
    return {"ok": True}
