"""What every request passes before the app reads it: who sent it, from which site, and how big it is.

The API's own login check (auth.require_user) runs only after a request's body has been read, so
an upload from anyone used to be stored first. Here a request that changes something is refused
before its body is read. The dependency stays, and still guards everything that only reads.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import auth

MB = 1 << 20
UPLOAD_LIMIT = 1024 * MB  # a guide file
IMPORT_LIMIT = 200 * MB  # a setup file, with uploaded logos in it
BODY_LIMIT = 20 * MB  # anything else
OPEN = {"/api/auth/login": 64 << 10, "/api/auth/logout": 64 << 10}  # need no login, and how big they may be
SAFE = {"GET", "HEAD", "OPTIONS"}
OURS = "x-epg-alligator"
# Which other sites may show the app in a frame, e.g. "https://dash.example.com" for a dashboard.
FRAMES = " ".join(["'self'", *os.environ.get("EPGAGG_FRAME_ANCESTORS", "").replace(";", " ").replace(",", " ").split()])


def limit(path: str) -> int:
    if path in OPEN:
        return OPEN[path]
    if path == "/api/sources/upload":
        return UPLOAD_LIMIT
    return IMPORT_LIMIT if path.startswith("/api/backup/") else BODY_LIMIT


def from_other_site(headers: Headers) -> str | None:
    """The other website a browser sent this for, if one did. Programs send no such headers."""
    # This app's own pages say so (api.ts). Another site's can't: a browser asks first (CORS) before
    # sending a header of a page's own making, and this app never agrees. Works behind any proxy.
    if headers.get(OURS):
        return None
    origin, site = headers.get("origin"), headers.get("sec-fetch-site")
    if site:  # the browser's own word (over https, and for localhost)
        return None if site in ("same-origin", "none") else origin or "another site"
    if not origin:
        return None
    try:
        theirs = urlsplit(origin)
        name, full = (theirs.hostname or "").lower(), theirs.netloc.lower()
    except ValueError:
        return origin
    # A page can't set X-Forwarded-Host on a request to another site without asking first.
    for host in (headers.get("host"), (headers.get("x-forwarded-host") or "").split(",")[0].strip()):
        host = (host or "").lower()
        if host and name and host in (name, full, f"{name}:80", f"{name}:443"):  # some proxies drop the port
            return None
    return origin


def _size(n: int) -> str:
    return f"{n // MB} MB" if n >= MB else f"{n >> 10} KB"


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_safely(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h.setdefault("X-Content-Type-Options", "nosniff")
                h.setdefault("Referrer-Policy", "same-origin")
                h.setdefault("Content-Security-Policy", f"frame-ancestors {FRAMES}")
            await send(message)

        async def refuse(status: int, why: str):
            await JSONResponse({"detail": why}, status, headers={"Connection": "close"})(scope, receive, send_safely)

        path = scope["path"]
        if scope["method"] in SAFE or not path.startswith("/api/"):
            return await self.app(scope, receive, send_safely)
        headers = Headers(scope=scope)
        if other := from_other_site(headers):
            return await refuse(403, f"This request came from another site ({other}), so it was refused. If "
                                     "it's the app's own page, reload it")
        if path not in OPEN and not await run_in_threadpool(auth.allowed, Request(scope)):
            return await refuse(401, "Login required")
        most, got = limit(path), 0
        too_big = f"That's too big: the most this takes is {_size(most)}"
        length = headers.get("content-length") or ""
        if length.isdigit() and int(length) > most:
            return await refuse(413, too_big)

        async def counted():
            nonlocal got
            message = await receive()
            got += len(message.get("body") or b"")
            if got > most:  # sent without saying how big it is
                raise HTTPException(413, too_big)
            return message

        await self.app(scope, counted, send_safely)
