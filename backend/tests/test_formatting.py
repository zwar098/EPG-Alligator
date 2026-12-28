import pytest

from app.formatting.formats import DEFAULT_FORMATS, Formatter, normalize_formats, validate_formats
from app.formatting.sports import parse_sports
from app.formatting.template import TemplateError, parse, render, validate

T0 = 1_796_400_000  # a fixed epoch


def test_variables_filters_and_optional_sections():
    v = {"title": "Game of Thrones", "sub_title": "The Rains of Castamere", "se": "S03E09", "year": 2013}
    assert render("{title|upper}", v) == "GAME OF THRONES"
    assert render("[{se} · ]{sub_title}", v) == "S03E09 · The Rains of Castamere"
    assert render("[{se} · ]{sub_title}", {**v, "se": ""}) == "The Rains of Castamere"
    assert render("{title|slug}/{title|pascal}", v) == "game-of-thrones/GameOfThrones"
    assert render("{missing|default:TBA}", v) == "TBA"
    assert render("{sub_title||title}", {**v, "sub_title": None}) == "Game of Thrones"
    assert render("{original_air_date|date:%Y}", {"original_air_date": "2013-06-02"}) == "2013"
    assert render("{played|date:%m/%d/%y}", {"played": "Oct 4, 2026"}) == "10/04/26"
    assert render("{played|date:%m/%d/%y}", {"played": "2015/16"}) == "2015/16"  # not a day: as it is
    assert render("{title|url}", {"title": "A & B"}) == "A%20%26%20B"
    assert render("\\[{title}\\]", v) == "[Game of Thrones]"
    assert render("[outer [{se}] {title}]", {**v, "se": ""}) == "outer Game of Thrones"


def test_template_errors_and_validation():
    with pytest.raises(TemplateError):
        parse("{title")
    with pytest.raises(TemplateError):
        parse("[{title}")
    assert validate("{titel}", {"title"}) == ["Unknown variable {titel}"]
    assert validate("{title|shout}", {"title"}) == ["Unknown filter |shout"]
    assert validate("{title|upper}", {"title"}) == []


@pytest.mark.parametrize(
    "title,sub,cats,expected",
    [
        ("NBA Basketball", "Lakers at Celtics", ["Sports"], ("nba", "Lakers", "Celtics")),
        ("College Football: Alabama at Georgia", None, [], ("ncaaf", "Alabama", "Georgia")),
        ("Premier League", "Arsenal v Chelsea", [], ("epl", "Chelsea", "Arsenal")),
        ("NFL Football", "No. 3 Bills @ Chiefs (Live)", [], ("nfl", "Bills", "Chiefs")),
        ("Women's College Basketball", "UConn vs. South Carolina", [], ("ncaaw", "South Carolina", "UConn")),
        ("SportsCenter", None, ["Sports talk"], (None, None, None)),
    ],
)
def test_parse_sports(title, sub, cats, expected):
    info = parse_sports(title, sub, cats)
    assert (info.league, info.away_team, info.home_team) == expected


def fmt(**kw):
    return Formatter(normalize_formats(None), "UTC", kw.pop("art", ""))


def test_classification():
    f = fmt()
    assert f.classify({"title": "NBA Basketball"})["id"] == "sports"
    assert f.classify({"title": "Dune", "categories": ["Movie"]})["id"] == "movie"
    assert f.classify({"title": "CNN Newsroom", "categories": ["News"]})["id"] == "news"
    assert f.classify({"title": "The Office", "season": 2, "episode": 1})["id"] == "series"
    assert f.classify({"title": "Paid Programming"})["id"] == "other"


def test_sports_format_uses_game_thumbs_when_configured():
    d = {"title": "NBA Basketball", "sub_title": "Lakers at Celtics", "icon": "http://src/poster.jpg", "categories": ["Sports"], "is_live": True}
    out = fmt(art="http://thumbs:3000/").format(d, T0, T0 + 7200)
    assert out["icon"] == "http://thumbs:3000/nba/Lakers/Celtics/thumb.png?logo=true&fallback=true"
    assert out["categories"][0] == "Sports" and out["is_live"] is True and out["_type"] == "sports"

    # No base URL: the relative game-thumbs path is unusable, so the source poster is kept.
    assert fmt().format(d, T0, T0 + 7200)["icon"] == "http://src/poster.jpg"

    # A matchup in the title is parsed for the art, but not repeated as the subtitle.
    out = fmt(art="http://thumbs:3000").format({"title": "College Football: Alabama at Georgia"}, T0, T0 + 3 * 3600)
    assert not out.get("sub_title")
    assert out["icon"] == "http://thumbs:3000/ncaaf/Alabama/Georgia/thumb.png?logo=true&fallback=true"


