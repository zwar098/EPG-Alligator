"""Filling encores of TBA games from the channel's earlier airing, with listings from December 2026."""

from datetime import datetime, timezone

import pytest

from app import config, db
from app.models import OutputChannel
from app.sportsdata import encores
from app.sportsdata.encores import Airing, EncoreFiller

FS1, FS2, ESPNU, TSN5 = 1, 2, 3, 4


def ts(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


DALLAS_DESC = ("FC Dallas host a Western Conference Semifinal in the MLS play-offs at Toyota Stadium. "
               "Second in the West, Dallas...")
DALLAS = {"id": "401937600", "league": "soccer/usa.1", "home": "FC Dallas", "away": "St. Louis CITY SC",
          "start": ts("2026-12-06T20:30"), "soccer": True}
MALI = {"id": "401937006", "league": "soccer/fifa.world.u17", "home": "Mali", "away": "Venezuela",
        "start": ts("2026-12-04T13:00"), "soccer": True}
GREECE = {"id": "401937007", "league": "soccer/fifa.world.u17", "home": "Greece", "away": "Senegal",
          "start": ts("2026-12-04T16:00"), "soccer": True}
PITCH2 = "From Aspire Zone - Pitch 2 in Doha, Qatar."
PITCH7 = "From Aspire Zone - Pitch 7 in Doha, Qatar."
BOILERPLATE = "All the action from college football."
NAU = {"id": "401934103", "league": "football/college-football", "home": "South Dakota", "away": "Northern Arizona",
       "start": ts("2026-12-06T03:00"), "soccer": False}
UCLA = {"id": "401934000", "league": "football/college-football", "home": "Indiana", "away": "UCLA",
        "start": ts("2026-12-06T01:00"), "soccer": False}


def listing(title, sub, desc=None, **flags):
    return {"title": title, "sub_title": sub, "desc": desc, "categories": ["Sports"], **flags}


def airing(channel, start, d, event):
    return Airing(channel, ts(start), ts(start) + 7200, encores.wording_key(d), encores.desc_key(d.get("desc")), event)


def encore(finder, d, start, channel, reason="no_game"):
    result = finder.fill(d, ts(start), ts(start) + 7200, channel, reason)
    if not result:
        return None
    out, fields = result
    field = fields[0]
    return out[field], out.get("original_air_date"), fields


def dallas_live():
    return airing(FS1, "2026-12-06T20:30", listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC), DALLAS)


def test_encore_takes_the_teams_and_the_date_of_the_channels_live_airing():
    finder = EncoreFiller([dallas_live()], "America/New_York")
    d = listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC, previously_shown=True)
    assert encore(finder, d, "2026-12-07T09:00", FS1) == (
        "St. Louis CITY SC at FC Dallas", "2026-12-06", ["sub_title", "previously_shown", "original_air_date"])


def test_only_the_same_channel_and_wording_count():
    finder = EncoreFiller([dallas_live()], "America/New_York")
    d = listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC, previously_shown=True)
    assert encore(finder, d, "2026-12-07T09:00", FS2) is None  # a sister network: not its airing
    assert encore(finder, listing("MLS Soccer", "TBA at Seattle Sounders", DALLAS_DESC, previously_shown=True),
                  "2026-12-07T09:00", FS1) is None
    assert encore(finder, d, "2026-12-14T09:00", FS1) is None  # more than a week later


def test_named_team_must_be_on_its_side():
    away_dallas = {**DALLAS, "home": "St. Louis CITY SC", "away": "FC Dallas"}
    finder = EncoreFiller([airing(FS1, "2026-12-06T20:30", listing("MLS Soccer", "TBA at FC Dallas"), away_dallas)])
    assert encore(finder, listing("MLS Soccer", "TBA at FC Dallas", previously_shown=True), "2026-12-07T09:00", FS1) is None


def test_live_or_new_listings_are_not_encores():
    finder = EncoreFiller([dallas_live()])
    assert encore(finder, listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC, is_live=True, previously_shown=True),
                  "2026-12-07T09:00", FS1) is None
    # Not marked a repeat, and ESPN has games around then (just not one that fits for sure).
    assert encore(finder, listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC), "2026-12-07T09:00", FS1, "unsure") is None
    assert encore(finder, listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC, is_new=True), "2026-12-07T09:00", FS1) is None
    # Not marked, but ESPN has no game at that time: an encore.
    assert encore(finder, listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC), "2026-12-07T09:00", FS1)[0] == (
        "St. Louis CITY SC at FC Dallas")


U17 = ("2026 FIFA U-17 World Cup", "Last 16: Teams TBA")


