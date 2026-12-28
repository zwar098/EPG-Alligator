"""Checking matchup art with game-thumbs."""

import time

import httpx
import pytest

from app.formatting.formats import OLD_THUMB_ICON, THUMB_ICON, Formatter, normalize_formats
from app.sportsdata import teamindex, thumbs
from app.sportsdata.espn import Team
from app.sportsdata.thumbs import college_full_name  # the real one: conftest.py turns it off

DEC = 1_796_342_400  # December 2026


def club(display, short=None):
    return Team(display=display, location=display, short=short or display, nickname=display)


@pytest.fixture(autouse=True)
def index():
    teams = {
        "epl": [club("Manchester United", "Man United"), club("Arsenal"), club("Chelsea")],
        "league-one": [club("Barnsley")],
    }
    teamindex.set_index({code: [teamindex.team_names(t, True) for t in ts] for code, ts in teams.items()})
    yield
    teamindex.set_index({})
    thumbs.set_answers({})


def answers(**by_key):
    now = time.time()
    thumbs.set_answers({k.replace("__", "|").replace("_", " "): [v, now] for k, v in by_key.items()})


def test_same_team():
    assert thumbs.same_team("Man United", {"fullName": "Manchester United", "name": "Red Devils"})
    assert not thumbs.same_team("Man United", {"fullName": "Carlisle United", "name": "United"})
    assert thumbs.same_team("Chiefs", {"fullName": "Kansas City Chiefs", "name": "Chiefs"})
    assert thumbs.same_team("Kidderminster", {"fullName": "Kidderminster Harriers", "name": "Harriers"})
    assert thumbs.same_team("Spurs", {"fullName": "Tottenham Hotspur", "name": "Spurs"})
    assert not thumbs.same_team("Nowhere Town", {"fullName": "Yeovil Town", "name": "Town"})
    # Initials: "Live UEL: Jagiellonia v C. Palace".
    assert thumbs.same_team("C. Palace", {"fullName": "Crystal Palace"})
    assert thumbs.same_team("V. Plzen", {"fullName": "Viktoria Plzeň"})
    assert not thumbs.same_team("N. County", {"fullName": "Notts County"})  # "County" says nothing
    assert not thumbs.same_team("M. City", {"fullName": "Manchester United"})


def test_without_answers_the_listing_names_are_used():
    assert thumbs.art_path("engfa", "Arsenal", "Man United") == "engfa/Arsenal/Man%20United"
    assert thumbs.art_path("nba", None, None) is None  # the league's picture isn't known to exist


def test_cup_without_the_teams_uses_their_league():
    # December: the FA Cup doesn't know Arsenal yet, and takes "Man United" for Carlisle United.
    thumbs.set_answers({
        "engfa|Arsenal": ["missing", time.time()], "engfa|Man United": ["wrong", time.time()],
        "engfa|Manchester United": ["missing", time.time()],
        "epl|Arsenal": ["ok", time.time()], "epl|Man United": ["wrong", time.time()],
        "epl|Manchester United": ["ok", time.time()],
    })
    assert thumbs.art_path("engfa", "Arsenal", "Man United") == "epl/Arsenal/Manchester%20United"


def test_teams_in_different_divisions_go_through_the_premier_league():
    now = time.time()
    thumbs.set_answers({"engfa|Chelsea": ["missing", now], "engfa|Barnsley": ["ok", now],
                        "epl|Chelsea": ["ok", now], "epl|Barnsley": ["ok", now]})
    assert thumbs.art_path("engfa", "Chelsea", "Barnsley") == "epl/Chelsea/Barnsley"


def test_a_missing_team_keeps_the_matchup_a_wrong_one_doesnt():
    now = time.time()
    thumbs.set_answers({"championship|Nowhere": ["missing", now], "championship|Burnley": ["ok", now],
                        "championship|": ["ok", now]})
    assert thumbs.art_path("championship", "Nowhere", "Burnley") == "championship/Nowhere/Burnley"
    thumbs.set_answers({"championship|Nowhere Town": ["wrong", now], "championship|Burnley": ["ok", now],
                        "championship|": ["ok", now]})
    assert thumbs.art_path("championship", "Nowhere Town", "Burnley") == "championship"  # the league's picture
    thumbs.set_answers({"championship|Nowhere Town": ["wrong", now], "championship|Burnley": ["ok", now]})
    assert thumbs.art_path("championship", "Nowhere Town", "Burnley") is None


