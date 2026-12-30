"""Which user the container runs the app as. The system calls are stood in for: they need Linux and root."""

import logging
import os

import pytest

from app import errors, start


@pytest.fixture
def system(monkeypatch):
    """A made-up system: who we are, and whether the new user could write."""
    state = {"euid": 0, "could": True, "became": None, "handed": None, "ports": 0}
    monkeypatch.setattr(os, "geteuid", lambda: state["euid"], raising=False)
    monkeypatch.setattr(os, "getegid", lambda: state["euid"], raising=False)
    monkeypatch.setattr(start, "hand_over", lambda f, u, g: state.update(handed=(u, g)) or (3, state.get("problem")))
    monkeypatch.setattr(start, "could_write", lambda f, u, g: state["could"])
    monkeypatch.setattr(start, "become", lambda u, g: state.update(became=(u, g)))
    monkeypatch.setattr(start, "needs_root_for", lambda port: port < state["ports"])
    for name in ("PUID", "PGID"):
        monkeypatch.delenv(name, raising=False)
    return state


def test_an_ordinary_user_unless_told_otherwise(system, tmp_path, monkeypatch):
    start.settle(tmp_path, 8080)
    assert system["handed"] == system["became"] == (1000, 1000)
    monkeypatch.setenv("PUID", "99")
    monkeypatch.setenv("PGID", " 100 ")
    start.settle(tmp_path, 8080)
    assert system["handed"] == system["became"] == (99, 100)


def test_stays_root_when_asked(system, tmp_path, monkeypatch):
    monkeypatch.setenv("PUID", "0")
    start.settle(tmp_path, 8080)
    assert system["became"] is None and system["handed"] is None


def test_stays_root_when_the_user_couldnt_write(system, tmp_path, caplog):
    system.update(could=False, problem=PermissionError(1, "Operation not permitted"))
    with caplog.at_level(logging.INFO):
        start.settle(tmp_path, 8080)
    assert system["became"] is None
    assert "Running as root: user 1000:1000 can't write" in caplog.text and "not permitted" in caplog.text


def test_an_owner_that_cant_change_is_fine_if_the_user_can_write(system, tmp_path):
    system.update(problem=PermissionError(1, "Operation not permitted"))
    start.settle(tmp_path, 8080)
    assert system["became"] == (1000, 1000)


def test_stays_root_for_a_port_only_root_may_use(system, tmp_path):
    system["ports"] = 1024
    start.settle(tmp_path, 80)
    assert system["became"] is None and system["handed"] is None


def test_dockers_own_user_setting(system, tmp_path, monkeypatch):
    system["euid"] = 1005
    start.settle(tmp_path, 8080)
    assert system["became"] is None and system["handed"] is None
    monkeypatch.setattr(start, "cant_write", lambda folder: "/config/epg-alligator.db")
    with pytest.raises(PermissionError, match=r"user 1005:1005, which can't write to /config/epg-alligator.db.*chown -R 1005:1005"):
        start.settle(tmp_path, 8080)


@pytest.mark.parametrize("value", ["me", "-1", "1.5", "٣", str(2**32 - 1)])
def test_an_id_that_isnt_one(value):
    with pytest.raises(start.BadId, match="PGID must be a number"):
        start.ids({"PGID": value})


def test_what_cant_be_written(tmp_path):
    (tmp_path / "logos").mkdir()
    assert start.cant_write(tmp_path) is None and [p.name for p in tmp_path.iterdir()] == ["logos"]
    assert start.cant_write(tmp_path / "missing") == str(tmp_path / "missing")


def test_a_source_file_it_may_not_read_says_who_must(monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(os, "getegid", lambda: 1000, raising=False)
    said = errors.describe(PermissionError(13, "Permission denied", "/xmltv/guide.xml"))
    assert said.startswith("No permission to use /xmltv/guide.xml. The app runs as user 1000:1000 (PUID and PGID)")