def test_series_format_and_options():
    d = {"title": "The Office", "sub_title": "Diversity Day", "season": 1, "episode": 2, "desc": "Michael...",
         "original_air_date": "2005-03-29", "credits": {"actor": ["Steve Carell"]}, "previously_shown": True}
    out = fmt().format(d, T0, T0 + 1800)
    assert out["sub_title"] == "S01E02 · Diversity Day"
    assert out["desc"] == "Michael... (First aired Mar 29, 2005)"
    assert out["season"] == 1 and out["credits"]

    formats = normalize_formats(None)
    series = next(t for t in formats["types"] if t["id"] == "series")
    series["options"]["include_credits"] = False
    series["options"]["include_episode_num"] = False
    out = Formatter(formats).format(d, T0, T0 + 1800)
    assert "credits" not in out and "season" not in out


def test_normalize_keeps_user_changes_and_adds_new_defaults():
    stored = {"types": [{"id": "series", "name": "Shows", "templates": {"title": "{title|upper}"}}]}
    f = normalize_formats(stored)
    ids = [t["id"] for t in f["types"]]
    assert ids[0] == "series" and ids[-1] == "other" and set(ids) == {t["id"] for t in DEFAULT_FORMATS["types"]}
    series = f["types"][0]
    assert series["name"] == "Shows" and series["templates"]["title"] == "{title|upper}"
    assert series["templates"]["sub_title"] == "[{season_episode} · ]{sub_title}"  # untouched default kept


def test_validate_formats():
    f = normalize_formats(None)
    assert validate_formats(f) == []
    f["types"][0]["templates"]["title"] = "{nope}"
    f["types"][0]["rules"]["title_pattern"] = "("
    problems = validate_formats(f)
    assert any("Unknown variable {nope}" in p for p in problems)
    assert any("title pattern" in p for p in problems)


def test_dangling_separator_and_date_numbers_are_tidied():
    from app.formatting.formats import DEFAULT_FORMATS, Formatter

    f = Formatter(DEFAULT_FORMATS, "UTC", "")
    out = f.format({"title": "Police 24/7", "season": 1, "episode": 8, "categories": ["Series"]}, 0, 1800)
    assert out["sub_title"] == "S01E08"
    out = f.format({"title": "Daily Talk", "season": 2026, "episode": 1203, "sub_title": "Guest Night",
                    "categories": ["Series"]}, 0, 1800)
    assert out["sub_title"] == "Guest Night"


def test_game_times_are_not_teams():
    from app.formatting.sports import parse_sports

    info = parse_sports("Coming up: Kansas City Chiefs at Los Angeles Rams at 8:15 PM EST", None, ["Sports"])
    assert (info.away_team, info.home_team) == ("Kansas City Chiefs", "Los Angeles Rams")
    info = parse_sports("Next Game: NHL Hockey on 2026-12-03 at 08:00PM EST", None, ["Sports"])
    assert info.away_team is None and info.home_team is None


def test_lead_ins_are_not_part_of_team_names():
    from app.formatting.sports import parse_sports

    cases = {
        ("College Football", "SEC Championship: Texas vs. Georgia"): ("Georgia", "Texas"),
        ("College Football - North Texas at Texas-San Antonio", None): ("North Texas", "Texas-San Antonio"),
        ("Women's College Basketball | Oklahoma State at South Carolina", None): ("Oklahoma State", "South Carolina"),
        ("NFL Football", "Dallas Cowboys at Seattle Seahawks"): ("Dallas Cowboys", "Seattle Seahawks"),
    }
    for (title, sub), teams in cases.items():
        info = parse_sports(title, sub, ["Sports"])
        assert (info.away_team, info.home_team) == teams, title