def test_league_picture_for_games_without_teams():
    now = time.time()
    thumbs.set_answers({"ncaawvb|": ["ok", now], "country|": ["missing", now]})
    assert thumbs.art_path("ncaawvb", None, None) == "ncaawvb"
    assert thumbs.art_path("country", None, None) is None
    assert thumbs.art_path(None, "A", "B") is None


def test_old_answers_expire():
    old = time.time() - thumbs.NOT_OK_SECONDS - 60
    thumbs.set_answers({"engfa|Arsenal": ["missing", old], "epl|Arsenal": ["ok", old]})
    assert thumbs.team_answer("engfa", "Arsenal") is None  # asked again: the cup may have it now
    assert thumbs.team_answer("epl", "Arsenal") == "ok"


def test_wanted_covers_what_art_path_reads():
    keys = thumbs.wanted("engfa", "Arsenal", "Man United")
    assert {"engfa|", "engfa|Arsenal", "engfa|Man United", "engfa|Manchester United",
            "epl|Arsenal", "epl|Manchester United"} <= keys


def test_asking_game_thumbs():
    def handler(request):
        path = request.url.path
        if path == "/nba/thumb.png":
            return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")
        if path == "/country/thumb.png":
            return httpx.Response(404, json={"error": "League logo not found"})
        if path == "/engfa/Man United/raw":
            return httpx.Response(200, json={"fullName": "Carlisle United", "name": "United"})
        if path == "/epl/Arsenal/raw":
            return httpx.Response(200, json={"fullName": "Arsenal", "name": "Gunners", "logo": "http://x/a.png"})
        if path == "/engfa/Arsenal/raw":
            return httpx.Response(400, json={"error": "Team not found"})
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ask = lambda key: thumbs._ask(client, "http://gt", key)  # noqa: E731
    assert ask("nba|") == "ok"
    assert ask("country|") == "missing"
    assert ask("engfa|Man United") == "wrong"
    assert ask("epl|Arsenal") == "ok"
    assert ask("engfa|Arsenal") == "missing"
    assert ask("epl|Chelsea") is None  # no answer: asked again next build


def test_templates_use_the_checked_path():
    fm = Formatter(normalize_formats(None), "UTC", "http://gt")
    now = time.time()
    thumbs.set_answers({"ncaaf|": ["ok", now]})
    out = fm.format({"title": "College Football", "sub_title": "Teams TBA", "categories": ["Sports"]}, DEC, DEC + 4 * 3600)
    assert out["icon"] == "http://gt/ncaaf/thumb.png?logo=true&fallback=true"
    out = fm.format({"title": "NFL Football", "sub_title": "Bills at Chiefs", "categories": ["Sports"]}, DEC, DEC + 4 * 3600)
    assert out["icon"] == "http://gt/nfl/Bills/Chiefs/thumb.png?logo=true&fallback=true"
    # A saved Games type with the old default icon gets the new one; an edited one is kept.
    stored = {"types": [{"id": "sports", "name": "Games", "templates": {"icon": OLD_THUMB_ICON}},
                        {"id": "sports_events", "name": "Events", "templates": {"icon": "my/{league}.png"}}]}
    by_id = {t["id"]: t for t in normalize_formats(stored)["types"]}
    assert by_id["sports"]["templates"]["icon"] == THUMB_ICON
    assert by_id["sports_events"]["templates"]["icon"] == "my/{league}.png"


