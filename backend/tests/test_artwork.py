import copy

from app.formatting import artwork
from app.formatting.formats import KNOWN_VARS, THUMB_ICON, Formatter, checks_thumbs, normalize_formats, validate_formats

T0 = 1_796_400_000
GAME = {"title": "NBA Basketball", "sub_title": "Lakers at Celtics", "icon": "http://src/poster.jpg", "categories": ["Sports"]}
BASE = "http://thumbs:3000"


def formats_with(art, type_id="sports", icon=None):
    f = normalize_formats(None)
    for t in f["types"]:
        if t["id"] == type_id:
            t["art"] = art
            if icon is not None:
                t["templates"]["icon"] = icon
    return normalize_formats(f)


def icon(art, d=GAME, **kw):
    return Formatter(formats_with(art, **kw), "UTC", BASE).format(d, T0, T0 + 7200).get("icon")


def test_the_default_setup_makes_the_old_url():
    assert icon(artwork.default_art()) == f"{BASE}/nba/Lakers/Celtics/thumb.png?logo=true&fallback=true"


def test_typed_parts_and_options():
    art = {**artwork.default_art(), "auto": False, "team1": "{home_team}", "team2": "{away_team}",
           "image": "cover", "params": {"aspect": "9-16", "style": 3, "fallback": False, "badge": "#{league|upper}@tr"}}
    assert icon(art) == f"{BASE}/nba/Celtics/Lakers/cover.png?aspect=9-16&style=3&badge=%23NBA@tr&fallback=false"
    # Plain text, and spaces encoded for the URL; no teams is the league's picture.
    art = {**art, "league": "ncaa/basketball", "team1": "Boston College", "team2": "", "params": {}}
    assert icon(art) == f"{BASE}/ncaa/basketball/Boston%20College/cover.png"
    assert icon({**art, "team1": ""}) == f"{BASE}/ncaa/basketball/cover.png"
    # No league: nothing from game-thumbs, so the source's artwork stays.
    assert artwork.build({**art, "league": "{league}"}, {"league": None}) is None
    assert artwork.build(artwork.default_art(), {"thumb_path": None}) is None


def test_logo_options_and_options_for_another_image_dropped():
    art = artwork.normalize({**artwork.default_art(), "image": "logo",
                             "params": {"aspect": "16-9", "size": 512, "trim": False, "variant": "dark", "logo": True}})
    assert "aspect" not in art["params"]
    assert icon(art) == f"{BASE}/nba/Lakers/Celtics/logo.png?logo=true&size=512&trim=false&variant=dark"


def test_own_template_when_the_builder_is_off():
    assert icon(None, icon="https://example.com/{league}.png") == "https://example.com/nba.png"


def test_saved_formats_from_before_the_builder():
    saved = copy.deepcopy(normalize_formats(None))
    for t in saved["types"]:
        t.pop("art", None)
        if t["id"] == "sports_events":
            t["templates"]["icon"] = "https://example.com/{league}.png"  # the user's own
    types = {t["id"]: t for t in normalize_formats(saved)["types"]}
    assert types["sports"]["art"] == artwork.default_art()
    assert types["sports_events"]["art"] is None
    assert types["sports_classics"]["templates"]["icon"] == THUMB_ICON
    assert "art" not in types["movie"] and "art" not in types["sports_shows"]
    # Turned off on purpose stays off.
    assert {t["id"]: t for t in formats_with(None)["types"]}["sports"]["art"] is None


def test_bad_setups_are_reported():
    bad = {**artwork.default_art(), "auto": False, "league": " ", "params": {"style": 7, "logo": "yes"}}
    found = artwork.problems(bad, KNOWN_VARS)
    assert any("league is needed" in p for p in found)
    assert any(p.startswith("style") for p in found) and any(p.startswith("logo") for p in found)
    assert artwork.problems({**artwork.default_art(), "params": {"style": True}}, KNOWN_VARS)
    assert artwork.problems({**artwork.default_art(), "auto": False, "team1": "{nope}"}, KNOWN_VARS)
    assert artwork.problems(artwork.default_art(), KNOWN_VARS) == []
    f = normalize_formats(None)
    f["types"][0]["art"]["params"]["size"] = 300  # normalize drops it for a thumb...
    assert validate_formats(normalize_formats(f)) == []
    f["types"][0]["art"]["params"]["aspect"] = "2-1"  # ...but a wrong value is reported
    assert any("artwork" in p for p in validate_formats(normalize_formats(f)))


def test_a_value_with_a_comma_stays_one_badge():
    art = {**artwork.default_art(), "params": {"badge": "{played}@br"}}
    assert artwork.build(art, {"thumb_path": "nfl/A/B", "played": "Oct 4, 2026"}).endswith("badge=Oct%204%202026@br")
    art["params"]["badge"] = "HD,{played|date:%m/%d/%y}@br"
    assert artwork.build(art, {"thumb_path": "nfl/A/B", "played": "Oct 4, 2026"}).endswith("badge=HD,10%2F04%2F26@br")


def games(f):
    return next(t for t in f["types"] if t["id"] == "sports")


def test_game_thumbs_can_be_turned_off_for_a_type():
    f = normalize_formats(None)
    games(f)["thumbs"] = False
    f = normalize_formats(f)
    fmt = lambda: Formatter(f, "UTC", BASE)  # noqa: E731
    steps = []
    assert fmt().format(GAME, T0, T0 + 7200, steps)["icon"] == "http://src/poster.jpg"
    assert not any(s["r"] == "art" for s in steps)  # the source's picture, as it was
    games(f)["options"]["icon_fallback"] = False
    assert fmt().format(GAME, T0, T0 + 7200).get("icon") is None
    assert games(f)["art"] == artwork.default_art()  # kept for when it's turned on again
    # What isn't used can't keep the formats from being saved, or break a build.
    games(f)["art"]["params"]["badge"] = "{nope}"
    games(f)["templates"]["icon"] = "{nope"
    assert validate_formats(f) == []
    fmt()
    games(f)["thumbs"] = True
    assert validate_formats(f)


def test_game_thumbs_is_only_asked_when_the_answers_are_used():
    def asked(art, icon="", **changes):
        t = {**games(formats_with(art, icon=icon)), **changes}
        return checks_thumbs(t)

    auto = artwork.default_art()
    assert asked(auto)
    assert not asked({**auto, "auto": False})
    assert not asked(auto, thumbs=False)
    assert not asked(auto, options={"include_icon": False})
    assert asked(None, THUMB_ICON) and not asked(None, "{league}/{away_team|url}/{home_team|url}/thumb.png")
    assert not any(checks_thumbs(t) for t in normalize_formats(None)["types"] if t["id"] in ("movie", "sports_shows"))


def test_a_type_saved_before_the_switch():
    def on(art, icon):
        f = formats_with(art, icon=icon)
        for t in f["types"]:
            t.pop("thumbs", None)
        f = normalize_formats(f)
        assert not any("thumbs" in t for t in f["types"] if t["id"] in ("movie", "sports_shows"))
        return games(f)["thumbs"]

    assert on(artwork.default_art(), "") is True
    assert on(None, "https://example.com/{league}.png") is True
    assert on(None, "") is False  # nothing to make artwork from