def test_real_world_matchups_from_game_thumbs_check():
    from app.formatting.sports import parse_sports

    def teams(title, sub=None):
        i = parse_sports(title, sub, ["Sports"])
        return i.league, i.away_team, i.home_team

    assert teams("NFL Chiefs @ Bills Highlights") == ("nfl", "Chiefs", "Bills")
    assert teams("UFC Fight Night: Adesanya vs. Magomedov - Prelims")[1:] == ("Magomedov", "Adesanya")
    assert teams("UFC Main Events", "Volkanovski vs. Holloway 3")[1:] == ("Holloway", "Volkanovski")
    assert teams("MLS Soccer", "TBA at FC Dallas")[1:] == (None, None)
    assert teams("MLB Prime 9: Greatest Plays", "Plays at the Plate")[1:] == (None, None)
    assert teams("Scottish Premier League Soccer", "Hibernian vs. Rangers")[0] == "spfl"
    assert teams("Women's T20 World Cup Hlts", "Ireland v West Indies")[0] == "country"  # flags
    assert teams("Premier League Soccer", "Arsenal vs. Chelsea") == ("epl", "Chelsea", "Arsenal")


def test_league_without_art_falls_back_to_the_source_icon():
    d = {"title": "Live: Premiership Women's Rugby", "sub_title": "Harlequins v Leicester Tigers",
         "icon": "http://src/poster.jpg", "categories": ["Sports"]}
    assert fmt(art="http://thumbs:3000").format(d, T0, T0 + 7200)["icon"] == "http://src/poster.jpg"


def test_more_leagues_from_real_listings():
    def league(title, sub=None, cats=("Sports",)):
        return parse_sports(title, sub, list(cats)).league

    # English football below the Premier League
    assert league("EFL Championship", "Bristol City vs. Swansea City") == "championship"
    assert league("Live: EFL Championship", "Burnley v Preston North End") == "championship"
    assert league("EFL C'Ship Play-Off Final: 18/19", "The Championship Play-Off Final: Aston Villa v Derby County") == "championship"
    assert league("EFL League 1 Play-Off Final: 15/16", "League One: Play-Off Final: Barnsley v Millwall") == "league-one"
    assert league("EFL Play-Off Final: League 2 14/15", "2015 League Two Play-Off Final: Southend United v Wycombe") == "league-two"
    assert league("EFL Cup Hlts: Liverpool v Chelsea", "Round 4: Liverpool v Chelsea") == "engleaguecup"
    assert league("Retro EFL Cup 15: Chelsea v Spurs", "2015: Chelsea v Tottenham Hotspur") == "engleaguecup"
    assert league("FA Cup Soccer - Salisbury vs. Blackpool") == "engfa"
    assert league("Live: FA Cup Football", "Second Round: Guiseley v Notts County") == "engfa"
    # Scottish football keeps its own codes
    assert league("Scottish League Cup Final", "Celtic v Rangers") == "slcup"
    assert league("Scottish Cup", "Celtic v Rangers") == "scup"
    assert league("Scottish League One", "Alloa v Kelty Hearts") == "sl1"
    # Elsewhere
    assert league("Eredivisie Soccer - Ajax vs. FC Utrecht") == "ned.1"
    assert league("Spanish Primera Division Soccer - Athletic Club vs. Real Madrid") == "laliga"
    assert league("NWSL: Gotham FC v Kansas City", "Semi-Final") == "usa.nwsl"
    # The A-League's women play their own schedule, under the men's club names.
    assert league("Live: A-League Women", "Canberra United v Melbourne Victory") == "aus.w.1"
    assert league("A-League Men", "Melbourne Victory v Perth Glory") == "aus.1"
    assert league("Women's International Soccer Friendlies", "France vs. Morocco") == "country"
    assert league("Women's College Volleyball", "SEC Tournament, Championship: Georgia vs. Kentucky") == "ncaawvb"
    assert league("The Hundred Highlights", "Women's: MI London v Trent Rockets", ("Cricket",)) == "the100w"
    assert league("The Hundred Highlights", "Men's: MI London v Trent Rockets", ("Cricket",)) == "the100m"
    assert league("TNT Sports Cricket Reload", "Australia v England: 5th T20", ("Cricket",)) == "country"  # flags
    # Rugby is not claimed by football look-alikes
    assert league("Live: PREM Rugby", "Saracens v Northampton Saints", ("Rugby union",)) == "prem"
    assert league("Live: Premiership Women's Rugby", "Saracens v Harlequins", ("Rugby union",)) == ""
    assert league("Guinness Six Nations", "France v Ireland") == "6n"
    assert league("Rugby World Cup 2027", "France v South Africa") == "rwc"
    assert league("Nations Championship 2026", "South Africa vs. France", ("Rugby",)) == "country"  # flags
    # No art, but no longer mistaken for something else
    assert league("High School Football", "St. James Academy at Bishop Gorman") == ""
    assert league("WTGL Golf", "Atlanta Drive GC vs. Los Angeles Golf Club") == ""
    # Names the new patterns must not take over
    assert league("Premier League Soccer", "Arsenal vs. Chelsea") == "epl"
    assert league("Ligue 1 Soccer", "PSG vs. Lyon") == "ligue1"
    assert league("SEC Championship", "Texas vs. Georgia", ("College football",)) == "ncaaf"