def test_an_unidentified_airing_blocks_the_encore():
    filled = airing(FS2, "2026-12-04T12:48", listing(*U17, PITCH2), MALI)
    unfilled = airing(FS2, "2026-12-04T15:48", listing(*U17, PITCH2), None)
    d = listing(*U17, PITCH2, previously_shown=True)
    assert encore(EncoreFiller([filled, unfilled]), d, "2026-12-05T03:30", FS2) is None
    assert encore(EncoreFiller([filled]), d, "2026-12-05T03:30", FS2)[0] == "Last 16: Mali vs. Venezuela"


def test_description_tells_games_apart():
    pitch2 = airing(FS2, "2026-12-04T12:48", listing(*U17, PITCH2), MALI)
    pitch7 = airing(FS2, "2026-12-04T15:48", listing(*U17, PITCH7 + " (sports) - 2026-12-04"), GREECE)
    finder = EncoreFiller([pitch2, pitch7])
    # TSN-style date tails differ from airing to airing; the rest must match.
    d = listing(*U17, PITCH7 + " (sports) - 2026-12-05", previously_shown=True)
    assert encore(finder, d, "2026-12-05T03:30", FS2)[0] == "Last 16: Greece vs. Senegal"
    # No description: two games fit.
    assert encore(finder, listing(*U17, None, previously_shown=True), "2026-12-05T03:30", FS2) is None


def test_boilerplate_description_proves_nothing():
    cfb = ("College Football", "Teams TBA")
    others = [airing(TSN5, "2026-12-06T03:00", listing(*cfb, BOILERPLATE), NAU),
              airing(ESPNU, "2026-12-06T01:00", listing(*cfb, BOILERPLATE), UCLA)]
    d = listing(*cfb, BOILERPLATE, previously_shown=True)
    # One earlier airing on the channel: that's the game, even with nothing else to go on.
    one = EncoreFiller(others + [airing(FS2, "2026-12-06T01:00", listing(*cfb, BOILERPLATE), UCLA)])
    assert encore(one, d, "2026-12-09T08:30", FS2)[0] == "UCLA at Indiana"
    # Two earlier airings, even of the same game: with both teams TBA and only boilerplate, no.
    two = EncoreFiller(others + [airing(FS2, "2026-12-06T01:00", listing(*cfb, BOILERPLATE), UCLA),
                                 airing(FS2, "2026-12-07T19:00", listing(*cfb, BOILERPLATE), UCLA)])
    assert encore(two, d, "2026-12-09T08:30", FS2) is None


def test_encores_chain_and_are_remembered_by_the_build():
    finder = EncoreFiller([dallas_live()], "America/New_York")
    d = listing("MLS Soccer", "TBA at FC Dallas", DALLAS_DESC, previously_shown=True)
    first = finder.fill(d, ts("2026-12-07T09:00"), ts("2026-12-07T11:00"), FS1, "no_game")[0]
    finder.record(FS1, ts("2026-12-07T09:00"), ts("2026-12-07T11:00"), d, first["_espn"])
    assert encore(finder, d, "2026-12-08T09:00", FS1)[:2] == ("St. Louis CITY SC at FC Dallas", "2026-12-06")
    assert finder.recorded[0].event["id"] == DALLAS["id"] and "original" not in finder.recorded[0].event


@pytest.fixture
def memory_db():
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{config.DATA_DIR / 'encores.db'}")
    with db.session_scope() as s:
        ch = OutputChannel(dispatcharr_id=7, name="Fox Sports 1", selected=True)
        s.add(ch)
        s.flush()
        return ch.id


def test_memory_keeps_airings_that_left_the_guide(memory_db):
    now = ts("2026-12-07T12:00")
    window_start = now - 6 * 3600
    live = Airing(memory_db, ts("2026-12-06T20:30"), ts("2026-12-06T23:00"), "mls soccer | tba at fc dallas", "", DALLAS)
    upcoming = Airing(memory_db, ts("2026-12-08T20:30"), ts("2026-12-08T23:00"), "mls soccer | teams tba", "", None)
    encores.save([live, upcoming], ts("2026-12-06T18:00"), now=now)
    # A later build: the live airing has left the guide window and is loaded; the upcoming one is
    # still in the window, so that build lists it again itself.
    loaded = encores.load(window_start, now=now)
    assert [(a.start, a.event["id"]) for a in loaded] == [(live.start, DALLAS["id"])]
    encores.save([], window_start, now=now)
    assert len(encores.load(window_start, now=now)) == 1  # kept; the upcoming one was replaced (by nothing)
    assert encores.load(window_start, now=now + 8 * 86400) == []  # forgotten after a week
