"""What a check of the real guide against ESPN, TVmaze and the clocks found, December 2026."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import config, cron, db, pipeline, settings_store
from app.formatting import flags
from app.models import ChannelMapping, OutputChannel, OutputProgramme, Source
from app.sources.ingest import refresh_source
from app.sources.xmltv_parser import parse_xmltv_time
from app.sportsdata import espn, tba

from .test_tba import game, ts


# ------------------------------------------------------------------ the schedule when the clocks change


def fired(expr, zone, start, hours=30):
    """The runs APScheduler would make, asking for the next one as its Job._get_run_times does."""
    trig, tz = cron.trigger(expr, zone), ZoneInfo(zone)
    now = datetime.fromisoformat(start).replace(tzinfo=tz).astimezone(timezone.utc)
    end, out = now + timedelta(hours=hours), []
    nxt = trig.get_next_fire_time(None, now.astimezone(tz))
    while nxt.astimezone(timezone.utc) < end:
        now = nxt.astimezone(timezone.utc) + timedelta(milliseconds=5)
        while nxt.astimezone(timezone.utc) <= now:
            out.append(nxt.astimezone(timezone.utc))
            assert len(out) < 200, f"stuck at {nxt}"
            nxt = trig.get_next_fire_time(nxt, now.astimezone(tz))
    return out


@pytest.mark.parametrize("zone, start", [
    ("America/New_York", "2027-11-06T23:30"), ("Europe/London", "2027-10-30T23:30"),
    ("Australia/Adelaide", "2027-04-03T23:30"), ("Australia/Lord_Howe", "2027-04-03T23:30"),
    ("America/New_York", "2027-03-13T23:30"), ("Asia/Kolkata", "2027-03-13T23:30")])
@pytest.mark.parametrize("expr, minutes", [("0 * * * *", 60), ("*/30 * * * *", 30), ("*/5 * * * *", 5)])
def test_the_schedule_goes_on_when_the_clocks_change(zone, start, expr, minutes):
    runs = fired(expr, zone, start, hours=12)
    gaps = {(b - a).total_seconds() / 60 for a, b in zip(runs, runs[1:])}
    assert gaps <= {minutes, minutes + 30, 30}  # half-hour clock changes move an hourly run by half an hour
    if zone != "Australia/Lord_Howe":
        assert gaps == {minutes}


def test_a_daily_run_in_the_repeated_hour():
    days = fired("30 1 * * *", "America/New_York", "2027-11-05T23:30", hours=96)
    assert 4 <= len(days) <= 5 and days == sorted(set(days))


# ------------------------------------------------------------------ zones by name


def test_zone_names():
    at = parse_xmltv_time
    noon = at("20270315120000 +0000")
    assert at("20270315080000 EDT") == at("20270315070000 EST") == at("20270315130000 CET") == noon
    assert at("20270315120000 GMT") == at("20270315120000") == at("20270315120000 XYZ") == noon
    assert at("20270315223000 ACDT") == noon


# ------------------------------------------------------------------ repeats


def test_a_repeat_dated_the_day_it_airs():
    d = {"title": "High Potential", "previously_shown": True, "original_air_date": "2026-12-29", "year": 2026}
    out, fields = flags.own_day(d, "2026-12-29")
    assert out == {"title": "High Potential", "previously_shown": True} and fields == ["original_air_date", "year"]
    assert flags.own_day(d, "2026-12-30") is None
    assert flags.own_day({**d, "previously_shown": False}, "2026-12-29") is None
    assert flags.own_day({**d, "previously_shown_date": "2026-12-29"}, "2026-12-29") is None  # the source says so
    out, _ = flags.own_day({**d, "previously_shown_date": "2025-01-20"}, "2026-12-29")  # it has the real one too
    assert out["original_air_date"] == "2025-01-20" and out["year"] == 2025


def test_nothing_to_repeat():
    out, _ = flags.nothing_to_repeat({"title": "To Be Announced", "previously_shown": True, "original_air_date": "2014-06-04"})
    assert out == {"title": "To Be Announced"}
    assert flags.nothing_to_repeat({"title": "To Be Announced"}) is None


@pytest.mark.parametrize("title, clock", [
    ("Tampa Bay 28 News at 6:30PM", (1110, True)), ("10 Tampa Bay News at 11:00 P.M.", (1380, True)),
    ("10 Tampa Bay News This Morning at 5:30 a.m.", (330, True)), ("WBZ News 5:30p", (1050, True)),
    ("10 Tampa Bay News at Noon", (720, True)), ("Eyewitness News at 5", (300, False)),
    ("The 10 O'Clock News", (600, False)), ("The Ten O'Clock News on KTVU FOX 2", (600, False)),
    ("NewsCenter 5 at 12:30", (30, False)), ("NBC 10 Boston News @ 11PM", (1380, True)),
    ("NewsCenter 5 Weekend EyeOpener", None), ("Newsroom Live", None), ("10 Tampa Bay News", None)])
def test_the_time_in_a_title(title, clock):
    assert flags.title_clock(title) == clock


def test_newscasts_on_time():
    six = {"title": "Tampa Bay 28 News at 6:00PM", "previously_shown": True, "original_air_date": "2025-08-18"}
    out, _ = flags.news_on_time(six, "news", 18 * 60)
    assert out == {"title": six["title"], "is_live": True, "is_new": True}
    assert flags.news_on_time(six, "news", 6 * 60) is None  # PM isn't AM
    assert flags.news_on_time(six, "news", 19 * 60) is None
    assert flags.news_on_time(six, "series", 18 * 60) is None
    assert flags.news_on_time({**six, "is_new": True}, "news", 18 * 60) is None  # live_news's
    ten = {"title": "The Ten O'Clock News", "previously_shown": True}
    assert flags.news_on_time(ten, "news", 22 * 60) and not flags.news_on_time(ten, "news", 4 * 60)
    assert flags.news_on_time({"title": "Best of News at 6PM"}, "news", 18 * 60) is None


def test_a_station_in_another_time_zone():
    new = [("NBC Bay Area News at 11", 2 * 60), ("NBC Bay Area News at 5", 20 * 60), ("Today", 10 * 60)]
    assert flags.news_clock(new) == 180 and flags.news_clock([]) == 0
    assert flags.news_clock([("News at 6PM", 15 * 60)]) == -180  # New York's, seen from Los Angeles
    six = {"title": "NBC Bay Area News at 6PM", "previously_shown": True}
    assert flags.news_on_time(six, "news", 21 * 60, 180) and not flags.news_on_time(six, "news", 18 * 60, 180)


# ------------------------------------------------------------------ live games that name no teams


@pytest.fixture
def cw(monkeypatch):
    days = {"20261230": [game("1", "2026-12-31T01:00Z", "Virginia Tech Hokies", "Louisville Cardinals", ["CW"], "",
                              "Virginia Tech", "Louisville"),
                         game("2", "2026-12-31T01:00Z", "UAB Blazers", "Tulane Green Wave", ["ESPN+"], "", "UAB", "Tulane")]}
    monkeypatch.setattr(espn, "get_json", lambda url, params=None: {
        "events": days.get((params or {}).get("dates"), []) if "/mens-college-basketball/" in url else []})
    espn.clear_cache()
    yield days
    espn.clear_cache()


CB = {"title": "College Basketball", "desc": "Men's college basketball action.", "is_live": True, "is_new": True,
      "categories": ["Sports", "Basketball"]}
AT = ts("2026-12-31T01:00")


def test_an_unnamed_live_game(cw):
    filler = tba.TbaFiller()
    assert filler.days_needed([(CB, AT, AT + 7200)])
    out, field = filler.fill(CB, AT, AT + 7200, "CW - New York, NY (WPIX)")
    assert field == "sub_title" and out["sub_title"] == "Louisville at Virginia Tech" and out["title"] == "College Basketball"
    for d, channel in ((CB, "TSN 1"),  # a network ESPN doesn't know
                       (CB, "ESPN2"),  # not on this one
                       ({**CB, "is_live": False}, "CW"), ({**CB, "sub_title": "Holiday Classic"}, "CW"),
                       ({**CB, "title": "College Basketball Scoreboard"}, "CW")):
        assert filler.fill(d, AT, AT + 7200, channel) is None and filler.last_reason is None, (d, channel)
    assert filler.checked == 0  # not counted as "Teams TBA"


def test_two_unnamed_games_at_once(cw):
    cw["20261230"].append(game("3", "2026-12-31T01:00Z", "Duke", "Yale", ["CW"]))
    espn.clear_cache()
    assert tba.TbaFiller().fill(CB, AT, AT + 7200, "CW") is None


# ------------------------------------------------------------------ in a build


def test_in_a_build(tmp_path, monkeypatch):
    monkeypatch.setattr(espn, "get_json", lambda *a, **k: None)
    monkeypatch.setattr(config, "SOURCES_DIR", tmp_path / "s")
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "o")
    config.SOURCES_DIR.mkdir(), config.OUTPUT_DIR.mkdir()
    db.init_engine(f"sqlite:///{tmp_path / 'a.db'}")
    ny = ZoneInfo("America/New_York")
    day = datetime.now(ny).date() + timedelta(days=1)

    def prog(hour, title, cats, date):
        at = datetime(day.year, day.month, day.day, hour, tzinfo=ny).astimezone(timezone.utc)
        return (f'<programme start="{at:%Y%m%d%H%M%S} +0000" stop="{at + timedelta(hours=1):%Y%m%d%H%M%S} +0000" channel="c">'
                f"<title>{title}</title><date>{date:%Y%m%d}</date>" + "".join(f"<category>{c}</category>" for c in cats)
                + '<episode-num system="onscreen">S01E05</episode-num><previously-shown/></programme>')

    (tmp_path / "g.xml").write_text('<tv><channel id="c"><display-name>C</display-name></channel>' + "".join((
        prog(18, "News at 6PM", ["News"], day - timedelta(days=500)), prog(20, "High Potential", ["Series"], day),
        prog(21, "Will Trent", ["Series"], day - timedelta(days=40)), prog(22, "To Be Announced", [], day))) + "</tv>")
    with db.session_scope() as s:
        settings_store.set_many(s, {"timezone": "America/New_York"})
        src, ch = Source(name="G", kind="file", location=str(tmp_path / "g.xml")), OutputChannel(dispatcharr_id=1, name="C", selected=True)
        s.add_all([src, ch])
        s.flush()
        s.add(ChannelMapping(channel_id=ch.id, source_id=src.id, xmltv_id="c"))
        sid = src.id

    def built():
        pipeline.build()
        with db.session_scope() as s:
            return {p.data["title"]: (p.data["_out"].get("desc"), bool(p.data["_out"].get("previously_shown")),
                                      bool(p.data["_out"].get("is_live")), [x["r"] for x in p.data["_steps"]])
                    for p in s.query(OutputProgramme)}

    assert refresh_source(sid)
    got = built()
    assert got["News at 6PM"][:3] == (None, False, True) and "timed_news" in got["News at 6PM"][3]
    assert got["High Potential"][:3] == (None, True, False) and "repeat_date" in got["High Potential"][3]
    assert "First aired" in got["Will Trent"][0] and got["Will Trent"][1]
    assert got["To Be Announced"][:3] == (None, False, False)
    with db.session_scope() as s:
        settings_store.set_many(s, {"rules_off": ["timed_news", "repeat_date", "placeholder_repeat"]})
    assert all(repeat for _, repeat, _, _ in built().values())


def test_jobs_are_timed_in_utc():
    from app import scheduler

    assert scheduler.scheduler.timezone is timezone.utc and scheduler._now().utcoffset() == timedelta(0)
