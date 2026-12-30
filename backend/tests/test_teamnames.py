import pytest

from app.formatting.formats import Formatter, normalize_formats
from app.formatting.teamnames import TeamNames, club_name, parse_own
from app.sportsdata import teamindex

T0 = 1_796_400_000


@pytest.fixture(autouse=True)
def teams():
    teamindex.set_index({
        "epl": [["Nottingham Forest", "Nott'm Forest", "N Forest"], ["Brighton & Hove Albion", "Brighton"],
                ["Tottenham Hotspur", "Spurs", "Tottenham"], ["AFC Bournemouth", "Bournemouth"]],
        "aus.1": [["Sydney FC", "Sydney"], ["Adelaide United FC", "Adelaide United"]],
        "nba": [["San Antonio Spurs", "Spurs"]],
        "bundesliga": [["Werder Bremen", "Bremen"], ["Eintracht Frankfurt", "Frankfurt"]],
        "nfl": [["San Francisco 49ers", "49ers"], ["New York Giants", "Giants"]],
        "mlb": [["San Francisco Giants", "Giants"]],
    })
    yield
    teamindex.set_index({})


def test_full_names_in_the_listings_league():
    assert teamindex.full_name_in("Nott'm Forest", "epl") == "Nottingham Forest"
    assert teamindex.full_name_in("Spurs", "epl") == "Tottenham Hotspur"
    assert teamindex.full_name_in("Spurs", "nba") == "San Antonio Spurs"
    assert teamindex.full_name_in("Spurs") is None  # two teams, no league to choose by
    assert teamindex.full_name_in("Spurs", "engfa", "Soccer") == "Tottenham Hotspur"  # a cup: any soccer league
    assert teamindex.full_name_in("Giants", "nfl") == "New York Giants"
    assert teamindex.full_name_in("Bournemouth", "epl") == "AFC Bournemouth"  # ESPN's name as it is


def test_a_college_never_gets_a_professional_name():
    teamindex.set_index({"wnba": [["New York Liberty", "Liberty"]], "usa.nwsl": [["North Carolina Courage", "North Carolina"]]})
    for name, league, sport in (("Liberty", "ncaam", "Basketball"), ("North Carolina", "ncaaws", "Soccer")):
        assert TeamNames().full(name, league, sport) is None
        assert TeamNames(f"{name} = {name} State").full(name, league, sport) == f"{name} State"  # the user's own list counts
    assert TeamNames().full("Liberty", "wnba", "Basketball") == "New York Liberty"


def test_a_team_not_in_its_league_now():
    # "PL Greatest: Bolton v M'boro 2003": a club since relegated is in another league of its sport.
    assert teamindex.full_name_in("Frankfurt", "epl", "Soccer") == "Eintracht Frankfurt"
    assert teamindex.full_name_in("Spurs", "nfl", "Football") is None  # not the basketball team


def test_club_tags_only_when_part_of_the_name():
    assert club_name("Adelaide United FC", ["aus.1"]) == "Adelaide United"
    assert club_name("AFC Bournemouth", ["epl"]) == "Bournemouth"
    assert club_name("1. FC Union Berlin", ["bundesliga"]) == "Union Berlin"
    assert club_name("Hamburg SV", ["bundesliga"]) == "Hamburg"
    assert club_name("Inter Miami CF", ["mls"]) == "Inter Miami"
    assert club_name("Sydney FC", ["aus.1"]) == "Sydney FC"  # a city alone isn't the club
    assert club_name("FC Dallas", ["mls"]) == "FC Dallas"
    assert club_name("AFC Wimbledon", ["league-one"]) == "AFC Wimbledon"
    assert club_name("New York City FC", ["mls"]) == "New York City FC"
    assert club_name("Nottingham Forest", ["epl"]) == "Nottingham Forest"
    names = TeamNames()
    assert names.full("Bournemouth", "epl", "Soccer") == "Bournemouth"
    assert names.full("Adelaide United", "aus.1", "Soccer") == "Adelaide United"
    assert names.full("Sydney", "aus.1", "Soccer") == "Sydney FC"
    assert names.replacer("Bournemouth", "Spurs", "epl", "Soccer")("Bournemouth v Spurs") == "Bournemouth v Tottenham Hotspur"
    assert names.replacer("AFC Bournemouth", "Brighton", "epl", "Soccer")("AFC Bournemouth v Brighton") \
        == "Bournemouth v Brighton & Hove Albion"


def test_initials():
    assert teamindex.full_name_in("W. Bremen", "bundesliga") == "Werder Bremen"
    assert teamindex.full_name_in("W Bremen", None, "Soccer") == "Werder Bremen"
    assert teamindex.full_name_in("X. Bremen", "bundesliga") is None


def test_own_names_come_first():
    assert parse_own("Plymouth P. = Plymouth Parkway\n\nnonsense\nKidderminster = Kidderminster Harriers") == {
        "plymouth p": "Plymouth Parkway", "kidderminster": "Kidderminster Harriers"}
    names = TeamNames("Plymouth P. = Plymouth Parkway\nSpurs = Spurs FC")
    assert names.full("Plymouth P.", "engfa", "Soccer") == "Plymouth Parkway"
    assert names.full("Spurs", "epl", "Soccer") == "Spurs FC"


def test_replacer_changes_only_the_teams():
    swap = TeamNames().replacer("Nott'm Forest", "Brighton", "epl", "Soccer")
    assert swap("Live SNF: Nott'm Forest v Brighton") == "Live SNF: Nottingham Forest v Brighton & Hove Albion"
    assert swap("Brighton & Hove Albion") == "Brighton & Hove Albion"  # already full: "Brighton" isn't re-swapped
    assert TeamNames().replacer("Dover", "Leicester City", "engfa", "Soccer") is None  # nothing to change


def test_filter_in_a_template():
    fmts = normalize_formats(None)
    games = next(t for t in fmts["types"] if t["id"] == "sports")
    games["templates"]["sub_title"] = "{matchup|fullteams}"
    games["templates"]["title"] = "{home_team|fullteams|upper}"
    d = {"title": "Live SNF: Nott'm Forest v Brighton", "categories": ["Sports", "Soccer"], "_league": "epl"}
    out = Formatter(fmts, "UTC", "").format(d, T0, T0 + 7200)
    assert out["sub_title"] == "Nottingham Forest v Brighton & Hove Albion"
    assert out["title"] == "NOTTINGHAM FOREST"
