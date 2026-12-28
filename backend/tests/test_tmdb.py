"""TMDB: matching rules, filling listings, the cache and the build stage, with a fake TMDB."""

import pytest

from app.metadata import enrich, matching, tmdb
from app.metadata.enrich import Enricher, Options, fill
from app.metadata.tmdb import Tmdb, TmdbKeyError

SHOWS = {
    1: {"id": 1, "name": "The Office", "original_name": "The Office", "first_air_date": "2005-03-24",
        "origin_country": ["US"], "popularity": 90, "poster_path": "/office.jpg", "backdrop_path": "/office-wide.jpg",
        "overview": "A mockumentary.", "genres": [{"name": "Comedy"}], "vote_average": 8.6, "vote_count": 3000,
        "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-14"}]},
        "credits": {"cast": [{"name": "Steve Carell"}, {"name": "Rainn Wilson"}]},
        "seasons": [{"season_number": 0, "air_date": "2005-01-01", "episode_count": 2},
                    {"season_number": 1, "air_date": "2005-03-24", "episode_count": 6},
                    {"season_number": 2, "air_date": "2005-09-20", "episode_count": 22}]},
    2: {"id": 2, "name": "The Office", "original_name": "The Office", "first_air_date": "2001-07-09",
        "origin_country": ["GB"], "popularity": 40, "poster_path": "/uk.jpg", "overview": "Slough.",
        "genres": [{"name": "Comedy"}], "seasons": []},
    3: {"id": 3, "name": "Local Gardens", "original_name": "Local Gardens", "first_air_date": "2019-01-01",
        "origin_country": ["US"], "popularity": 2, "poster_path": "/gardens.jpg", "overview": "Gardening.",
        "genres": [{"name": "Reality"}, {"name": "Family"}], "seasons": []},
    4: {"id": 4, "name": "The Equalizer", "original_name": "The Equalizer", "first_air_date": "1985-09-18",
        "last_air_date": "1989-08-24", "in_production": False, "origin_country": ["US"], "popularity": 47,
        "overview": "Robert McCall.", "genres": [{"name": "Crime"}], "seasons": []},
    5: {"id": 5, "name": "The Equalizer", "original_name": "The Equalizer", "first_air_date": "2021-02-07",
        "last_air_date": "2025-05-18", "in_production": True, "origin_country": ["US"], "popularity": 35,
        "overview": "Robyn McCall.", "genres": [{"name": "Crime"}], "seasons": []},
    6: {"id": 6, "name": "Karamo Show", "original_name": "Karamo Show", "first_air_date": "2022-09-12",
        "origin_country": ["US"], "popularity": 10, "overview": "Karamo talks.", "genres": [{"name": "Talk"}], "seasons": []},
    7: {"id": 7, "name": "Die Hard", "original_name": "جان سخت", "original_language": "fa", "first_air_date": "2024-01-01",
        "origin_country": ["IR"], "popularity": 2, "overview": "Not the film.", "seasons": []},
    8: {"id": 8, "name": "SC+", "original_name": "SC+", "first_air_date": "2025-01-01", "origin_country": ["US"],
        "popularity": 1, "overview": "Short clips.", "seasons": []},
    20: {"id": 20, "name": "Comics Unleashed", "original_name": "Comics Unleashed", "first_air_date": "2006-01-01",
         "origin_country": ["US"], "popularity": 3, "overview": "Stand-up hosted by Byron Allen.", "genres": [{"name": "Comedy"}], "seasons": []},
    21: {"id": 21, "name": "Justice for All", "first_air_date": "1995-01-01", "origin_country": ["US"], "popularity": 2,
         "overview": "One.", "seasons": []},
    22: {"id": 22, "name": "Justice for All", "first_air_date": "2020-01-01", "origin_country": ["US"], "popularity": 1,
         "overview": "Two.", "seasons": []},
    24: {"id": 24, "name": "Taste Buds", "first_air_date": "2008-09-01", "origin_country": ["CA"], "popularity": 1,
         "overview": "A kids cooking show.", "seasons": []},
    23: {"id": 23, "name": "Foul Play with Anthony Davis", "first_air_date": "2026-01-01", "origin_country": ["US"],
         "popularity": 1, "overview": "Basketball talk.", "seasons": []},
    30: {"id": 30, "name": "Rockin' New Year", "first_air_date": "1972-12-31", "last_air_date": "2025-12-31", "in_production": True,
         "origin_country": ["US"], "popularity": 9, "overview": "Live from Times Square.", "seasons": []},
    31: {"id": 31, "name": "Great Bake Off", "first_air_date": "2010-08-17", "last_air_date": "2016-10-26", "in_production": False,
         "origin_country": ["GB"], "popularity": 13, "overview": "On the BBC.", "seasons": [], "aka": [("US", "Great Baking Show")]},
    32: {"id": 32, "name": "Great Bake Off", "first_air_date": "2017-08-29", "last_air_date": "2026-11-25", "in_production": True,
         "origin_country": ["GB"], "popularity": 10, "overview": "On Channel 4.", "seasons": [],
         "aka": [("US", "Great Baking Show"), ("FR", "Le Grand Gateau")]},
    33: {"id": 33, "name": "Court with Cristina Perez", "first_air_date": "2012-09-17", "origin_country": ["US"],
         "popularity": 1, "overview": "Small claims.", "seasons": []},
    34: {"id": 34, "name": "Tales of Ladybug and Cat", "original_language": "fr", "first_air_date": "2015-10-19",
         "origin_country": ["FR"], "popularity": 99, "overview": "Two teenagers in Paris.", "seasons": []},
    9: {"id": 9, "name": "Morning Report", "original_name": "Morning Report", "first_air_date": "2010-01-01",
        "origin_country": ["US"], "popularity": 3, "overview": "The news.", "genres": [{"name": "News"}], "seasons": []},
}
SEASONS = {
    (1, 1): [{"season_number": 1, "episode_number": 1, "name": "Pilot", "overview": "The pilot.", "air_date": "2005-03-24",
              "still_path": "/pilot.jpg"},
             {"season_number": 1, "episode_number": 2, "name": "Diversity Day", "overview": "Diversity training.",
              "air_date": "2005-03-29", "still_path": "/dd.jpg"}],
    (1, 2): [{"season_number": 2, "episode_number": 1, "name": "The Dundies", "overview": "Awards night.",
              "air_date": "2005-09-20", "still_path": None}],
}
MOVIES = {
    10: {"id": 10, "title": "Halloween", "original_title": "Halloween", "release_date": "1978-10-25", "popularity": 30,
         "poster_path": "/h78.jpg", "overview": "Michael escapes.", "genres": [{"name": "Horror"}],
         "vote_average": 7.5, "vote_count": 5000, "production_countries": [{"iso_3166_1": "US"}],
         "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": "R"}]}]},
         "credits": {"cast": [{"name": "Jamie Lee Curtis"}], "crew": [{"name": "John Carpenter", "job": "Director"}]}},
    11: {"id": 11, "title": "Halloween", "original_title": "Halloween", "release_date": "2018-10-19", "popularity": 60,
         "poster_path": "/h18.jpg", "overview": "Forty years later.", "genres": [{"name": "Horror"}]},
    12: {"id": 12, "title": "Die Hard", "original_title": "Die Hard", "release_date": "1988-07-15", "popularity": 23,
         "original_language": "en", "overview": "John McClane.", "genres": [{"name": "Action"}], "runtime": 132},
    13: {"id": 13, "title": "Rudolph the Red-Nosed Reindeer", "release_date": "1964-12-06", "popularity": 9,
         "original_language": "en", "overview": "A reindeer with a shiny nose.", "genres": [{"name": "Family"}],
         "runtime": 47},
}


