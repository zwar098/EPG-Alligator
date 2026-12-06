"""The ESPN cache survives restarts, and its last answers stand in while ESPN is down."""

import gzip
import time

import pytest

from app import config
from app.sportsdata import espn

GAME = {"id": "401", "date": "2026-12-06T20:30Z",
        "competitions": [{"competitors": [
            {"homeAway": "home", "team": {"id": "1", "displayName": "FC Dallas", "location": "FC Dallas",
                                          "shortDisplayName": "Dallas", "name": "FC Dallas", "abbreviation": "DAL"}},
            {"homeAway": "away", "team": {"id": "2", "displayName": "St. Louis CITY SC", "location": "St. Louis",
                                          "shortDisplayName": "St. Louis", "name": "St. Louis CITY SC"}}],
            "broadcasts": [{"names": ["FS1"]}], "notes": [{"headline": "West Semifinal"}],
            "venue": {"fullName": "Toyota Stadium"}}]}
TEAMS = {"sports": [{"leagues": [{"teams": [{"team": {"id": "1", "displayName": "FC Dallas"}}]}]}]}


@pytest.fixture
def espn_api(monkeypatch):
    """ESPN answering (or not), counting requests; a fresh cache that reads the saved file."""
    config.ensure_dirs()
    espn._cache_path().unlink(missing_ok=True)
    state = {"up": True, "calls": 0}

    def get_json(url, params=None):
        state["calls"] += 1
        if not state["up"]:
            return None
        return TEAMS if url.endswith("/teams") else {"events": [GAME]}

    monkeypatch.setattr(espn, "get_json", get_json)
    restart()
    yield state
    espn.clear_cache()


def restart():
    espn.clear_cache()
    espn._loaded = False  # the next lookup reads the saved file, as after a restart


def test_a_restart_keeps_fresh_answers(espn_api):
    day = espn.espn_day(int(time.time()))
    first = espn.fetch_day("soccer/usa.1", (), day)
    espn.teams("soccer/usa.1")
    espn.schedule("soccer/usa.1", "1", 2025, postseason=True)
    espn.save_cache()
    restart()
    again = espn.fetch_day("soccer/usa.1", (), day)
    assert espn.teams("soccer/usa.1")[0].display == "FC Dallas"
    assert espn.schedule("soccer/usa.1", "1", 2025, postseason=True)[0].postseason
    assert espn_api["calls"] == 3  # nothing fetched again
    assert again == first and again[0].networks == {"fs1"} and again[0].venue == "Toyota Stadium"


def test_expired_answers_are_refetched_but_stand_in_while_espn_is_down(espn_api, monkeypatch):
    day = espn.espn_day(int(time.time()))
    espn.fetch_day("soccer/usa.1", (), day)
    espn.save_cache()
    restart()
    monkeypatch.setattr(time, "time", lambda: espn._cache_path().stat().st_mtime + 3600)  # past its 30 minutes
    espn_api["up"] = False
    games = espn.fetch_day("soccer/usa.1", (), day)
    assert games and games[0].home.display == "FC Dallas" and espn_api["calls"] == 2  # tried, then fell back
    espn.fetch_day("soccer/usa.1", (), day)
    assert espn_api["calls"] == 2  # not retried for a few minutes
    assert espn.fetch_day("soccer/usa.1", (), "20260101") is None  # nothing saved to fall back on


def test_only_new_answers_are_saved_and_old_ones_are_dropped(espn_api, monkeypatch):
    espn.save_cache()
    assert not espn._cache_path().exists()  # nothing fetched, nothing to save
    espn.fetch_day("soccer/usa.1", (), "20261101")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 31 * 86400)
    espn.fetch_day("soccer/usa.1", (), "20261205")
    espn.save_cache()
    restart()
    assert set(k[3] for k in espn._cache if k[0] == "day") == set()  # loaded lazily
    espn._load_saved()
    assert [k[3] for k in espn._cache] == ["20261205"]  # the month-old answer wasn't kept


def test_a_damaged_or_old_file_means_starting_cold(espn_api):
    espn._cache_path().write_bytes(b"not gzip")
    assert espn.teams("soccer/usa.1") and espn_api["calls"] == 1
    restart()
    with gzip.open(espn._cache_path(), "wt", encoding="utf-8") as f:
        f.write('{"format": 0, "entries": []}')
    assert espn.teams("soccer/usa.1") and espn_api["calls"] == 2
