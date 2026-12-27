"""The Guide page's search: listings by title and subtitle."""

import time

import pytest

from app import db, preview, search
from app.api import guide as api
from app.models import OutputChannel, OutputProgramme

NOW = int(time.time())
HOUR = 3600


def listing(channel, at, title, sub=None, **out):
    return OutputProgramme(channel_id=channel, start=NOW + at * HOUR, stop=NOW + (at + 1) * HOUR, data={
        "title": "as the source has it", "desc": "mentions Friends", "_out": {"title": title, "sub_title": sub, **out}})


@pytest.fixture
def guide(tmp_path):
    db.init_engine(f"sqlite:///{tmp_path / 'search.db'}")
    with db.session_scope() as s:
        s.add_all([
            OutputChannel(id=1, dispatcharr_id=1, name="TNT", number=2, selected=True, group_name="US", profiles=["Main"]),
            OutputChannel(id=2, dispatcharr_id=2, name="TBS", number=1, selected=True, group_name="US"),
            OutputChannel(id=3, dispatcharr_id=3, name="Georgia PBS", number=3, selected=True, group_name="Local"),
            OutputChannel(id=4, dispatcharr_id=4, name="Off", number=4, selected=False)])
        s.flush()
        s.add_all([
            listing(1, 5, "CFP Quarterfinal", "#7 Miami vs. #2 Utah", is_live=True), listing(2, 5, "CFP Quarterfinal", "#7 Miami vs. #2 Utah"),
            listing(1, 2, "Miami Vice", "Utah"), listing(1, -3, "Miami Vice", "Ended"), listing(4, 5, "Miami Vice", "Not selected"),
            listing(3, 1, "Pokémon", "L’Été at St. Louis"),
            OutputProgramme(channel_id=3, start=NOW, stop=NOW + HOUR, data={"title": "Plain Show"})])
    yield


def find(q, **kw):
    with db.session_scope() as s:
        return api.search_listings(q=q, **{"group": "", "profile": "", **kw}, s=s)


def test_words_in_any_order_soonest_first(guide):
    got = find("utah MIAMI")
    assert got["total"] == 2 and [r["title"] for r in got["rows"]] == ["Miami Vice", "CFP Quarterfinal"]
    game = got["rows"][1]
    assert [c["name"] for c in game["channels"]] == ["TBS", "TNT"] and game["is_live"]  # one row, in the guide's order
    assert find("mia ut")["total"] == 2  # as it's typed
    assert [r["title"] for r in find("pokemon lete st louis")["rows"]] == ["Pokémon"]
    assert find("plain")["total"] == 1  # a guide built before formats


@pytest.mark.parametrize("q", ["", "m", "#", "- -", "ami", "friends", "ended", "miami dallas", "%"])
def test_finds_nothing(guide, q):
    assert find(q) == {"q": q, "total": 0, "rows": []}


def test_filters_and_the_limit(guide, monkeypatch):
    assert find("miami", group="Local")["total"] == 0
    assert [c["name"] for r in find("quarterfinal", profile="Main")["rows"] for c in r["channels"]] == ["TNT"]
    monkeypatch.setattr(search, "SHOWN", 1)
    got = find("miami")
    assert got["total"] == 2 and len(got["rows"]) == 1


def test_a_new_guide_is_read(guide):
    assert find("miami")["total"] == 2
    with db.session_scope() as s:
        s.add(listing(2, 8, "Miami Ink"))
    assert find("miami")["total"] == 2  # kept until a build
    preview.forget()
    assert find("miami")["total"] == 3


def test_the_guide_stays_whole_when_no_channel_is_named(guide):
    def names(q):
        with db.session_scope() as s:
            got = api.guide(q=q, s=s)
            return got["q_named"], [c["name"] for c in got["channels"]]
    assert names("georgia") == (True, ["Georgia PBS"])
    assert names("miami") == (False, ["TBS", "TNT", "Georgia PBS"])
    assert names("") == (True, ["TBS", "TNT", "Georgia PBS"])