def test_more_names_and_initials():
    assert thumbs.same_team("Union SG", {"fullName": "Union St.-Gilloise", "abbreviation": "USG"})
    assert not thumbs.same_team("Union SG", {"fullName": "Union Berlin"})
    assert "Ohio State" in thumbs._names("Ohio St", "ncaaf")
    assert thumbs._names("Man United", "epl") == ["Man United", "Manchester United"]
    assert thumbs._names("Man United", "engfa") == ["Man United", "Manchester United"]  # a cup
    assert thumbs._names("Man United", "ncaaf") == ["Man United"]  # not a league it plays in


def test_a_college_is_tried_by_its_full_name(monkeypatch):
    from app.sportsdata import espn

    schools = [Team(display="Georgia Southern Eagles", location="Georgia Southern", short="Ga Southern", nickname="Eagles"),
               Team(display="Southern Jaguars", location="Southern", short="Southern", nickname="Jaguars"),
               Team(display="Louisiana Tech Bulldogs", location="Louisiana Tech", short="Louisiana Tech", nickname="Bulldogs")]
    monkeypatch.setattr(thumbs, "college_full_name", college_full_name)
    monkeypatch.setattr(espn, "teams", lambda path: schools if path == "football/college-football" else None)
    # game-thumbs takes "Georgia Southern" for the Southern Jaguars, but knows the full name.
    answers(ncaaf__Georgia_Southern="wrong", ncaaf__Georgia_Southern_Eagles="ok", ncaaf__Louisiana_Tech="ok", ncaaf__="ok")
    assert thumbs.art_path("ncaaf", "Louisiana Tech", "Georgia Southern") == "ncaaf/Louisiana%20Tech/Georgia%20Southern%20Eagles"
    assert "ncaaf|Georgia Southern Eagles" in thumbs.wanted("ncaaf", "Louisiana Tech", "Georgia Southern")
    assert thumbs.college_full_name("Southern", "ncaaf") == "Southern Jaguars"
    assert thumbs.college_full_name("Arsenal", "epl") is None  # colleges only
    monkeypatch.setattr(espn, "teams", lambda path: None)  # ESPN down: nothing new to try
    thumbs._college.clear()
    assert thumbs.art_path("ncaaf", "Louisiana Tech", "Georgia Southern") == "ncaaf"


def test_sponsors_in_rugby_team_names():
    """game-thumbs takes "DHL Stormers", "Hollywoodbets Sharks" and "Zebre Parma" for Benetton
    Treviso, but knows "Stormers", "Sharks" and "Zebre"."""
    assert thumbs._names("DHL Stormers", "urc") == ["DHL Stormers", "Stormers"]
    assert thumbs._names("Zebre Parma", "urc") == ["Zebre Parma", "Zebre", "Parma"]
    assert thumbs._names("10bet Lions", "urc") == ["10bet Lions", "Lions"]
    assert thumbs._names("Cardiff Rugby", "urc") == ["Cardiff Rugby", "Cardiff"]
    assert thumbs._names("Benetton", "urc") == ["Benetton"]
    assert thumbs._names("Manchester United", "epl") == ["Manchester United"]  # only where sponsors lead
    answers(urc__DHL_Stormers="wrong", urc__Stormers="ok", urc__Zebre_Parma="wrong", urc__Zebre="ok",
            urc__Parma="wrong", urc__Benetton="ok", urc__="ok")
    assert thumbs.art_path("urc", "Benetton", "Zebre Parma") == "urc/Benetton/Zebre"
    assert thumbs.art_path("urc", "DHL Stormers", "Benetton") == "urc/Stormers/Benetton"
    assert "urc|Stormers" in thumbs.wanted("urc", "DHL Stormers", "Benetton")
    # "Rugby" says no team: "Cardiff Rugby" isn't "Benetton Rugby".
    assert not thumbs.same_team("Rugby", {"fullName": "Benetton Rugby"})