class FakeTmdb:
    def __init__(self):
        self.calls = []

    def __call__(self, path, params):
        self.calls.append(path)
        parts = path.strip("/").split("/")
        if parts[0] == "search":
            q = params["query"].lower()
            table = SHOWS if parts[1] == "tv" else MOVIES
            found = [r for r in table.values() if q in (r.get("name") or r.get("title")).lower()
                     or any(q in n.lower() for _, n in r.get("aka", []))]
            if parts[1] == "movie" and params.get("year"):
                found = [r for r in found if r["release_date"].startswith(str(params["year"]))]
            return {"results": found}
        if parts[0] == "tv" and len(parts) == 2:
            return SHOWS.get(int(parts[1]))
        if parts[0] == "tv" and parts[2] == "alternative_titles":
            return {"results": [{"iso_3166_1": c, "title": n} for c, n in SHOWS[int(parts[1])].get("aka", [])]}
        if parts[0] == "tv" and parts[2] == "season":
            return {"episodes": SEASONS.get((int(parts[1]), int(parts[3])), [])}
        if parts[0] == "movie":
            return MOVIES.get(int(parts[1]))
        if parts[0] == "authentication":
            return {"success": True}
        raise AssertionError(path)


@pytest.fixture(autouse=True)
def fresh_cache():
    tmdb.clear_cache()
    yield
    tmdb.clear_cache()


