"""Template variables: names, renames, {sport}, {matchup} styles, artwork-only variables."""

from app.formatting import artwork
from app.formatting.formats import VARIABLES, Formatter, normalize_formats, rename_vars, validate_formats
from app.formatting.sports import parse_sports, sport_of

T0 = 1_796_400_000


def fmt(**kw):
    return Formatter(normalize_formats(None), "UTC", **kw)


def values(d, **kw):
    f = fmt(**kw)
    return f.variables(d, f.classify(d, T0, T0 + 7200), T0, T0 + 7200)


def test_the_variable_list():
    for gone in ("team1", "team2", "channel", "channel_number", "rating", "se"):
        assert gone not in VARIABLES
    for new in ("age_rating", "season_episode", "sport"):
        assert new in VARIABLES
    assert "{se} for short" in VARIABLES["season_episode"]


def test_age_rating_and_season_episode():
    v = values({"title": "The Office", "season": 2, "episode": 1, "rating": "TV-14", "categories": ["Sitcom"]})
    assert v["age_rating"] == "TV-14" and "rating" not in v
    assert v["season_episode"] == v["se"] == "S02E01"
    out = fmt().format({"title": "The Office", "sub_title": "The Dundies", "season": 2, "episode": 1,
                        "categories": ["Sitcom"]}, T0, T0 + 1800)
    assert out["sub_title"] == "S02E01 · The Dundies"


def test_sport():
    assert values({"title": "NBA Basketball", "sub_title": "Lakers at Celtics", "categories": ["Sports"]})["sport"] == "Basketball"
    assert values({"title": "Premier League", "sub_title": "Arsenal v Chelsea", "categories": ["Sports"]})["sport"] == "Soccer"
    assert values({"title": "College Football", "sub_title": "Alabama at Georgia", "categories": ["Sports"]})["sport"] == "Football"
    assert values({"title": "PGA Tour Golf", "sub_title": "Final Round", "categories": ["Sports event", "Golf"]})["sport"] == "Golf"
    assert sport_of(None, None, ["Sports", "Ice hockey"]) == "Hockey"
    assert sport_of(None, None, ["Sports"], "Major League Fishing") == "Fishing"
    assert sport_of("country", "Cricket", ["Sports"]) == "Cricket"  # international cricket gets flags as "country"
    assert sport_of(None, None, ["Sports"], "SportsCenter") is None


def test_matchup_as_the_listing_writes_it_or_by_sport():
    cases = [  # (title, subtitle, as written, by sport)
        ("NBA Basketball", "Lakers at Celtics", "Lakers at Celtics", "Lakers at Celtics"),
        ("NFL Football", "Bills @ Chiefs", "Bills at Chiefs", "Bills at Chiefs"),
        ("Premier League", "Arsenal v Chelsea", "Arsenal v Chelsea", "Arsenal v Chelsea"),
        ("Premier League", "Arsenal versus Chelsea", "Arsenal vs. Chelsea", "Arsenal v Chelsea"),
        ("College Basketball", "UConn vs. Illinois", "UConn vs. Illinois", "Illinois at UConn"),
    ]
    for title, sub, listing, sport in cases:
        info = parse_sports(title, sub, ["Sports"])
        assert info.matchup() == listing and info.matchup("sport") == sport, (sub, info)
    d = {"title": "Premier League", "sub_title": "Arsenal versus Chelsea", "categories": ["Sports"]}
    assert values(d)["matchup"] == "Arsenal vs. Chelsea"
    assert values(d, matchup_style="sport")["matchup"] == "Arsenal v Chelsea"
    assert fmt(matchup_style="nonsense").matchup_style == "listing"


def test_saved_templates_get_the_new_names():
    assert rename_vars("{team1|url} v {team2} [{rating}] {star_rating} {sub_title||team1}") == \
        "{away_team|url} v {home_team} [{age_rating}] {star_rating} {sub_title||away_team}"
    stored = normalize_formats(None)
    for t in stored["types"]:
        if t["id"] == "series":
            t["templates"]["sub_title"] = "[{se} · ]{sub_title}"  # the old default
            t["templates"]["desc"] = "{desc} [{rating}]"
        if t["id"] == "kids":
            t["templates"]["sub_title"] = "{se}: {sub_title}"  # the user's own: {se} still works
        if t["id"] == "sports":
            t["art"] = {**artwork.default_art(), "auto": False, "team1": "{team1}", "team2": "{team2}"}
    types = {t["id"]: t for t in normalize_formats(stored)["types"]}
    assert types["series"]["templates"]["sub_title"] == "[{season_episode} · ]{sub_title}"
    assert types["series"]["templates"]["desc"] == "{desc} [{age_rating}]"
    assert types["kids"]["templates"]["sub_title"] == "{se}: {sub_title}"
    assert (types["sports"]["art"]["team1"], types["sports"]["art"]["team2"]) == ("{away_team}", "{home_team}")
    assert validate_formats(normalize_formats(stored)) == []