def test_parsing_mistakes_from_the_december_guide():
    def teams(title, sub=None, cats=("Sports",)):
        i = parse_sports(title, sub, list(cats))
        return i.league, i.away_team, i.home_team

    # An event at a venue is not a game.
    assert teams("World Poker Tour", "WPT World Championship at Wynn Las Vegas - Part 1") == ("", None, None)
    # Which match it was is not part of the team.
    assert teams("Australia v England - 5th T20")[1:] == ("England", "Australia")
    assert teams("TNT Sports Cricket Reload", "New Zealand v India, 1st Test: Best Batting")[1:] == ("India", "New Zealand")
    assert teams("TNT Sports Cricket Reload", "New Zealand v India: 1st ODI")[1:] == ("India", "New Zealand")
    assert teams("Int Rugby U: AUS v NZ 2nd Test")[1:] == ("NZ", "AUS")
    assert teams("NZ v India - 1st Test Review")[1:] == ("India", "NZ")
    assert teams("Live 3rd ODI SA V BAN")[1:] == ("Bangladesh", "South Africa")
    # Nor is the season of an old game ("Schalke 04" keeps its number).
    assert teams("AC Milan v Man Utd 2009/10")[1:] == ("Man Utd", "AC Milan")
    assert teams("PL Retro: West Ham v Spurs 2007") == ("epl", "Spurs", "West Ham")
    assert teams("PL Greatest: Man City v QPR '12") == ("epl", "QPR", "Man City")
    assert teams("Bundesliga", "Schalke 04 v Hannover 96")[1:] == ("Hannover 96", "Schalke 04")
    # A lead-in without a space or separator after it.
    assert teams("EFL 15/16:AFC Wimbledon v Plymouth") == ("epl", "Plymouth", "AFC Wimbledon")  # division unknown
    assert teams("Retro EFL Cup 16:Man City v L'pool") == ("engleaguecup", "L'pool", "Man City")
    assert teams("Darts Gold: Taylor's 1st 9 Darter", "2002 World Matchplay Quarter-Final:Taylor v Mason")[1:] == ("Mason", "Taylor")
    assert teams("Live FA Cup Barrow v Kidderminster") == ("engfa", "Kidderminster", "Barrow")
    assert teams("Coming up: Kansas City Chiefs at Los Angeles Rams at 8:15 PM EST")[1:] == ("Kansas City Chiefs", "Los Angeles Rams")
    # Short names for leagues.
    assert teams("Live PL: Spurs v Arsenal") == ("epl", "Arsenal", "Spurs")
    assert teams("Live B'Liga: Frankfurt v W. Bremen") == ("bundesliga", "W. Bremen", "Frankfurt")
    assert teams("Retro C'Ship 12: B'pool v West Ham") == ("championship", "West Ham", "B'pool")
    assert teams("Live ILT20: Capitals v Warriorz")[0] == ""


def test_world_cups():
    def league(title, sub=None):
        return parse_sports(title, sub, ["Sports"]).league

    assert league("2026 FIFA U-17 World Cup", "Italy U17 vs. Belgium U17") == "fifa.world.u17"
    assert league("2026 FIFA U-17 World Cup - Quarterfinal: Teams TBA") == "fifa.world.u17"
    assert league("FIFA U-17 Women's World Cup", "Spain vs. Japan") == "fifa.wworld.u17"
    assert league("FIFA U-20 World Cup", "Spain vs. Brazil") == "fifa.world.u20"
    assert league("FIFA U-20 Women's World Cup", "Spain vs. Japan") == "country"  # no art of its own: flags
    assert league("FIFA Club World Cup", "Chelsea vs. PSG") == "fifa.cwc"
    assert league("FIFA Women's World Cup", "England vs. Spain") == "fifa.wwc"
    assert league("FIFA World Cup 2026", "USA vs. Paraguay") == "worldcup"
    assert league("World Cup Soccer", "Mexico vs. South Africa") == "worldcup"
    assert league("Women's T20 World Cup Hlts", "Ireland v West Indies") == "country"
    assert league("Rugby World Cup 2027", "France v South Africa") == "rwc"
    for title in ("Alpine Skiing World Cup - Men's", "Biathlon World Cup", "Ski Jumping World Cup",
                  "Cyclo-cross World Cup", "Live Skeleton: IBSF World Cup", "FEI Jumping World Cup - WEL",
                  "World Cup of Hockey"):
        assert league(title) == "", title


