"""Small Dispatcharr REST client.

Auth: an API key (sent as X-API-Key) or a username/password exchanged for a JWT at
/api/accounts/token/.
"""

from __future__ import annotations

import time
from typing import Any

import httpx


class DispatcharrError(Exception):
    pass


class DispatcharrClient:
    def __init__(self, url: str, auth_mode: str = "api_key", api_key: str = "", username: str = "",
                 password: str = "", timeout: float = 30):
        if not url:
            raise DispatcharrError("Dispatcharr URL is not set")
        self.base = url.rstrip("/")
        self.auth_mode = auth_mode
        self.api_key = api_key
        self.username = username
        self.password = password
        self._token: str | None = None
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
        if r.status_code != 200:
            raise DispatcharrError(f"Login failed ({r.status_code}): check the username and password")
        token = r.json().get("access")
        if not token:
            raise DispatcharrError("Login response had no access token")
        return token

    def _headers(self) -> dict[str, str]:
        if self.auth_mode == "password":
            if not self._token:
                self._token = self._login()
            return {"Authorization": f"Bearer {self._token}"}
        if not self.api_key:
            raise DispatcharrError("Dispatcharr API key is not set")
        return {"X-API-Key": self.api_key}

    def request(self, method: str, path: str, **kw) -> Any:
        url = f"{self.base}{path}"
        try:
            r = self._http.request(method, url, headers=self._headers(), **kw)
            if r.status_code == 401 and self.auth_mode == "password":
                self._token = None
                r = self._http.request(method, url, headers=self._headers(), **kw)
        except httpx.HTTPError as exc:
            raise DispatcharrError(f"Could not reach Dispatcharr at {self.base}: {exc}") from exc
        if r.status_code in (401, 403):
            raise DispatcharrError(f"Dispatcharr refused the request ({r.status_code}); check the credentials")
        if r.status_code >= 400:
            raise DispatcharrError(f"Dispatcharr {method} {path} failed ({r.status_code}): {r.text[:300]}")
        if not r.content:
            return None
        return r.json()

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
        return self._items(self.request("GET", "/api/channels/channels/"))

    def logo_image(self, logo_id: int) -> tuple[bytes, str]:
        """A channel logo as Dispatcharr serves it (its cached copy): the image and its media type."""
        try:
            r = self._http.get(f"{self.base}/api/channels/logos/{logo_id}/cache/", headers=self._headers())
        except httpx.HTTPError as exc:
            raise DispatcharrError(f"Could not reach Dispatcharr: {exc}") from exc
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