def run(listings, types, opts=None, pins=None, fake=None, classify=None, span=None):
    fake = fake or FakeTmdb()
    api = Tmdb("k" * 32, "en-US", get=fake)
    e = Enricher(api, opts or Options(enabled=True, key="k"), pins)
    out = e.run(listings, classify=classify or (lambda i, d: types[i]), is_skipped=lambda d: False,
                sports_types={"sports_shows"}, span=span)
    return out, e, fake


# ------------------------------------------------------------------ matching


def test_names_compare_without_case_accents_punctuation_or_the():
    assert matching.norm("Grey’s Anatomy!") == matching.norm("greys anatomy")
    assert matching.norm("Law & Order") == matching.norm("Law and Order")
    assert matching.norm("The Office") == "office"
    assert matching.norm("Pokémon") == "pokemon"


def test_title_tags_give_year_and_country():
    assert matching.split_title("Shameless (2011)") == ("Shameless", 2011, None)
    assert matching.split_title("The Office (US)") == ("The Office", None, "US")
    assert matching.split_title("Doctor Who (UK) (2005)") == ("Doctor Who", 2005, "GB")
    assert matching.split_title("Movie Night (HD)") == ("Movie Night (HD)", None, None)


def test_pick_needs_the_same_name_and_prefers_the_region_then_popularity():
    cands = [{"id": 1, "name": "The Office", "year": 2005, "countries": ["US"], "popularity": 10},
             {"id": 2, "name": "The Office", "year": 2001, "countries": ["GB"], "popularity": 50},
             {"id": 3, "name": "The Office Mixtape", "year": 2020, "countries": ["US"], "popularity": 99}]
    assert matching.pick(cands, "The Office", "tv")["id"] == 1  # the guide's region beats popularity
    assert matching.pick(cands, "The Office", "tv", country="GB")["id"] == 2
    assert matching.pick(cands, "The Office", "tv", year=2001)["id"] == 2
    assert matching.pick(cands, "Office Mixtape", "tv")["id"] == 3
    assert matching.pick(cands, "The Offices", "tv") is None  # close isn't enough
    assert matching.pick(cands, "The Office", "tv", year=1999) is None


def test_a_movies_year_may_be_one_off():
    cands = [{"id": 10, "name": "Halloween", "year": 1978, "popularity": 1}]
    assert matching.pick(cands, "Halloween", "movie", year=1979)["id"] == 10
    assert matching.pick(cands, "Halloween", "movie", year=1981) is None


def test_generic_episode_names_are_ignored():
    for name in ("Episode 12", "Ep 3", "Part 2", "17", ""):
        assert matching.generic_episode_name(name)
    assert not matching.generic_episode_name("Diversity Day")
    # TMDB names daily soaps' episodes by their air date: "S54E51 · Monday, December 21, 2026".
    for name in ("Monday, December 21, 2026", "December 21, 2026", "Dec. 21, 2026", "Thu Dec 24 2026",
                 "21 December 2026", "12/21/2026", "12-21-26", "2026-12-21"):
        assert matching.generic_episode_name(name), name
    for name in ("December 1941", "Monday Night Football", "May 21, 2026: A Retrospective", "The Day of the Doctor"):
        assert not matching.generic_episode_name(name), name


