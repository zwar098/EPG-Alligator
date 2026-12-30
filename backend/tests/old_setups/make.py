"""Makes the setups test_updates.py updates: one database per old release, made by that release's own image.

    python backend/tests/old_setups/make.py 0.9.0 [more versions]

needs Docker. Each release runs without internet beside dev/mock_dispatcharr.py, is set up through its own
API, builds its guide, and its database is saved here as <version>.db.gz. Everything in it is made up.
Add one for a release that changes how something is stored. Inside the container this same file does the
setting up (`make.py inside`)."""

import gzip
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE = "ghcr.io/zwar098/epg-alligator"
NET, MOCK = "old-setups", "mock-dispatcharr"
MOCK_URL = f"http://{MOCK}:9191"
PASSWORD = "made-up-for-tests"


def docker(*args, data=None):
    return subprocess.run(["docker", *args], check=True, input=data, stdout=subprocess.PIPE).stdout


def make(version: str) -> None:
    name = f"old-setup-{version}"
    docker("run", "-d", "--name", name, "--network", NET, "--no-healthcheck", f"{IMAGE}:{version}")
    try:
        docker("exec", "-i", name, "python", "-", "inside", data=Path(__file__).read_bytes())
        db = docker("exec", name, "cat", "/config/made.db")
        (HERE / f"{version}.db.gz").write_bytes(gzip.compress(db, mtime=0))
        print(version, len(db) // 1024, "KB")
    finally:
        docker("rm", "-f", "-v", name)


def main(versions: list[str]) -> None:
    docker("network", "create", "--internal", NET)
    try:
        mock = HERE.parents[2] / "dev" / "mock_dispatcharr.py"
        docker("run", "-d", "--name", MOCK, "--network", NET, "--no-healthcheck", "-v", f"{mock}:/mock/mock_dispatcharr.py:ro",
               "-w", "/mock", f"{IMAGE}:{versions[-1]}", "uvicorn", "mock_dispatcharr:app", "--host", "0.0.0.0", "--port", "9191")
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(make, versions))
    finally:
        docker("rm", "-f", "-v", MOCK)
        docker("network", "rm", NET)


def inside() -> None:
    import http.cookiejar
    import sqlite3
    import urllib.error
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(method, path, body=None):
        req = urllib.request.Request("http://127.0.0.1:8080/api" + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            return json.loads(opener.open(req, timeout=60).read())
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{method} {path}: {exc.code} {exc.read().decode()[:300]}")

    def rows(sql, *args):
        with sqlite3.connect("/config/epg-alligator.db", timeout=30) as conn:
            return conn.execute(sql, args).fetchall()

    def until(what, check):
        for _ in range(60):
            if check():
                return
            time.sleep(1)
        raise SystemExit(f"waited too long for {what}")

    def up():
        try:
            return call("GET", "/health")
        except OSError:
            return None

    until("the app", up)
    call("PUT", "/settings", {"dispatcharr_url": MOCK_URL, "dispatcharr_api_key": "test-key", "guide_days": 5,
                              "public_base_url": "http://epg-alligator:8080", "merge_mode": "majority",
                              "tmdb_language": "en-GB", "timezone": "America/New_York"})
    settings = call("GET", "/settings")
    if "build_cron" in settings:
        call("PUT", "/settings", {"build_cron": "0 */2 * * *"})
    else:
        call("PUT", "/settings", {"build_interval_minutes": 120})
    if "espn_fill_tba" in settings:  # a setting that became rules' own switches
        call("PUT", "/settings", {"espn_fill_tba": False, "own_team_names": "Bama = Alabama Crimson Tide"})
    else:
        rows("INSERT INTO settings VALUES ('rules_off', ?)", json.dumps(["espn_encore", "espn_teams"]))
        rows("INSERT INTO settings VALUES ('own_team_names', ?)", json.dumps("Bama = Alabama Crimson Tide"))
    for x in "abc":
        call("POST", "/sources", {"name": f"Source {x}", "location": f"{MOCK_URL}/xmltv/{x}.xml",
                                  "time_offset_minutes": 60 if x == "c" else 0})
    call("POST", "/dispatcharr/sync", {})
    until("channels", lambda: rows("SELECT 1 FROM output_channels"))
    until("sources", lambda: not rows("SELECT 1 FROM sources WHERE status != 'ok'"))
    ids = {number: i for i, number in rows("SELECT id, dispatcharr_id FROM output_channels")}
    call("POST", "/channels/select", {"ids": [ids[1], ids[2], ids[3]], "selected": True})
    call("POST", "/channels/automap", {})
    sources = dict(rows("SELECT name, id FROM sources"))
    call("PUT", f"/channels/{ids[1]}/mappings", {"mappings": [
        {"source_id": sources["Source c"], "xmltv_id": "I206.espn"}, {"source_id": sources["Source a"], "xmltv_id": "ESPN.us"}]})
    formats = call("GET", "/formats")["formats"]
    news = next(t for t in formats["types"] if t["id"] == "news")
    news["templates"]["title"] = "My news: {title}"
    call("PUT", "/formats", {"formats": formats})
    rows("INSERT INTO tmdb_titles (key, title, media, status, pin, listings, types, seen_at) VALUES (?, ?, 'tv', 'matched', ?, 0, '[]', 0)",
         "tv|hannity", "Hannity", json.dumps({"id": 1399, "media": "tv"}))
    if any(c[1] == "logo" for c in rows("PRAGMA table_info(output_channels)")):
        rows("UPDATE output_channels SET logo = ? WHERE id = ?", json.dumps({"kind": "url", "url": "http://logos.test/cnn.png"}), ids[2])
    call("POST", "/setup/complete", {})
    call("POST", "/auth/configure", {"enabled": True, "username": "tester", "password": PASSWORD})

    def built():
        call("POST", "/actions/build", {})
        return rows("SELECT 1 FROM build_runs WHERE status = 'ok' AND programmes > 50")

    until("a guide", built)
    out = sqlite3.connect("/config/made.db")
    sqlite3.connect("/config/epg-alligator.db", timeout=30).backup(out)
    out.execute("DELETE FROM build_runs WHERE status != 'ok'")
    out.commit()
    out.execute("PRAGMA journal_mode = DELETE")
    out.execute("VACUUM")
    out.close()


if __name__ == "__main__":
    inside() if sys.argv[1:] == ["inside"] else main(sys.argv[1:])
