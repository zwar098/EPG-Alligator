"""{event_note} and {broadcast_note}: from the listing around its matchup, and ESPN's game notes."""

from app.formatting.formats import VARIABLES, Formatter, normalize_formats, validate_formats
from app.formatting.sports import parse_sports
from app.sportsdata import espn, notes
from app.sportsdata.notes import NoteFinder, clean

T0 = 1_796_400_000


def note(title, sub=None):
    info = parse_sports(title, sub, ["Sports"])
    return info.event_note, info.broadcast_note


def test_notes_from_the_listing():
    cases = {
        ("College Football", "Sun Belt Championship: Louisiana Tech at Georgia Southern"): ("Sun Belt Championship", None),
        ("NFL Football", "Prime Vision Alt Cast: Kansas City Chiefs at Los Angeles Rams"): (None, "Prime Vision Alt Cast"),
        ("College Football", "SkyCast - SEC Championship: Texas vs. Georgia"): ("SEC Championship", "SkyCast"),
        ("MLB Baseball", "2001 World Series, Game 7: Yankees at Diamondbacks"): ("2001 World Series, Game 7", None),
        ("Soccer", "Play-Offs Round 2, 2nd Leg: England v Ukraine"): ("Play-Offs Round 2, 2nd Leg", None),
        ("Cricket", "New Zealand v India, 2nd Test"): ("2nd Test", None),
        ("Test Cricket", "New Zealand v India: 2nd Test, Day 5"): ("2nd Test, Day 5", None),
        ("Cricket Highlights", "New Zealand v India, 2nd Test: Best Bowling"): ("2nd Test", None),
        ("College Football - Pac-12 Championship: San Diego State at Boise State", None): ("Pac-12 Championship", None),
        ("NBA Basketball", "NBA Cup - Quarterfinals: Knicks at Celtics"): ("NBA Cup - Quarterfinals", None),
        ("NFL Football", "Bills at Giants (Spanish)"): (None, "Spanish"),
        ("Cricket", "2nd Test Review: New Zealand v India"): ("2nd Test", None),
        ("Cricket", "Live 1st Test: New Zealand v India"): ("1st Test", None),
        ("FIFA U-17 World Cup", "Last 16: Japan U17 vs. Colombia U17"): ("Last 16", None),
        # A broadcast and the game named together, with nothing between.
        ("College Football", "SkyCast+ CFP First Round: Indiana at BYU"): ("CFP First Round", "SkyCast+"),
        ("College Football - SkyCast+ CFP First Round: Indiana at BYU", None): ("CFP First Round", "SkyCast+"),
        ("College Football", "CFP First Round ManningCast: Indiana at BYU"): ("CFP First Round", "ManningCast"),
        ("NFL Football", "Bills at Giants - Peyton and Eli ManningCast"): (None, "Peyton and Eli ManningCast"),
        ("College Football", "Command Center: Indiana at BYU"): (None, "Command Center"),
    }
    for (title, sub), want in cases.items():
        assert note(title, sub) == want, (title, sub)
    # Lead-ins naming only the league or show aren't notes.
    for title, sub in [("EFL 26/27: Sheff Utd v West Ham", None), ("FA Cup: Wimborne Town v Bradford", None),
                       ("Rugby: Nations Championship - NC: England v Japan", None),
                       ("United Rugby Championship", "Ospreys vs. Leinster"), ("NBA Basketball", "Lakers at Celtics"),
                       ("TSN Raptors in 30 - Hornets vs. Raptors", None), ("Premier League - PL: Spurs v Arsenal", None)]:
        assert note(title, sub) == (None, None), title


def test_a_broadcast_after_the_teams_is_not_part_of_a_name():
    info = parse_sports("NFL Football", "Bills at Giants - ManningCast", ["Sports"])
    assert (info.away_team, info.home_team, info.broadcast_note) == ("Bills", "Giants", "ManningCast")


def test_espn_scheduling_memos_are_left_out():
    assert clean("Flex Game: 1/9 or 1/10") is None
    assert clean("Big Ten Championship") == "Big Ten Championship"
    assert clean("WORLD SERIES") == "World Series" and clean("ALCS") == "ALCS"
    assert clean("Time TBD; NBA Cup - Quarterfinals") == "NBA Cup - Quarterfinals"
    assert clean(None) is None


def test_college_football_playoff_rounds_are_shortened():
    assert clean("College Football Playoff First Round Game") == "CFP First Round"
    assert clean("College Football Playoff Semifinal at the Vrbo Fiesta Bowl") == "CFP Semifinal at the Vrbo Fiesta Bowl"
    assert clean("College Football Playoff National Championship") == "CFP National Championship"
    assert clean("World Series, Game 7") == "World Series, Game 7" and clean("Big Ten Championship Game") == "Big Ten Championship Game"
    d = {"title": "College Football", "sub_title": "Indiana at BYU", "categories": ["Sports"],
         "_espn_note": "College Football Playoff Quarterfinal at the Rose Bowl Presented by Prudential"}
    assert values(d)["event_note"] == "CFP Quarterfinal at the Rose Bowl"  # sponsors out too