def test_season_choice_by_date():
    seasons = [{"number": 1, "air_date": "2005-03-24"}, {"number": 2, "air_date": "2005-09-20"},
               {"number": 3, "air_date": "2006-09-21"}]
    assert matching.seasons_for_date(seasons, "2006-01-12") == [2, 1]
    assert matching.seasons_newest_first(seasons + [{"number": 0}]) == [3, 2, 1, 0]


# ------------------------------------------------------------------ filling


def test_episode_by_numbers_fills_the_gaps_only():
    d = {"title": "The Office", "season": 1, "episode": 2, "desc": "Michael's training day.", "categories": ["Sitcom"]}
    out, e, _ = run([d], ["series"])
    data, filled = out[0]
    assert data["sub_title"] == "Diversity Day"
    assert data["desc"] == "Michael's training day."  # the source's plot stays
    assert data["original_air_date"] == "2005-03-29"
    assert data["categories"] == ["Sitcom"]  # has categories, not headed for Other: unchanged
    assert data["rating"] == "TV-14" and data["rating_system"] == "VCHIP"
    assert data["star_rating"] == "8.6/10"
    assert data["credits"] == {"actor": ["Steve Carell", "Rainn Wilson"]}
    assert data["icon"] == "https://image.tmdb.org/t/p/w500/office.jpg"
    assert data["_tmdb"]["id"] == 1 and data["_tmdb"]["still"].endswith("/dd.jpg")
    assert set(filled) == {"sub_title", "original_air_date", "rating", "star_rating", "credits", "icon"}
    assert e.titles["tv|office"].status == "matched"


def test_episode_found_by_title_gives_its_numbers():
    out, _, _ = run([{"title": "The Office", "sub_title": "The Dundies"}], ["series"])
    data, filled = out[0]
    assert (data["season"], data["episode"]) == (2, 1)
    assert data["desc"] == "Awards night."
    assert filled["season"] == "tmdb"


def test_episode_found_by_first_air_date():
    out, _, _ = run([{"title": "The Office", "original_air_date": "2005-03-24"}], ["series"])
    assert out[0][0]["sub_title"] == "Pilot"


def test_numbers_that_contradict_the_episode_title_are_not_trusted():
    # The source numbers it S01E01 but calls it "Diversity Day": the title wins.
    out, _, _ = run([{"title": "The Office", "season": 1, "episode": 1, "sub_title": "Diversity Day"}], ["series"])
    assert out[0][0]["_tmdb"]["still"].endswith("/dd.jpg")
    assert (out[0][0]["season"], out[0][0]["episode"]) == (1, 1)  # the source's numbers aren't replaced


def test_without_an_episode_the_show_plot_fills_an_empty_description():
    out, _, _ = run([{"title": "The Office"}, {"title": "The Office", "desc": "Tonight: a fire drill."}], ["series", "series"])
    assert out[0][0]["desc"] == "A mockumentary."
    assert out[1][0]["desc"] == "Tonight: a fire drill."


def test_prefer_tmdb_replaces_the_episode_details_but_not_with_the_shows_plot():
    opts = Options(enabled=True, key="k", prefer=True)
    out, _, _ = run([{"title": "The Office", "season": 1, "episode": 2, "sub_title": "Episode 2", "desc": "Short."},
                     {"title": "The Office", "desc": "Tonight: a fire drill."}], ["series", "series"], opts)
    assert out[0][0]["desc"] == "Diversity training." and out[0][0]["sub_title"] == "Diversity Day"
    assert out[1][0]["desc"] == "Tonight: a fire drill."  # no episode matched: the show's plot doesn't replace it


def test_movies_match_with_their_year():
    out, e, _ = run([{"title": "Halloween", "year": 1978}, {"title": "Halloween (2018)", "desc": "Laurie returns."}],
                    ["movie", "movie"])
    assert out[0][0]["desc"] == "Michael escapes." and out[0][0]["rating"] == "R"
    assert out[0][0]["credits"] == {"director": ["John Carpenter"], "actor": ["Jamie Lee Curtis"]}
    assert out[0][0]["categories"] == ["Horror", "Movie"]
    assert out[1][0]["desc"] == "Laurie returns." and out[1][0]["icon"].endswith("/h18.jpg")
    assert set(e.titles) == {"movie|halloween|1978", "movie|halloween|2018"}


