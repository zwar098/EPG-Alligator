"""Plain words for technical errors the app can explain."""

from __future__ import annotations

import errno
import gzip
import os
import zlib

import httpx

from .redact import hide

DISK_FULL = "The disk is full: free some space where this app keeps its data (/config), then try again"


def disk_full(exc: BaseException) -> bool:
    if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return True
    return "database or disk is full" in str(exc)  # SQLite's words


def damaged(exc: BaseException) -> bool:
    """A download that broke off, or arrived with its compressed data broken."""
    return isinstance(exc, (EOFError, zlib.error, gzip.BadGzipFile, httpx.RemoteProtocolError, httpx.ReadError))


def describe(exc: BaseException) -> str:
    """A short, readable reason for the UI."""
    if disk_full(exc):
        return DISK_FULL
    if isinstance(exc, httpx.HTTPStatusError):
        r = exc.response
        return f"The server answered HTTP {r.status_code} {r.reason_phrase}".strip()
    if isinstance(exc, httpx.TimeoutException):
        return "The download timed out: the server stopped answering"
    if isinstance(exc, httpx.ConnectError):
        said = str(exc)
        if "getaddrinfo" in said or "Name or service" in said or "name resolution" in said or "No address" in said:
            return "Couldn't find the server: check the address"
        if "refused" in said:
            return "Couldn't connect: the server refused the connection"
        return f"Couldn't connect: {said}"
    if isinstance(exc, EOFError):  # gzip: the compressed file stops partway
        return "The download was cut off (the compressed file is incomplete)."
    if isinstance(exc, (zlib.error, gzip.BadGzipFile)):
        return "The compressed file is damaged and can't be opened."
    if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError)):
        return "The download was cut off: the server closed the connection early."
    if isinstance(exc, PermissionError):
        me = f"{os.geteuid()}:{os.getegid()}" if hasattr(os, "geteuid") and os.geteuid() else ""
        who = f". The app runs as user {me} (PUID and PGID), which has to be allowed to read it" if me else ""
        return (f"No permission to use {exc.filename}" if exc.filename else "No permission to use a file") + who
    if isinstance(exc, (ValueError, FileNotFoundError)):
        return str(exc)
    return hide(f"{type(exc).__name__}: {exc}")