def test_game_thumbs_art_for_the_u17_world_cup():
    d = {"title": "2026 FIFA U-17 World Cup", "sub_title": "Italy U17 vs. Belgium U17", "categories": ["Sports"]}
    icon = fmt(art="http://thumbs:3000").format(d, T0, T0 + 7200)["icon"]
    assert icon.startswith("http://thumbs:3000/fifa.world.u17/Italy%20U17/Belgium%20U17/")  # as the listing names them


def test_uel_is_the_europa_league():
    from app.formatting.sports import parse_sports
    assert parse_sports("Live UEL: Jagiellonia v C. Palace", None, ["Sports"]).league == "europa"


def test_only_new_films_keep_premiere():
    from datetime import datetime, timezone

    year = datetime.fromtimestamp(T0, timezone.utc).year
    film = {"title": "Remember the Titans", "categories": ["Movie"], "is_premiere": True}

    def premiere(f, **d):
        return f.format({**film, **d}, T0, T0 + 7200).get("is_premiere", False)

    f = fmt()  # default: this year or last
    assert not premiere(f, year=2000)  # TNT's first showing of a 2000 film is no premiere
    assert not premiere(f, year=year - 2)
    assert premiere(f, year=year - 1) and premiere(f, year=year)
    assert premiere(f, original_air_date=f"{year}-03-01")
    assert premiere(f)  # no year: can't tell, so it stays
    assert not premiere(Formatter(normalize_formats(None), "UTC", "", new_film_years=0), year=year - 1)
    assert premiere(Formatter(normalize_formats(None), "UTC", "", new_film_years=30), year=2000)
    show = {"title": "Dune: Prophecy", "season": 1, "episode": 1, "is_premiere": True, "year": 2000}
    assert f.format(show, T0, T0 + 3600).get("is_premiere")  # series premieres are untouched


def test_flags_are_included_one_by_one():
    show = {"title": "Dune: Prophecy", "categories": ["Series"], "season": 1, "episode": 1,
            "is_new": True, "is_live": True, "is_premiere": True}
    fmts = normalize_formats(None)
    for t in fmts["types"]:
        t["options"]["include_live"] = False
    # (Premiere replaces New is tested on its own.)
    out = Formatter(fmts, "UTC", "", premiere_replaces_new=False).format(show, T0, T0 + 3600)
    assert out.get("is_new") and out.get("is_premiere") and not out.get("is_live")


def test_old_flags_switch_fills_the_three():
    stored = normalize_formats(None)
    for t in stored["types"]:
        opts = t["options"]
        for k in ("include_new", "include_live", "include_premiere"):
            del opts[k]
        opts["include_flags"] = t["id"] != "series"
    fmts = normalize_formats(stored)
    series = next(t for t in fmts["types"] if t["id"] == "series")
    news = next(t for t in fmts["types"] if t["id"] == "news")
    assert "include_flags" not in series["options"]
    assert [series["options"][k] for k in ("include_new", "include_live", "include_premiere")] == [False] * 3
    assert [news["options"][k] for k in ("include_new", "include_live", "include_premiere")] == [True] * 3


def test_problems_say_which_type(tmp_path):
    from fastapi.testclient import TestClient

    from app import db
    from app.main import app

    db.init_engine(f"sqlite:///{tmp_path / 'f.db'}")
    f = normalize_formats(None)
    games = next(t for t in f["types"] if t["id"] == "sports")
    games["art"]["params"]["badge"] = "{nope}"
    news = next(t for t in f["types"] if t["id"] == "news")
    news["templates"]["title"] = "{title"
    got = TestClient(app).post("/api/formats/check", json={"formats": f}).json()["problems"]
    assert [(p["type_id"], p["type"], p["field"]) for p in got] == [("sports", "Games", "artwork"), ("news", "News", "title")]
    assert got[0]["text"].startswith("Games › artwork: ") and "{nope}" in got[0]["message"]
    assert validate_formats(f) == [p["text"] for p in got]