def test_genres_take_a_show_out_of_other():
    out, _, _ = run([{"title": "Local Gardens", "categories": ["Local"]}], ["other"])
    assert out[0][0]["categories"] == ["Local", "Reality", "Series"]  # TV's "Family" left out


def test_sports_shows_are_off_by_default_and_never_get_categories():
    out, _, _ = run([{"title": "The Office"}], ["sports_shows"])
    assert out == {}
    out, _, _ = run([{"title": "The Office"}], ["sports_shows"], Options(enabled=True, key="k", types={"sports_shows"}))
    assert "categories" not in out[0][0] and out[0][0]["desc"] == "A mockumentary."


def test_artwork_settings():
    d = {"title": "The Office", "season": 1, "episode": 1, "icon": "http://source/art.png"}
    out, _, _ = run([d], ["series"], Options(enabled=True, key="k", artwork="landscape"))
    assert out[0][0]["icon"] == "http://source/art.png"  # the source has art: kept
    out, _, _ = run([d], ["series"], Options(enabled=True, key="k", artwork="landscape", always_art=True))
    assert out[0][0]["icon"] == "https://image.tmdb.org/t/p/original/pilot.jpg"
    out, _, _ = run([{"title": "The Office"}], ["series"], Options(enabled=True, key="k", artwork="landscape"))
    assert out[0][0]["icon"] == "https://image.tmdb.org/t/p/w780/office-wide.jpg"  # no episode: the backdrop
    out, _, _ = run([{"title": "The Office"}], ["series"], Options(enabled=True, key="k", artwork="none"))
    assert "icon" not in out[0][0] and out[0][0]["_tmdb"]["poster"].endswith("/office.jpg")


def matched(title, tid="series", **data):
    e = run([{"title": title, **data}], [tid])[1]
    t = next(iter(e.titles.values()))
    return t.match and t.match["id"]


def test_yearly_specials_match_without_their_year_or_number():
    assert matched("Rockin' New Year 2027") == matched("The 55th Annual Rockin' New Year") == 30
    assert matched("The Office 2027") is None  # one word left ("The" doesn't count)
    assert matching.without_edition("Space 1999") is matching.without_edition("Local Gardens") is None
    assert matching.without_edition("138th Rose Parade") is None
    assert matching.without_edition("32nd Annual Critics Choice Awards") == "Critics Choice Awards"


def test_a_shows_other_names_count():
    # Two shows have the name: the one on the air then.
    assert matched("Great Baking Show", original_air_date="2012-08-14") == 31
    assert matched("Great Baking Show", original_air_date="2024-10-01") == 32
    assert matched("Great Baking Show", original_air_date="2009-01-01") is None  # neither was
    assert matched("Great Baking Show 2026", original_air_date="2026-10-01") == 32
    assert matched("Le Grand Gateau") is None  # not an English name
    assert matched("Great Baking Contest Show") is None  # not the whole name


def test_a_name_is_searched_without_its_accents():
    assert matched("Court With Cristina Pérez") == 33


def test_dubbed_kids_shows_match():
    assert matched("Tales of Ladybug and Cat", "kids") == 34
    assert matched("Tales of Ladybug and Cat") is None  # only in Kids
    assert matched("Die Hard", "kids") is None  # too short a name to be sure


def test_the_other_ways_are_only_for_titles_not_found():
    fake = FakeTmdb()
    run([{"title": "Local Gardens"}], ["series"], fake=fake)
    assert not any("alternative_titles" in c for c in fake.calls)


def test_your_fixes_win():
    out, e, _ = run([{"title": "The Office"}], ["series"], pins={"tv|office": {"id": 2, "media": "tv"}})
    assert out[0][0]["desc"] == "Slough."
    out, e, fake = run([{"title": "The Office"}], ["series"], pins={"tv|office": {"none": True}})
    assert out == {} and e.titles["tv|office"].status == "skipped" and fake.calls == []


