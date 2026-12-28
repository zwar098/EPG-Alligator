"""Game notes without results or memos, and sponsors out of notes and the sports types' text."""

from app.formatting.formats import Formatter, normalize_formats, validate_formats
from app.formatting import notetext
from app.formatting.notetext import Sponsors, clean

T0 = 1_796_400_000


def test_results_and_memos_are_dropped():
    cases = {
        "Liverpool win 6-5 on penalties": None,
        "2nd Leg - Aston Villa advance 1-0 on aggregate": "2nd Leg",
        "2nd Leg - Tied on aggregate - CHA advance 4-3 on penalties": "2nd Leg",
        "Doubleheader - Game 1 - Makeup from July 18": "Doubleheader - Game 1",
        "Doubleheader - Game 1 – Makeup from June 6": "Doubleheader - Game 1",
        "NBA Cup - Semifinals - May be played on Dec. 9": "NBA Cup - Semifinals",
        "Rain - Makeup date Aug 29": None, "Flex Game: 1/9 or 1/10": None,
        "109": None, "AT TOKYO": None, "DAY/NIGHT DH": None,
        "WORLD SERIES - GAME 7": "World Series - Game 7", "ALCS": "ALCS",
        "Time TBD; NBA Cup - Quarterfinals": "NBA Cup - Quarterfinals",
        "Big 5 Classic - Fifth Place Game": "Big 5 Classic - Fifth Place Game",
        "Players Era 16 - Championship": "Players Era 16 - Championship",
    }
    for note, want in cases.items():
        assert clean(note) == want, note
    assert clean(None) is None


def test_sponsors_out_of_notes():
    s = Sponsors()
    cases = {
        "Edward Jones Big 12 Championship": "Big 12 Championship",
        "Allstate SEC Women's Volleyball Tournament - Championship": "SEC Women's Volleyball Tournament - Championship",
        "College Football Playoff National Championship Presented by AT&T": "College Football Playoff National Championship",
        "College Football Playoff Semifinal at the Chick-fil-A Peach Bowl": "College Football Playoff Semifinal at the Peach Bowl",
        "Jimmy V Women's Classic presented by Modelo": "Jimmy V Women's Classic",
        "AutoZone Liberty Bowl": "Liberty Bowl", "Cricket Celebration Bowl": "Celebration Bowl",
        "Iowa Corn Cy-Hawk Series": "Cy-Hawk Series", "Baha Mar Nassau Championship": "Nassau Championship",
        "Freedom Mortgage Military Bowl": "Military Bowl", "The Onion Holiday Bowl": "Holiday Bowl",
        "Old El Paso Sun Bowl": "Sun Bowl", "Liberty Mutual Music City Bowl": "Music City Bowl",
        "JLab Birmingham Bowl": "Birmingham Bowl", "AWM New Orleans Bowl": "New Orleans Bowl",
        "T. Rowe Price ACC Tournament": "ACC Tournament", "State Farm Champions Classic": "Champions Classic",
        "BKT United Rugby Championship": "United Rugby Championship", "NTT IndyCar Series": "IndyCar Series",
        "TotalEnergies CAF Confederation Cup": "CAF Confederation Cup", "Genesis Scottish Open": "Scottish Open",
        "Audi FIS Ski World Cup": "FIS Ski World Cup",
        # Another event without its sponsor, so kept.
        "BMW PGA Championship": "BMW PGA Championship", "State Farm Stadium": "State Farm Stadium",
        # Only a sponsor and a generic word: kept whole. The sport isn't a sponsor.
        "Bad Boy Mowers Series": "Bad Boy Mowers Series", "ReliaQuest Bowl": "ReliaQuest Bowl",
        "Cricket World Cup": "Cricket World Cup", "Big Ten Championship": "Big Ten Championship",
    }
    for note, want in cases.items():
        assert s.note(note) == want, note
    assert Sponsors([*notetext.default_lines(), "Acme Insurance"]).note("Acme Insurance Holiday Classic") == "Holiday Classic"


def test_sponsors_out_of_text():
    s = Sponsors()
    assert s.text("Burnley host Preston at Turf Moor in the Sky Bet Championship.") == \
        "Burnley host Preston at Turf Moor in the EFL Championship."
    assert s.text("Gallagher Premiership Rugby: Bath v Saracens") == "Premiership Rugby: Bath v Saracens"
    assert s.text("the final of the Sky Bet League 2 play-offs") == "the final of the EFL League Two play-offs"
    assert s.text("Allstate Sugar Bowl: Ohio State vs. Georgia") == "Sugar Bowl: Ohio State vs. Georgia"
    assert s.text("The Rose Bowl Game presented by Prudential, where Ohio State meets Oregon.") == \
        "The Rose Bowl Game, where Ohio State meets Oregon."
    for same in ("A show hosted by Rich Eisen and friends.", "Live at Capital One Arena tonight.",
                 "a first-rate Arsenal side", "Emirates Stadium"):
        assert s.text(same) == same


