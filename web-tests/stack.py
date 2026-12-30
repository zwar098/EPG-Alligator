"""A throwaway copy of the app for the browser tests: its real image beside dev/mock_dispatcharr.py,
with a new, empty /config. It can't reach the internet, so nothing depends on ESPN and the like."""

import http.cookiejar
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGE = os.environ.get("EPGALLIGATOR_TEST_IMAGE", "epg-alligator:web-test")
MOCK_URL = "http://mock-dispatcharr:9191"
KEY = "test-key"  # dev/mock_dispatcharr.py's


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"docker {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


class App:
    def __init__(self):
        self.id = f"epg-web-{uuid.uuid4().hex[:8]}"
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def start(self) -> "App":
        docker("network", "create", self.id)
        # Docker still finds the containers by name; every other name goes to a server that isn't there.
        no_internet = ("--dns", "127.0.0.1", "--no-healthcheck")
        docker("run", "-d", "--name", f"{self.id}-mock", "--network", self.id, "--network-alias", "mock-dispatcharr", *no_internet,
               "-v", f"{ROOT / 'dev' / 'mock_dispatcharr.py'}:/mock/mock_dispatcharr.py:ro", "-w", "/mock", IMAGE,
               "uvicorn", "mock_dispatcharr:app", "--host", "0.0.0.0", "--port", "9191")
        docker("run", "-d", "--name", self.id, "--network", self.id, "--network-alias", "epg-alligator", *no_internet,
               "-p", "127.0.0.1::8080", "-e", "TZ=America/New_York",
               "-e", "PYTHONFAULTHANDLER=1", IMAGE)  # a crash in a compiled library leaves a trace in the log
        self.url = "http://" + docker("port", self.id, "8080/tcp").splitlines()[0]
        self.until("the app", lambda: self.call("GET", "/health"))
        return self

    def stop(self) -> None:
        for name in (self.id, f"{self.id}-mock"):
            subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True)
        subprocess.run(["docker", "network", "rm", self.id], capture_output=True)

    def logs(self) -> str:
        done = subprocess.run(["docker", "logs", self.id], capture_output=True, text=True, encoding="utf-8", errors="replace")
        how = subprocess.run(["docker", "inspect", "-f", "{{json .State}}", self.id], capture_output=True, text=True)
        return f"{done.stdout}{done.stderr}\nThe container: {how.stdout}"

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(f"{self.url}/api{path}", method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-EPG-Alligator": "1"})
        with self.opener.open(req, timeout=30) as res:
            return json.loads(res.read())

    def guide(self) -> str:
        with self.opener.open(f"{self.url}/epg.xml", timeout=30) as res:
            return res.read().decode()

    def until(self, what: str, check, seconds: float = 45):
        end = time.time() + seconds
        while time.time() < end:
            try:
                if found := check():
                    return found
            except (OSError, urllib.error.HTTPError):
                pass
            time.sleep(0.3)
        raise AssertionError(f"waited {seconds:.0f} seconds for {what}")

    def set_up(self) -> "App":
        """Everything the setup wizard does, by the API: three sources, three channels, a built guide."""
        self.call("PUT", "/settings", {"dispatcharr_url": MOCK_URL, "dispatcharr_api_key": KEY,
                                       "public_base_url": "http://epg-alligator:8080", "timezone": "America/New_York"})
        for x in "abc":
            self.call("POST", "/sources", {"name": f"Source {x.upper()}", "location": f"{MOCK_URL}/xmltv/{x}.xml"})
        self.call("POST", "/dispatcharr/sync", {})
        self.until("the sources", lambda: all(s["status"] == "ok" for s in self.call("GET", "/sources")))
        channels = self.call("GET", "/channels")
        self.call("POST", "/channels/select", {"ids": [c["id"] for c in channels if c["name"] in ("ESPN", "US: CNN HD", "HBO East")],
                                               "selected": True})
        self.call("POST", "/channels/automap", {})
        self.call("POST", "/setup/complete", {})
        self.build()
        return self

    def build(self) -> None:
        """Wait for a guide made after now. One asked for while another is finishing can be skipped, so ask again."""
        last = max((b["id"] for b in self.call("GET", "/dashboard")["builds"]), default=0)
        asked = [0.0]

        def done():
            if time.time() - asked[0] > 4:
                self.call("POST", "/actions/build", {})
                asked[0] = time.time()
            return any(b["id"] > last and b["status"] == "ok" and b["programmes"] for b in self.call("GET", "/dashboard")["builds"])

        self.until("a guide", done)