def test_a_college_espn_names_otherwise(monkeypatch):
    """The Myrtle Beach Bowl showed the league's picture: ESPN and game-thumbs call Appalachian State
    "App State", and Grambling State, Austin Peay State and Stephen F. Austin State lose the "State"."""
    from app.sportsdata import espn

    schools = [Team(display="App State Mountaineers", location="App State", short="App State", nickname="Mountaineers"),
               Team(display="Middle Tennessee Blue Raiders", location="Middle Tennessee", short="MTSU", nickname="Blue Raiders"),
               Team(display="Grambling Tigers", location="Grambling", short="Grambling", nickname="Tigers"),
               Team(display="Kansas Jayhawks", location="Kansas", short="Kansas", nickname="Jayhawks"),
               Team(display="Kansas State Wildcats", location="Kansas State", short="Kansas St", nickname="Wildcats"),
               Team(display="Ohio Bobcats", location="Ohio", short="Ohio", nickname="Bobcats"),
               Team(display="Ohio State Buckeyes", location="Ohio State", short="Ohio State", nickname="Buckeyes")]
    monkeypatch.setattr(thumbs, "college_full_name", college_full_name)
    monkeypatch.setattr(espn, "teams", lambda path: schools)
    thumbs._college.clear()
    assert thumbs.college_full_name("Appalachian State", "ncaaf") == "App State Mountaineers"
    assert thumbs.college_full_name("Grambling State", "ncaam") == "Grambling Tigers"
    assert thumbs.college_full_name("Grambling St.", "ncaam") == "Grambling Tigers"
    assert thumbs.college_full_name("Kansas State", "ncaaf") == "Kansas State Wildcats"  # not Kansas
    assert thumbs.college_full_name("Ohio State", "ncaaf") == "Ohio State Buckeyes"
    # game-thumbs answers "App State Mountaineers" for "Appalachian State": the same school.
    assert thumbs.same_team("Appalachian State", {"fullName": "App State Mountaineers", "name": "App State"})
    answers(ncaaf__Middle_Tennessee="wrong", ncaaf__Middle_Tennessee_Blue_Raiders="ok",
            ncaaf__Appalachian_State="ok", ncaaf__="ok")
    assert thumbs.art_path("ncaaf", "Appalachian State", "Middle Tennessee") == \
        "ncaaf/Appalachian%20State/Middle%20Tennessee%20Blue%20Raiders"
    # The listing keeps its own name: ESPN's school name is the same once aliased.
    assert espn.school_name("ncaaf", "Appalachian State") is None
    thumbs._college.clear()


def test_ncaa_com_answers_are_judged_by_their_school():
    """game-thumbs' NCAA.com list repeats the name asked; its school slug says who it really is."""
    def ncaa(asked, slug):
        return {"name": asked, "abbreviation": asked[:4].upper(), "providerId": "ncaa", "metadata": {"schoolSlug": slug}}

    assert not thumbs.same_team("Texas-San Antonio", ncaa("Texas-San Antonio", "texas"))
    assert not thumbs.same_team("Texas Pickles", ncaa("Texas Pickles", "texas"))
    assert not thumbs.same_team("Texas-San Antonio", {"name": "Texas-San Antonio", "providerId": "ncaa"})
    assert thumbs.same_team("Texas", ncaa("Texas", "texas"))
    assert thumbs.same_team("Alfred St", ncaa("Alfred St", "alfred-st"))
    assert not thumbs.same_team("Wesley", ncaa("Wesley", "wesley-de"))  # which Wesley isn't sure
    assert thumbs.same_team("Southern Mississippi", ncaa("Southern Mississippi", "southern-miss"))
    assert thumbs.same_team("Southern Illinois", ncaa("Southern Illinois", "southern-ill"))
    assert not thumbs.same_team("Southern Illinois-Edwardsville", ncaa("Southern Illinois-Edwardsville", "southern-ill"))
    assert not thumbs.same_team("Iowa Western CC", ncaa("Iowa Western CC", "iowa"))
    assert not thumbs.same_team("Washington University", ncaa("Washington University", "washington"))


def test_answers_from_before_the_ncaa_check_are_asked_again(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "gamethumbs_check.json").write_text('{"base": "x", "answers": {"ncaaf|Texas-San Antonio": ["ok", 1]}}')
    monkeypatch.setattr(thumbs, "_answers", None)
    assert thumbs.team_answer("ncaaf", "Texas-San Antonio") is None