def test_unknown_titles_and_untyped_listings_are_left_alone():
    out, e, _ = run([{"title": "Tampa Bay Tonight"}, {"title": "The Office"}], ["other", "news"])
    assert out == {}
    assert list(e.titles) == ["tv|tampa bay tonight"] and e.titles["tv|tampa bay tonight"].status == "not_found"


def test_one_search_per_show_and_answers_are_cached():
    listings = [{"title": "The Office", "season": 1, "episode": n} for n in (1, 2)] + [{"title": "The Office - Pilot"}]
    _, _, fake = run(listings, ["series"] * 3)
    assert fake.calls.count("/search/tv") == 1 and fake.calls.count("/tv/1/season/1") == 1
    _, _, again = run(listings, ["series"] * 3)
    assert again.calls == []  # all from the cache


def test_a_rejected_key_stops_the_lookups():
    def refuse(path, params):
        raise TmdbKeyError("TMDB turned the API key down")

    out, e, _ = run([{"title": "The Office"}, {"title": "Halloween"}], ["series", "movie"], fake=refuse)
    assert out == {} and "API key" in e.error


def test_options_from_settings():
    o = enrich.options({"tmdb_enabled": True, "tmdb_api_key": "", "tmdb_artwork": "huge"})
    assert not o.enabled and o.artwork == "poster" and o.types == {"movie", "series", "kids", "other"}
    assert enrich.options({"tmdb_enabled": True, "tmdb_api_key": "abc"}).enabled


def test_formatter_offers_the_tmdb_variables():
    from app.formatting.formats import Formatter, normalize_formats

    f = Formatter(normalize_formats(None))
    d = {"title": "The Office", "categories": ["Sitcom"], "_tmdb": {"poster": "P", "backdrop": "B", "still": None, "rating": "8.6"}}
    v = f.variables(d, f.by_id["series"], 0, 1800)
    assert (v["poster"], v["backdrop"], v["still"], v["tmdb_rating"]) == ("P", "B", None, "8.6")


def test_titles_are_saved_and_fixes_kept(tmp_path):
    from app import db
    from app.metadata import store
    from app.models import TmdbTitle

    db.init_engine(f"sqlite:///{tmp_path / 't.db'}")
    _, e, _ = run([{"title": "The Office"}, {"title": "Nowhere Show"}], ["series", "other"])
    with db.session_scope() as s:
        store.record(s, list(e.titles.values()), {"series": "Series", "other": "Other"})
    with db.session_scope() as s:
        office = s.get(TmdbTitle, "tv|office")
        assert (office.status, office.tmdb_id, office.types, office.listings) == ("matched", 1, ["Series"], 1)
        assert s.get(TmdbTitle, "tv|nowhere show").status == "not_found"
        office.pin = {"id": 2, "media": "tv"}
    with db.session_scope() as s:
        assert store.pins(s) == {"tv|office": {"id": 2, "media": "tv"}}
        _, e, _ = run([{"title": "The Office"}], ["series"], pins=store.pins(s))
        store.record(s, list(e.titles.values()), {})
    with db.session_scope() as s:
        row = s.get(TmdbTitle, "tv|office")
        assert row.tmdb_id == 2 and row.pin and store.as_dict(row)["url"] == "https://www.themoviedb.org/tv/2"


def test_plus_counts_and_show_may_be_left_off():
    assert matching.pick([{"id": 8, "name": "SC+"}], "SC", "tv") is None
    assert matching.pick([{"id": 6, "name": "Karamo Show"}], "Karamo", "tv")["id"] == 6
    assert matching.pick([{"id": 6, "name": "The Tamron Hall Show"}], "Tamron Hall", "tv")["id"] == 6


def test_only_the_english_name_in_the_guides_language_counts():
    thai = {"id": 1, "name": "Lost in Kiriwong", "original_name": "Lost In", "language": "th"}
    assert matching.pick([thai], "LOST IN", "tv") is None
    assert matching.pick([{"id": 7, "name": "Die Hard", "language": "fa"}], "Die Hard", "tv") is None
    assert matching.pick([{"id": 7, "name": "Die Hard", "language": "fa"}], "Die Hard", "tv", language="fa")["id"] == 7


