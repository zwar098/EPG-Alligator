"""A matchup a source ran into the start of the description (EPGenius) becomes the subtitle."""

import pytest

from app.formatting.sports import matchup_in_description
from app.sportsdata import teamindex


@pytest.fixture(autouse=True)
def index():
    teamindex.set_index({"eng.1": [["Tottenham Hotspur", "Spurs"], ["Arsenal"], ["Chelsea"], ["Liverpool"]]})
    yield
    teamindex.set_index({})


def test_the_matchup_moves_to_the_subtitle():
    d = {"title": "Premier League",
         "desc": "Tottenham Hotspur v ArsenalBitter north London rivals Spurs and Arsenal go head to head."}
    out = matchup_in_description(d)
    assert out["sub_title"] == "Tottenham Hotspur v Arsenal"
    assert out["desc"] == "Bitter north London rivals Spurs and Arsenal go head to head."
    out = matchup_in_description({"title": "Premier League 26/27", "desc": "Chelsea vs LiverpoolPremier League 26/27."})
    assert (out["sub_title"], out["desc"]) == ("Chelsea vs Liverpool", "Premier League 26/27.")


@pytest.mark.parametrize("d", [
    # Teams ESPN doesn't know: ordinary text that only looks run together.
    {"title": "Dance Moms", "desc": "S06 E16 Mack Z vs. Abby Lee Abby gives Brynn and JoJo hip hop solos."},
    {"title": "MOTD", "desc": "Action from the ties, including Salisbury v Blackpool at The Raymond McEnhill Stadium."},
    # A subtitle already, or teams in the title.
    {"title": "Premier League", "sub_title": "Live", "desc": "Chelsea vs LiverpoolPremier League 26/27."},
    {"title": "Chelsea v Liverpool", "desc": "Tottenham Hotspur v ArsenalBitter rivals."},
    # Not run together.
    {"title": "Premier League", "desc": "Chelsea vs Liverpool. Premier League 26/27."},
])
def test_left_alone(d):
    assert matchup_in_description(d) is d
