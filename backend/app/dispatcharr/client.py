"""Small Dispatcharr REST client.

Auth: an API key (sent as X-API-Key) or a username/password exchanged for a JWT at
/api/accounts/token/.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

CHANNELS = "/api/channels/channels/"
# Logins are kept between clients: Dispatcharr allows only a few a minute, and every action here
# makes a client of its own. (address, username, hash of the password) -> token.
_tokens: dict[tuple[str, str, str], str] = {}
_login_lock = threading.Lock()


class DispatcharrError(Exception):
    pass


def _unreachable(base: str, exc: Exception) -> str:
    """What to say when nothing answered: what's wrong and what to try."""
    host, said = (urlsplit(base).hostname or "").lower(), str(exc)
    start = f"Could not reach Dispatcharr at {base}: "
    if host == "localhost" or host == "::1" or host.startswith("127."):
        return start + (f"in Docker, {host} is this app's own container. "
                        "Use Dispatcharr's container name or your server's IP address")
    if isinstance(exc, httpx.TimeoutException):
        return start + "it didn't answer in time"
    if re.search(r"getaddrinfo|not known|No address|name resolution|Errno -[235]\b", said, re.I):
        return start + f"no machine named {host} was found. Check the name, or use your server's IP address"
    if re.search(r"refused|Errno 111", said, re.I):
        return start + "nothing is running at that address and port"
    return start + (said or type(exc).__name__)


def _not_dispatcharr(base: str) -> str:
    parts = urlsplit(base)
    if parts.path.strip("/"):
        return f"{base} isn't Dispatcharr's address. Leave out the page: {parts.scheme}://{parts.netloc}"
    return f"Something answered at {base}, but it isn't Dispatcharr. Check the address and port"


_STARTING = "Dispatcharr isn't ready ({}). It may still be starting up. Try again in a minute"


def _reason(r: httpx.Response) -> str:
    """What a refusal says, without a web page's code."""
    if "json" in r.headers.get("content-type", ""):
        return f": {r.text[:300]}"
    return ""