def test_artwork_variables_only_in_the_artwork_url():
    f = normalize_formats(None)
    movie = next(t for t in f["types"] if t["id"] == "movie")
    movie["templates"]["icon"] = "{backdrop||poster||icon}"
    assert validate_formats(f) == []
    movie["templates"]["desc"] = "{desc} {poster}"
    assert validate_formats(f) == ["Movies › desc: {poster} is artwork, for the Artwork URL only"]
    movie["templates"]["desc"] = "{desc} - {channel}"
    assert validate_formats(f) == ["Movies › desc: Unknown variable {channel}"]


def test_league_sport_reads_like_a_guide_title():
    cases = {
        ("NCAAF", "Alabama at Georgia"): "College Football",
        ("College Basketball", "UConn vs. Illinois"): "College Basketball",
        ("Women's College Basketball", "UConn at South Carolina"): "Women's College Basketball",
        ("College Softball", "Texas at Oklahoma"): "College Softball",
        ("NFL Football", "Bills at Chiefs"): "NFL Football",
        ("Premier League", "Arsenal v Chelsea"): "English Premier League Soccer",
        ("UFC 310", "Pantoja vs. Asakura"): "UFC",
        ("Boxing", "Canelo vs. Crawford"): "Boxing",
        ("ATP Tennis", "Sinner vs. Alcaraz"): "ATP Tennis",
        ("High School Football", "Mater Dei at St. John Bosco"): "High School Football",
    }
    for (title, sub), want in cases.items():
        assert parse_sports(title, sub, ["Sports"]).league_sport == want, title
    assert parse_sports("PGA Tour Golf", "Final Round", ["Golf"]).league_sport is None  # no league
    f = normalize_formats(None)
    next(t for t in f["types"] if t["id"] == "sports")["templates"]["title"] = "{league_sport||title}"
    out = Formatter(f).format({"title": "NCAAF", "sub_title": "Alabama at Georgia", "categories": ["Sports"]}, T0, T0 + 3 * 3600)
    assert out["title"] == "College Football"


def test_league_sport_odd_cases():
    assert parse_sports("Biathlon World Cup", "Sprint", ["Sports"]).league_sport is None
    assert parse_sports("Alpine Skiing World Cup", "Downhill", ["Skiing"]).league_sport is None
    assert parse_sports("The Hundred Women's", "Oval Invincibles v Welsh Fire", ["Cricket"]).league_sport == \
        "The Hundred Cricket (Women's)"
    assert parse_sports("United Rugby Championship", "Ospreys vs. Leinster", ["Rugby"]).league_sport == \
        "United Rugby Championship"


def test_sport_naming_where_you_watch_or_where_the_league_plays():
    cases = [  # (title, subtitle, where you watch, where the league plays)
        ("Premier League", "Arsenal v Chelsea", "English Premier League Soccer", "English Premier League Football"),
        ("MLS", "LAFC at Galaxy", "MLS Soccer", "MLS Soccer"),
        ("NWSL", "Thorns at Spirit", "NWSL Soccer", "NWSL Soccer"),
        ("College Soccer", "Duke at UNC", "College Soccer", "College Soccer"),
        ("UEFA Champions League", "Real Madrid v PSG", "UEFA Champions League Soccer", "UEFA Champions League Football"),
        ("NFL Football", "Bills at Chiefs", "NFL Football", "NFL Football"),
    ]
    for title, sub, viewer, league in cases:
        info = parse_sports(title, sub, ["Sports"])
        assert (info.league_sport_name(), info.league_sport_name("league")) == (viewer, league), title
    d = {"title": "Premier League", "sub_title": "Arsenal v Chelsea", "categories": ["Sports"]}
    assert (values(d)["sport"], values(d)["league_sport"]) == ("Soccer", "English Premier League Soccer")
    v = values(d, sport_naming="league")
    assert (v["sport"], v["league_sport"]) == ("Football", "English Premier League Football")
    assert values(d, sport_naming="league", matchup_style="sport")["matchup"] == "Arsenal v Chelsea"  # still soccer
    # No league to go by: the American name.
    assert values({"title": "Soccer Saturday", "categories": ["Sports", "Soccer"]}, sport_naming="league")["sport"] == "Soccer"
    assert fmt(sport_naming="nonsense").sport_naming == "viewer"


def test_per_sport_matchups_follow_where_the_league_plays():
    mls = {"title": "MLS", "sub_title": "LAFC at Galaxy", "categories": ["Sports"]}
    epl = {"title": "Premier League", "sub_title": "Arsenal v Chelsea", "categories": ["Sports"]}
    nfl = {"title": "NFL Football", "sub_title": "Bills at Chiefs", "categories": ["Sports"]}
    us = {"matchup_style": "sport"}
    home = {"matchup_style": "sport", "sport_naming": "league"}
    assert [values(d, **us)["matchup"] for d in (mls, epl, nfl)] == ["Galaxy v LAFC", "Arsenal v Chelsea", "Bills at Chiefs"]
    assert [values(d, **home)["matchup"] for d in (mls, epl, nfl)] == ["LAFC at Galaxy", "Arsenal v Chelsea", "Bills at Chiefs"]
    # As the listing writes it: the naming changes nothing.
    assert values(mls, sport_naming="league")["matchup"] == "LAFC at Galaxy"