def fmt(**kw):
    f = normalize_formats(None)
    games = next(t for t in f["types"] if t["id"] == "sports")
    games["templates"]["sub_title"] = "{matchup}[ · {event_note}]"
    games["templates"]["desc"] = "{desc}"
    assert validate_formats(f) == []
    return Formatter(f, "UTC", **kw)


def test_the_formatter_and_its_setting():
    d = {"title": "College Football", "sub_title": "Texas Tech vs. Utah", "categories": ["Sports"],
         "desc": "The Allstate Sugar Bowl decides it.", "_espn_note": "Edward Jones Big 12 Championship"}
    out = fmt().format(d, T0, T0 + 3 * 3600)
    assert (out["sub_title"], out["desc"]) == ("Texas Tech vs. Utah · Big 12 Championship", "The Sugar Bowl decides it.")
    out = fmt(drop_sponsors=False).format(d, T0, T0 + 3 * 3600)
    assert (out["sub_title"], out["desc"]) == ("Texas Tech vs. Utah · Edward Jones Big 12 Championship",
                                               "The Allstate Sugar Bowl decides it.")
    # Results never show, sponsors kept or not.
    played = {"title": "EFL Cup Football", "sub_title": "Round 4: Liverpool v Chelsea", "categories": ["Sports"],
              "_espn_note": "Liverpool win 6-5 on penalties"}
    assert fmt(event_note_source="espn", drop_sponsors=False).format(played, T0, T0 + 3 * 3600)["sub_title"] == \
        "Liverpool v Chelsea · Round 4"


def test_only_sports_listings_lose_sponsors():
    game = {"title": "Sky Bet Championship", "sub_title": "Leeds v Hull", "categories": ["Sports"],
            "desc": "The Allstate Sugar Bowl decides it."}
    out = fmt().format(game, T0, T0 + 2 * 3600)
    assert out["title"].startswith("EFL Championship") and out["desc"] == "The Sugar Bowl decides it."
    talk = {"title": "Jimmy Kimmel Live!", "categories": ["Talk"], "desc": "Jimmy Kimmel Live from the Sky Bet Championship."}
    out = fmt().format(talk, T0, T0 + 3600)
    assert (out["title"], out["desc"]) == (talk["title"], talk["desc"])


def test_saved_nosponsor_filters_are_dropped():
    f = normalize_formats({"types": [{"id": "sports", "templates": {
        "title": "{league_title|nosponsor}[ - {event_note}]", "desc": "{desc | nosponsor||title}"}}]})
    games = next(t for t in f["types"] if t["id"] == "sports")
    assert games["templates"]["title"] == "{league_title}[ - {event_note}]"
    assert games["templates"]["desc"] == "{desc||title}"
    assert validate_formats(f) == []


def test_the_list_as_lines():
    lines = notetext.default_lines()
    assert "Allstate" in lines and "Sky Bet Championship = EFL Championship" in lines
    assert notetext.line("  Sky Bet   Championship=EFL Championship ") == "Sky Bet Championship = EFL Championship"
    assert notetext.line("Foo =") is None and notetext.line("   ") is None
    assert notetext.bad_lines("Allstate\n= Bar\n\nFoo = Baz") == ["= Bar"]


def test_only_changes_are_saved():
    text = "\n".join(l for l in notetext.default_lines() if l not in ("Allstate", "Carabao Cup = EFL Cup"))
    changes = notetext.changes_from_text(text + "\nAcme Insurance\nAllstate ")  # back again, with a stray space
    assert changes == {"removed": ["Carabao Cup = EFL Cup"], "added": ["Acme Insurance"]}
    lines = notetext.sponsor_lines({"sponsor_changes": changes})
    assert "Carabao Cup = EFL Cup" not in lines and lines[-1] == "Acme Insurance"
    s = Sponsors(lines)
    assert s.text("Carabao Cup: Arsenal v Spurs") == "Carabao Cup: Arsenal v Spurs"  # removed: kept
    assert s.text("Acme Insurance Holiday Classic") == "Holiday Classic"
    assert s.text("acme insurance Holiday Classic") == "acme insurance Holiday Classic"  # capitals count


def test_new_built_in_sponsors_reach_the_user(monkeypatch):
    changes = {"removed": ["Allstate"], "added": []}
    monkeypatch.setattr(notetext, "BRANDS", [*notetext.BRANDS, "Newco"])
    lines = notetext.sponsor_lines({"sponsor_changes": changes})
    assert "Newco" in lines and "Allstate" not in lines


def test_old_own_sponsors_carry_over():
    lines = notetext.sponsor_lines({"sponsor_changes": None, "own_sponsors": "Acme Insurance, Big Burger"})
    assert lines[-2:] == ["Acme Insurance", "Big Burger"] and "Allstate" in lines
    assert notetext.sponsor_lines({}) == notetext.default_lines()


def test_an_empty_list_drops_nothing():
    assert Sponsors([]).text("Allstate Sugar Bowl at Capital One Arena") == "Allstate Sugar Bowl at Capital One Arena"