def test_the_same_game_elsewhere_gives_its_note():
    f = Formatter(normalize_formats(None), "UTC")
    game = lambda sub, start=T0, **kw: ({"title": "College Football", "sub_title": sub, "categories": ["Sports"], **kw}, start)  # noqa: E731
    listings = [
        game("Command Center: Indiana at BYU"),  # ESPNews: says no round
        game("CFP First Round: Indiana at BYU", T0 + 60),  # ESPN
        game("SkyCast+ CFP Opening Round: Indiana at BYU"),  # ESPN2, in other words: its own stay
        game("Indiana at BYU", T0 + 20 * 60),  # starting too far apart: another showing
        game("Ohio State at Indiana"),  # another game
        game("Command Center: Indiana at BYU"),  # not eligible
    ]
    assert f.share_notes(listings, [True] * 5 + [False]) == {0: "CFP First Round"}
    # The main broadcast's note first, whichever comes first.
    alt_first = [game("Indiana at BYU"), game("SkyCast+ CFP Opening Round: Indiana at BYU"), game("CFP First Round: Indiana at BYU")]
    assert f.share_notes(alt_first, [True] * 3) == {0: "CFP First Round"}
    shared = {**listings[0][0], "_shared_note": "CFP First Round", "_espn_note": "College Football Playoff First Round Game"}
    assert f.classify(shared, T0, T0 + 3 * 3600)["id"] == "sports"  # a game, not a show
    assert values(shared)["event_note"] == "CFP First Round" and values(shared)["broadcast_note"] == "Command Center"


def values(d, **kw):
    f = Formatter(normalize_formats(None), "UTC", **kw)
    return f.variables(d, f.classify(d, T0, T0 + 3 * 3600), T0, T0 + 3 * 3600)


def test_listing_or_espn_first():
    d = {"title": "College Football", "sub_title": "Big Ten Championship: Indiana vs. UCLA", "categories": ["Sports"],
         "_espn_note": "Big Ten Championship Game"}
    assert values(d)["event_note"] == "Big Ten Championship"
    assert values(d, event_note_source="espn")["event_note"] == "Big Ten Championship Game"
    plain = {"title": "College Football", "sub_title": "Indiana vs. UCLA", "categories": ["Sports"]}
    assert values({**plain, "_espn_note": "Big Ten Championship Game"})["event_note"] == "Big Ten Championship Game"
    assert values(plain, event_note_source="espn")["event_note"] is None
    assert Formatter(normalize_formats(None), event_note_source="nonsense").event_note_source == "listing"


def test_the_variables_and_when_espn_is_asked():
    assert "event_note" in VARIABLES and "broadcast_note" in VARIABLES
    f = normalize_formats(None)
    assert not Formatter(f).uses("event_note")
    games = next(t for t in f["types"] if t["id"] == "sports")
    games["templates"]["title"] = "{matchup}[ · {event_note}][ ({broadcast_note})]"
    assert validate_formats(f) == []
    assert Formatter(f).uses("event_note")
    out = Formatter(f).format({"title": "College Football", "categories": ["Sports"],
                               "sub_title": "SkyCast - SEC Championship: Texas vs. Georgia"}, T0, T0 + 3 * 3600)
    assert out["title"] == "Texas vs. Georgia · SEC Championship (SkyCast)"


def test_espn_note_for_the_game_on_now(monkeypatch):
    game = espn.Event("1", "football/college-football", T0 - 10 * 60, espn.Team("Georgia Southern Eagles", "Georgia Southern"),
                      espn.Team("Louisiana Tech Bulldogs", "Louisiana Tech"), note="Sun Belt Championship")
    other = espn.Event("2", "football/college-football", T0 - 6 * 86400, game.home, game.away, note="Flex Game: 1/9 or 1/10")
    monkeypatch.setattr(notes.espn, "fetch_day", lambda path, params, day: [game, other])
    finder = NoteFinder()
    d = {"title": "College Football", "sub_title": "Louisiana Tech at Georgia Southern", "categories": ["Sports"]}
    assert finder.note(d, T0, T0 + 3 * 3600) == "Sun Belt Championship"
    assert finder.note(d, T0 + 86400, T0 + 86400 + 3 * 3600) is None  # not on then
    # A TBA game filled from ESPN, or a replay dated from it, carries its game already.
    assert finder.note({**d, "_espn_replay": {"note": "WORLD SERIES"}}, T0, T0 + 3600) == "World Series"
    assert finder.found == 2


def test_a_note_from_the_description():
    from app.formatting.sports import desc_note
    cases = {
        "Last 16.": "Last 16", "Second Round.": "Second Round", "Championship.": "Championship",
        "The 113th Grey Cup Championship. From Nov. 15, 2026.": "113th Grey Cup Championship",
        "The AWA Wiffle Ball All-Star Game. From Rock Hill, S.C.": "AWA Wiffle Ball All-Star Game",
    }
    for desc, want in cases.items():
        assert desc_note(desc) == want, desc
    for desc in ("Local and regional news.", "From Lumen Field in Seattle.", "From Dec. 7, 2026.",
                 "Highlights from the Big Ten Championship.", "2010 FA Cup.", "Hibernian play host to Rangers in the Scottish Premiership.",
                 "The No. 11 Texas Tech Red Raiders meet the No. 2 Utah Utes in the Big 12 Championship Game.", None, ""):
        assert desc_note(desc) is None, desc
    # Only when the title and subtitle give none.
    d = {"title": "2026 FIFA U-17 World Cup", "sub_title": "Serbia U17 vs. France U17", "desc": "Last 16.", "categories": ["Sports"]}
    assert values(d)["event_note"] == "Last 16"
    assert values({**d, "sub_title": "Round of 16: Serbia U17 vs. France U17"})["event_note"] == "Round of 16"
    assert values({**d, "sub_title": "Serbia U17 Training"})["event_note"] is None  # no game, no note