def test_colleges_game_thumbs_names_otherwise(monkeypatch):
    from app.sportsdata import espn

    cougars = {"fullName": "Charleston Cougars", "name": "Charleston", "city": "Charleston"}
    southern = {"fullName": "Charleston Southern Buccaneers", "name": "Charleston So", "city": "Charleston Southern"}
    assert thumbs.same_team("College of Charleston", cougars) and not thumbs.same_team("College of Charleston", southern)
    # A school ESPN's list lacks goes by NCAA.com's short name; any other name has none.
    assert thumbs._names("Western Oregon", "ncaam") == ["Western Oregon", "Western Ore."]
    assert thumbs._names("Western Oregon", "epl") == ["Western Oregon"]
    assert [thumbs.ncaa_short_name(n) for n in ("Oregon", "Oregon State", "North Carolina", "central washington")] == \
        [None, None, None, "central Wash."]
    # The school's full name comes from ESPN's list of the sport, or from basketball's for one without.
    unc = Team(display="North Carolina Tar Heels", location="North Carolina", short="North Carolina", nickname="Tar Heels")
    monkeypatch.setattr(thumbs, "college_full_name", college_full_name)
    monkeypatch.setattr(espn, "teams", lambda path: [unc] if path in (
        "basketball/mens-college-basketball", "soccer/usa.ncaa.w.1") else None)
    answers(ncaaws__North_Carolina="wrong", ncaaws__North_Carolina_Tar_Heels="ok", ncaaws__Virginia="ok", ncaaws__="ok")
    assert thumbs.art_path("ncaaws", "Virginia", "North Carolina") == "ncaaws/Virginia/North%20Carolina%20Tar%20Heels"
    thumbs._college.clear()
    assert college_full_name("North Carolina", "ncaas") == "North Carolina Tar Heels"
    thumbs._college.clear()


def test_right_answers_outlive_the_charleston_check(tmp_path, monkeypatch):
    import time

    from app import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    now = time.time()
    (tmp_path / "gamethumbs_check.json").write_text(
        f'{{"version": 3, "base": "x", "answers": {{"ncaam|Duke": ["ok", {now}], "ncaam|Charleston": ["wrong", {now}]}}}}')
    monkeypatch.setattr(thumbs, "_answers", None)
    assert thumbs.team_answer("ncaam", "Duke") == "ok" and thumbs.team_answer("ncaam", "Charleston") is None


def test_a_team_without_a_logo_is_missing():
    import httpx

    def reply(request):
        logo = None if "aus.w.1" in request.url.path else "https://x/y.png"
        return httpx.Response(200, json={"fullName": "Central Coast Mariners", "logo": logo})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        assert thumbs._ask(client, "https://t", "aus.w.1|Central Coast Mariners") == "missing"
        assert thumbs._ask(client, "https://t", "aus.1|Central Coast Mariners") == "ok"
        assert thumbs._ask(client, "https://t", "aus.1|Perth Glory") == "wrong"


def test_names_only_game_thumbs_uses():
    # It takes a Premiership club it doesn't know for Bath.
    answers(prem__="ok", prem__Bristol_Bears="wrong", prem__Bristol_Rugby="ok", prem__Gloucester="wrong", prem__Gloucester_Rugby="ok",
            iihf__="ok", iihf__Canada="ok", iihf__Latvia="ok")
    assert thumbs.art_path("prem", "Gloucester", "Bristol Bears") == "prem/Gloucester%20Rugby/Bristol%20Rugby"
    assert thumbs.art_path("iihf", "Canada U20", "Latvia U20") == "iihf/Canada/Latvia"
    assert thumbs.art_path("iihf", None, None) == "iihf"  # "Quarterfinal: Teams TBA"
    assert thumbs.same_team("Philadephia Phillies", {"fullName": "Philadelphia Phillies"})
    assert not thumbs.same_team("Manchester United", {"fullName": "Newcastle United"})
