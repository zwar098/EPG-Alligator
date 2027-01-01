"""Settings › Backup and the first-run restore: export, preview, import, and the backups folder."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import auth, backup, scheduler, settings_store, updates
from ..db import get_session, session_scope
from ..dispatcharr.sync import sync_channels
from ..sources.ingest import cached_path
from .system import check_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/backup", dependencies=[Depends(auth.require_user)])


@router.get("/export")
def export(secrets: bool = False, s: Session = Depends(get_session)):
    if secrets and not settings_store.get(s, "auth_enabled"):
        raise HTTPException(403, "Anyone who can open the app could download your passwords and keys. Turn on a login "
                                 "in Settings › Login first, or export without them.")
    data = backup.export(s, include_secrets=secrets, hide_in_addresses=not secrets)
    name = backup.file_name("setup-with-secrets" if secrets else "setup")
    return Response(json.dumps(data, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


class ImportBody(BaseModel):
    data: dict[str, Any]
    mode: str = "replace"
    finish_setup: bool = False  # the first-run restore: setup is complete once imported


def _dispatcharr_note(s: Session, data: dict[str, Any], first_run: bool) -> dict[str, Any]:
    values = backup.connection(s, data, first_run)
    # The address and account to offer in the first-run form when the file can't connect by itself.
    return {"reachable": backup.can_reach_dispatcharr(values), "url": values.get("dispatcharr_url") or "",
            "auth_mode": values.get("dispatcharr_auth_mode") or "api_key", "username": values.get("dispatcharr_username") or ""}


@router.post("/preview")
def preview(body: ImportBody, s: Session = Depends(get_session)):
    """What importing the file would do: the whole import, rolled back. Channels Dispatcharr hasn't
    told this app about yet show as unmatched; the import syncs with Dispatcharr first."""
    try:
        backup.read(body.data)
        dispatcharr = _dispatcharr_note(s, body.data, body.finish_setup)
        result = backup.apply(s, body.data, body.mode, check_settings, body.finish_setup)
    except backup.ImportProblem as exc:
        s.rollback()
        raise HTTPException(400, str(exc)) from exc
    s.rollback()
    result.pop("removed_source_ids", None)
    return {**result, "dispatcharr": dispatcharr, "secrets_included": bool(body.data.get("secrets_included")),
            "exported_at": body.data.get("exported_at"), "from_version": body.data.get("version")}


@router.post("/import")
def do_import(body: ImportBody, s: Session = Depends(get_session)):
    try:
        backup.read(body.data)
    except backup.ImportProblem as exc:
        raise HTTPException(400, str(exc)) from exc
    safety = backup.save(s, "before-import")
    s.rollback()  # nothing written; start the import's own transaction afresh

    # Channels the file names that this app hasn't seen yet: ask Dispatcharr (with the connection
    # the file brings) before matching them.
    values = backup.connection(s, body.data, body.finish_setup)
    synced = None
    if body.data.get("channels") and backup.can_reach_dispatcharr(values):
        try:
            synced = sync_channels(values)
        except Exception as exc:  # noqa: BLE001 - an unreachable Dispatcharr leaves channels unmatched
            log.warning("Import: couldn't sync channels from Dispatcharr: %s", exc)
            synced = {"error": str(exc)}

    try:
        result = backup.apply(s, body.data, body.mode, check_settings, body.finish_setup)
    except backup.ImportProblem as exc:
        s.rollback()
        raise HTTPException(400, str(exc)) from exc
    if body.finish_setup:
        settings_store.set_many(s, {"setup_complete": True})
    s.commit()
    for sid in result.pop("removed_source_ids", []):
        cached_path(sid).unlink(missing_ok=True)
    log.info("Imported a setup (%s): %s", body.mode, {k: v for k, v in result.items() if k != "warnings"})

    scheduler.reschedule()
    with session_scope() as s2:
        complete = bool(settings_store.get(s2, "setup_complete"))
    if complete:  # download new or changed sources, then build with the imported setup
        scheduler.run_now(scheduler.job_refresh_all, job_id="refresh-all")
        scheduler.request_build(delay=30)
    return {**result, "safety_copy": safety, "synced": synced}


@router.get("/files")
def list_files():
    return backup.files()


@router.get("/files/{name}")
def get_file(name: str):
    path = backup.path_of(name)
    if path is None or updates.NAME.match(name):  # those hold passwords and keys
        raise HTTPException(404, "No such backup")
    media_type = "application/json" if path.suffix == ".json" else "application/octet-stream"
    return FileResponse(path, media_type=media_type, filename=name)


@router.delete("/files/{name}")
def delete_file(name: str):
    """Delete a database copy from before an update. The setup's backups go by how many to keep."""
    path = backup.path_of(name)
    if path is None or not updates.NAME.match(name):
        raise HTTPException(404, "No such copy")
    path.unlink(missing_ok=True)
    log.info("Deleted the database copy %s", name)
    return backup.files()
