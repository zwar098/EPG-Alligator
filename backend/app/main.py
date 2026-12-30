"""FastAPI application: API, XMLTV output and the built web UI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response

from . import config, db, logos, pipeline, redact, scheduler
from .api import activity, backup, channels, espn, formats, guide, rules, sources, system, tmdb
from .guard import Guard

logging.basicConfig(
    level=config.env("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
redact.protect_logs()
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.ensure_dirs()
    db.init_engine()
    pipeline.mark_stopped()  # builds a restart cut short
    if config.env("DISABLE_SCHEDULER") != "1":
        scheduler.start()
    for name in config.OLD_NAMES_USED:
        log.info("EPGAGG_%s is now EPGALLIGATOR_%s. The old name still works", name, name)
    yield
    scheduler.shutdown()


app = FastAPI(title="EPG Alligator", version=config.APP_VERSION, lifespan=lifespan)
app.add_middleware(Guard)
for r in (system.router, sources.router, channels.router, guide.router, formats.router, activity.router, tmdb.router, espn.router, rules.router,
          backup.router):
    app.include_router(r)


# ------------------------------------------------------------------ XMLTV output (no login: Dispatcharr reads it)


def _output(name: str, media_type: str) -> FileResponse:
    path = config.OUTPUT_DIR / name
    if not path.exists():
        raise HTTPException(404, "The guide has not been built yet")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-cache"})


@app.api_route("/epg.xml", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/output/epg.xml", methods=["GET", "HEAD"], include_in_schema=False)
def epg_xml():
    return _output("epg.xml", "application/xml")


@app.api_route("/epg.xml.gz", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/output/epg.xml.gz", methods=["GET", "HEAD"], include_in_schema=False)
def epg_xml_gz():
    return _output("epg.xml.gz", "application/gzip")


@app.api_route("/logos/{name}", methods=["GET", "HEAD"], include_in_schema=False)
def logo_file(name: str):
    """A logo uploaded on the Channels page; the guide links it, so no login, like epg.xml."""
    path = logos.upload_path(name)
    if path is None:
        raise HTTPException(404, "No such logo")
    return FileResponse(path, media_type=logos.MEDIA_TYPES[path.suffix],
                        headers={"Cache-Control": "public, max-age=86400", **logos.IMAGE_HEADERS})


# ------------------------------------------------------------------ web UI (single-page app)


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found")
    static = config.STATIC_DIR.resolve()
    target = (static / path).resolve()
    if path and target.is_file() and static in target.parents:
        return FileResponse(target)
    index = static / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return Response("Web UI not built. Run the frontend build or use the Docker image.", media_type="text/plain")