def test_the_show_has_to_be_on_the_air_when_the_episode_aired():
    old = {"first_air_date": "1985-09-18", "last_air_date": "1989-08-24", "in_production": False}
    now = {"first_air_date": "2021-02-07", "last_air_date": "2025-05-18", "in_production": True}
    assert not matching.airs_then(old, "2024-10-13", False, "2026-12-04")
    assert matching.airs_then(old, "1987-01-01", False, "2026-12-04")
    assert matching.airs_then(now, "2024-10-13", False, "2026-12-04")
    assert not matching.airs_then(now, "2019-01-01", False, "2026-12-04")  # before it began
    assert not matching.airs_then(old, None, True, "2026-12-04")  # a new episode of a show long over
    assert matching.airs_then(old, None, False, "2026-12-04")  # nothing known: a rerun may be anything


def test_the_equalizer_on_cbs_is_the_new_one():
    out, e, _ = run([{"title": "The Equalizer", "sub_title": "Pulse", "original_air_date": "2024-10-13"}], ["series"])
    assert out[0][0]["desc"] == "Robyn McCall."
    out, e, _ = run([{"title": "The Equalizer", "sub_title": "Unpaid Bills"}], ["series"])
    assert out[0][0]["desc"] == "Robert McCall."  # nothing says when: the more popular one


def test_a_long_listing_in_other_can_be_a_film():
    out, e, _ = run([{"title": "Die Hard"}], ["other"], span=lambda i: (0, 150 * 60))
    assert out[0][0]["desc"] == "John McClane." and out[0][0]["categories"] == ["Action", "Movie"]
    assert e.titles["tv|die hard"].media == "movie"
    out, _, _ = run([{"title": "Die Hard"}], ["other"], span=lambda i: (0, 30 * 60))
    assert out == {}  # half an hour isn't a film, and the Iranian series isn't in English


def test_genres_never_change_a_typed_listings_type():
    def classify(i, d):
        return "news" if "News" in (d.get("categories") or []) else "series"

    out, _, _ = run([{"title": "Morning Report"}], ["series"], classify=classify)
    data, filled = out[0]
    assert "categories" not in data and "categories" not in filled and data["desc"] == "The news."


def test_a_reruns_own_date_isnt_when_it_first_aired():
    # 8 Dec 2026, 20:00 UTC. A rerun "first aired" that day says nothing; a new episode does.
    start = 1796760000
    rerun = {"title": "The Equalizer", "original_air_date": "2026-12-08"}
    out, e, _ = run([rerun], ["series"], span=lambda i: (start, start + 3600))
    assert e.titles["tv|equalizer"].latest is None and out[0][0]["desc"] == "Robert McCall."  # the popular one
    out, e, _ = run([{**rerun, "is_new": True}], ["series"], span=lambda i: (start, start + 3600))
    assert out[0][0]["desc"] == "Robyn McCall."  # still running


def test_the_dates_never_rule_out_the_only_show_by_that_name():
    class OnlyTheOld(FakeTmdb):
        def __call__(self, path, params):
            r = super().__call__(path, params)
            if path == "/search/tv":
                r = {"results": [x for x in r["results"] if x["id"] != 5]}
            return r

    out, _, _ = run([{"title": "The Equalizer", "is_new": True}], ["series"], fake=OnlyTheOld())
    assert out[0][0]["desc"] == "Robert McCall."  # TMDB says it ended; the listing says new: the name decides


def test_shorter_names_to_try():
    assert matching.shorter_names("Comics Unleashed With Byron Allen") == ["Comics Unleashed"]
    assert matching.shorter_names("Foul Play With Anthony Davis: Shorts") == ["Foul Play With Anthony Davis", "Foul Play"]
    assert matching.shorter_names("Live With Passion!") == []  # "Live" alone says nothing
    assert matching.shorter_names("The Office") == []