class DispatcharrClient:
    def __init__(self, url: str, auth_mode: str = "api_key", api_key: str = "", username: str = "",
                 password: str = "", timeout: float = 30):
        if not url:
            raise DispatcharrError("Dispatcharr URL is not set")
        self.base = url.strip().rstrip("/")
        try:
            parts = urlsplit(self.base)
            ok = parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
            _ = parts.port  # raises for one that isn't a number
        except ValueError:
            ok = False
        if not ok:
            raise DispatcharrError("The Dispatcharr URL must be a full address, such as http://dispatcharr:9191")
        self.auth_mode = auth_mode
        self.api_key = api_key.strip()  # copied with a space or line break around it
        self.username = username.strip()
        self.password = password
        self._http = httpx.Client(timeout=timeout, follow_redirects=True)

    @classmethod
    def from_settings(cls, values: dict[str, Any]) -> "DispatcharrClient":
        return cls(
            values.get("dispatcharr_url") or "",
            values.get("dispatcharr_auth_mode") or "api_key",
            values.get("dispatcharr_api_key") or "",
            values.get("dispatcharr_username") or "",
            values.get("dispatcharr_password") or "",
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------ plumbing

    def _login(self) -> str:
        r = self._http.post(f"{self.base}/api/accounts/token/",
                            json={"username": self.username, "password": self.password})
        if r.status_code == 429:
            raise DispatcharrError("Dispatcharr allows only a few logins a minute. Wait a minute, then try again")
        if 400 <= r.status_code < 500 and "json" not in r.headers.get("content-type", ""):  # a web page's refusal
            raise DispatcharrError(_not_dispatcharr(self.base))
        if r.status_code in (400, 401, 403):
            raise DispatcharrError("Dispatcharr didn't accept the username and password")
        if r.status_code in (404, 405):
            raise DispatcharrError(_not_dispatcharr(self.base))
        if r.status_code in (502, 503, 504):
            raise DispatcharrError(_STARTING.format(r.status_code))
        if r.status_code != 200:
            raise DispatcharrError(f"Dispatcharr couldn't log in ({r.status_code}){_reason(r)}")
        try:
            token = r.json().get("access")
        except (ValueError, AttributeError):
            raise DispatcharrError(_not_dispatcharr(self.base)) from None
        if not token:
            raise DispatcharrError("Login response had no access token")
        return token

    def _headers(self, refused: str | None = None) -> dict[str, str]:
        """The login to send. `refused`: a token Dispatcharr just turned down, not to be used again."""
        if self.auth_mode == "password":
            if not self.username or not self.password:
                raise DispatcharrError("Dispatcharr's username and password aren't both set")
            who = (self.base, self.username, hashlib.sha256(self.password.encode()).hexdigest())
            with _login_lock:  # one login, however many ask at once
                token = _tokens.get(who)
                if not token or token == refused:
                    _tokens.pop(who, None)
                    token = _tokens[who] = self._login()
            return {"Authorization": f"Bearer {token}"}
        if not self.api_key:
            raise DispatcharrError("Dispatcharr API key is not set")
        if not re.fullmatch(r"[!-~]+", self.api_key):  # never shown: it's a secret
            raise DispatcharrError("The Dispatcharr API key has a space or other character that can't be in one. Copy it again")
        return {"X-API-Key": self.api_key}

    def _send(self, method: str, path: str, **kw) -> httpx.Response:
        """The answer to a request, logging in again if the kept login has run out."""
        url = f"{self.base}{path}"
        try:
            headers = self._headers()
            r = self._http.request(method, url, headers=headers, **kw)
            if r.status_code == 401 and self.auth_mode == "password":
                headers = self._headers(refused=headers["Authorization"].removeprefix("Bearer "))
                r = self._http.request(method, url, headers=headers, **kw)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise DispatcharrError(_unreachable(self.base, exc)) from exc
        return r

    def request(self, method: str, path: str, **kw) -> Any:
        r = self._send(method, path, **kw)
        if r.status_code in (401, 403):
            raise DispatcharrError(f"Dispatcharr refused the request ({r.status_code}); check the credentials")
        if r.status_code in (502, 503, 504):  # its web server is up, the rest of it isn't
            raise DispatcharrError(_STARTING.format(r.status_code))
        if r.status_code >= 400:
            if r.status_code == 404 and path == CHANNELS:  # every Dispatcharr has these
                raise DispatcharrError(_not_dispatcharr(self.base))
            raise DispatcharrError(f"Dispatcharr {method} {path} failed ({r.status_code}){_reason(r)}")
        if not r.content:
            return None
        try:
            return r.json()
        except ValueError:  # a web page
            raise DispatcharrError(_not_dispatcharr(self.base)) from None

    @staticmethod
    def _items(payload: Any) -> list[dict]:
        if isinstance(payload, dict) and "results" in payload:
            return payload["results"]
        return payload or []

    # ------------------------------------------------------------ channels

    def test(self) -> dict:
        channels = self.list_channels()
        return {"ok": True, "channels": len(channels)}

    def list_channels(self) -> list[dict]:
        return self._items(self.request("GET", CHANNELS))

    def logo_image(self, logo_id: int) -> tuple[bytes, str]:
        """A channel logo as Dispatcharr serves it (its cached copy): the image and its media type."""
        r = self._send("GET", f"/api/channels/logos/{logo_id}/cache/")
        if r.status_code >= 400:
            raise DispatcharrError(f"Dispatcharr has no image for logo {logo_id} ({r.status_code})")
        return r.content, r.headers.get("content-type", "application/octet-stream")

    def list_groups(self) -> dict[int, str]:
        return {g["id"]: g.get("name", "") for g in self._items(self.request("GET", "/api/channels/groups/"))}

    def list_profiles(self) -> list[dict]:
        """Channel profiles: {"id", "name", "channels": [ids of the channels enabled in it]}."""
        return self._items(self.request("GET", "/api/channels/profiles/"))

    def batch_set_epg(self, associations: list[dict]) -> Any:
        return self.request("POST", "/api/channels/channels/batch-set-epg/", json={"associations": associations})

    # ------------------------------------------------------------ EPG sources

    def list_epg_sources(self) -> list[dict]:
        return self._items(self.request("GET", "/api/epg/sources/"))

    def get_epg_source(self, source_id: int) -> dict:
        return self.request("GET", f"/api/epg/sources/{source_id}/")

    def create_epg_source(self, name: str, url: str) -> dict:
        return self.request("POST", "/api/epg/sources/", json={
            "name": name, "source_type": "xmltv", "url": url, "is_active": True, "refresh_interval": 0,
        })

    def update_epg_source(self, source_id: int, fields: dict) -> dict:
        return self.request("PATCH", f"/api/epg/sources/{source_id}/", json=fields)

    def refresh_epg_source(self, source_id: int) -> None:
        self.request("POST", "/api/epg/import/", json={"id": source_id, "force": True})

    def wait_for_epg_source(self, source_id: int, previous_updated: str | None, timeout: float = 600) -> dict:
        """Poll until Dispatcharr finishes importing the source."""
        deadline = time.time() + timeout
        time.sleep(3)
        src: dict = {}
        while time.time() < deadline:
            src = self.get_epg_source(source_id)
            status = src.get("status")
            if status == "error":
                raise DispatcharrError(f"Dispatcharr failed to import the guide: {src.get('last_message')}")
            if status in ("success", "idle") and src.get("updated_at") != previous_updated:
                return src
            time.sleep(5)
        raise DispatcharrError("Timed out waiting for Dispatcharr to import the guide")

    def list_epg_data(self) -> list[dict]:
        return self._items(self.request("GET", "/api/epg/epgdata/"))
