"""Whether an address leads to this app, for "This app's address, as Dispatcharr sees it".

Only Dispatcharr can say for sure what it can reach, but this container sits in much the same place
(the same Docker network or host), so an address that doesn't lead back here from here is almost
always wrong there too. INSTANCE tells this running app from another copy of it.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx

INSTANCE = uuid.uuid4().hex
DEFAULT_ADDRESS = "http://epg-alligator:8080"  # the container name and port in the example compose file
TIMEOUT = 4
LOOPBACK = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_loopback(url: str) -> bool:
    host = host_of(url)
    return host in LOOPBACK or host.startswith("127.") or host.endswith(".localhost")


def problem(url: str) -> str | None:
    """Why Dispatcharr likely can't use this address, or None if it leads here."""
    base = url.strip().rstrip("/")
    if not base.lower().startswith(("http://", "https://")) or not host_of(base):
        return "The address must start with http:// or https://"
    if is_loopback(base):
        return (f"To Dispatcharr, {host_of(base)} is its own container, not this app. "
                "Use this app's container name or your server's IP address.")
    try:
        r = httpx.get(f"{base}/api/health", timeout=TIMEOUT, follow_redirects=True)
        found = r.json().get("instance") if r.status_code == 200 else None
    except httpx.TimeoutException:
        return f"Nothing answered at {base}."
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
        return f"Couldn't connect to {base}."
    except (ValueError, AttributeError):  # not JSON, or not an object
        found = None
    return None if found == INSTANCE else f"Something other than this app answered at {base}."


def candidates(origin: str, dispatcharr_url: str) -> list[str]:
    """Addresses to try, best first: the browser's, the same port where Dispatcharr is (one server
    runs both), and the container name in the example compose file."""
    out = [origin.strip().rstrip("/")] if origin.strip() else []
    host = host_of(dispatcharr_url)
    try:
        port = urlsplit(origin).port
    except ValueError:
        port = None
    if host and port:
        out.append(f"http://{f'[{host}]' if ':' in host else host}:{port}")
    out.append(DEFAULT_ADDRESS)
    return list(dict.fromkeys(out))


def suggest(origin: str, dispatcharr_url: str) -> str | None:
    """The first address that leads here, or None."""
    urls = candidates(origin, dispatcharr_url)
    with ThreadPoolExecutor(len(urls)) as pool:
        problems = list(pool.map(problem, urls))
    return next((u for u, p in zip(urls, problems) if p is None), None)