def test_a_show_found_without_its_host_or_subtitle():
    out, _, _ = run([{"title": "Comics Unleashed With Byron Allen"}, {"title": "Foul Play With Anthony Davis: Shorts"}],
                    ["series", "series"])
    assert out[0][0]["desc"] == "Stand-up hosted by Byron Allen." and out[1][0]["desc"] == "Basketball talk."


def test_a_shorter_name_has_to_be_the_only_show_called_that():
    out, e, _ = run([{"title": "Justice for All With Judge Cristina Pérez"}], ["series"])
    assert out == {} and e.titles["tv|justice for all with judge cristina perez"].status == "not_found"


def test_a_special_tmdb_files_as_a_film_fits_its_slot():
    rudolph = {"title": "Rudolph the Red-Nosed Reindeer"}
    out, e, _ = run([rudolph], ["kids"], span=lambda i: (0, 3600))
    assert out[0][0]["desc"] == "A reindeer with a shiny nose." and e.titles["tv|rudolph the red nosed reindeer"].media == "movie"
    out, _, _ = run([rudolph], ["kids"], span=lambda i: (0, 30 * 60))
    assert out == {}  # 47 minutes doesn't fit half an hour
    out, _, _ = run([{**rudolph, "sub_title": "Part 1"}], ["kids"], span=lambda i: (0, 3600))
    assert out == {}  # an episode of something: not a film


def test_a_show_found_without_its_host_has_to_name_them():
    assert matching.host("Comics Unleashed With Byron Allen") == "Byron Allen"
    assert matching.host("Foul Play With Anthony Davis: Shorts") == "Anthony Davis"
    out, e, _ = run([{"title": "Taste Buds With Stephanie"}], ["series"])
    assert out == {} and e.titles["tv|taste buds with stephanie"].status == "not_found"


def test_a_film_with_no_description_isnt_trusted(monkeypatch):
    monkeypatch.setitem(MOVIES, 13, {**MOVIES[13], "overview": ""})
    out, _, _ = run([{"title": "Rudolph the Red-Nosed Reindeer"}], ["kids"], span=lambda i: (0, 3600))
    assert out == {}


def test_a_film_for_a_tv_title_has_to_be_the_only_one_that_fits(monkeypatch):
    other = {**MOVIES[13], "id": 14, "release_date": "1990-01-01", "overview": "Another one.", "runtime": 50}
    monkeypatch.setitem(MOVIES, 14, other)
    out, _, _ = run([{"title": "Rudolph the Red-Nosed Reindeer"}], ["kids"], span=lambda i: (0, 3600))
    assert out == {}


def test_show_and_episode_in_the_title_are_split():
    # Local stations: "Show - Episode". Found by its name, the episode gives its numbers.
    out, _, _ = run([{"title": "The Office - The Dundies"},
                     {"title": "The Office - Diversity Day", "season": 1, "episode": 2},
                     {"title": "The Office - Diversity Day", "sub_title": "Diversity Day"},
                     {"title": "The Office - Part One", "sub_title": "Something else"}], ["series"] * 4)
    data, filled = out[0]
    assert (data["title"], data["sub_title"], data["season"], data["episode"]) == ("The Office", "The Dundies", 2, 1)
    assert filled["title"] == "tmdb"
    assert (out[1][0]["title"], out[1][0]["sub_title"]) == ("The Office", "Diversity Day")
    assert (out[2][0]["title"], out[2][0]["sub_title"]) == ("The Office", "Diversity Day")  # said once
    assert out[3][0]["title"] == "The Office - Part One"  # a subtitle of its own: both kept


def test_split_episode():
    assert matching.split_episode("9-1-1 - Holy Mother of God", None) == ("9-1-1", "Holy Mother of God")
    assert matching.split_episode("Judge Judy - Dud Truck; Snafu", "Dud Truck | Snafu") == ("Judge Judy", "Dud Truck; Snafu")
    assert matching.split_episode("Divorce Court - A vs. B", "A vs. B (Part 2)") == ("Divorce Court", "A vs. B")
    assert matching.split_episode("9-1-1", None) is None
    assert matching.split_episode("Show - A", "B") is None
