from app.formatting import guessing
from app.formatting.formats import Formatter, normalize_formats
from app.formatting.sportsort import SPORTS_TYPES


def _fmt():
    return Formatter(normalize_formats(None))


def _kind(f):
    def kind(d):
        tid = f.classify(d)["id"]
        if tid == "other":
            return "ad" if f.is_ad(d) else "other"
        return "sport" if tid in SPORTS_TYPES else "typed"
    return kind


def _guess(listings, f=None):
    f = f or _fmt()
    return guessing.guess(listings, _kind(f))


def test_same_title_elsewhere():
    out = _guess([
        ("a", {"title": "Family Feud", "categories": ["Series", "Game Show"]}),
        ("b", {"title": "Family Feud"}),
        ("b", {"title": "FBI - Perdition"}),
        ("a", {"title": "FBI", "categories": ["Drama"]}),
    ])
    assert out[1] == (["Series", "Game Show"], guessing.SAME_TITLE)
    assert out[2] == (["Drama"], guessing.SAME_TITLE)
    assert 0 not in out and 3 not in out  # categorized already


def test_same_title_needs_a_clear_majority():
    out = _guess([
        ("a", {"title": "1st Look", "categories": ["News"]}),
        ("a", {"title": "1st Look", "categories": ["Series"]}),
        ("b", {"title": "1st Look"}),
    ])
    assert 2 not in out


def test_known_shows_and_news_titles():
    out = _guess([
        ("a", {"title": "Jeopardy!"}),
        ("a", {"title": "The Young and the Restless"}),
        ("a", {"title": "NewsChannel 8 at 6PM"}),
        ("a", {"title": "10 Tampa Bay at 11pm"}),
        ("a", {"title": "KTVU Mornings on 2"}),
        ("a", {"title": "Front Office Sports Tonight"}),
        ("a", {"title": "Bloom"}),
    ])
    assert out[0] == (["Series", "Game Show"], guessing.KNOWN_SHOW)
    assert out[1][0] == ["Series", "Soap"]
    assert out[2] == (["News"], guessing.NEWS_TITLE)
    assert out[3][0] == out[4][0] == ["News"]
    assert out[5] == (["Sports"], guessing.SPORTS_TITLE_WHY)
    assert 6 not in out


def test_sports_channels():
    games = [("tsn", {"title": f"Team {i} vs. Club {i}", "categories": ["Hockey"]}) for i in range(10)]
    local = [("cbs", {"title": f"Drama {i}", "categories": ["Drama"]}) for i in range(10)]
    local += [("cbs", {"title": f"Game {i}", "categories": ["Football"]}) for i in range(3)]
    out = _guess(games + local + [("tsn", {"title": "SportsCentre"}), ("cbs", {"title": "Bloom"})])
    n = len(games) + len(local)
    assert out[n] == (["Sports"], guessing.SPORTS_CHANNEL)
    assert n + 1 not in out  # a mostly-entertainment channel's unknowns stay unknown


def test_sports_channel_counts_listings_typed_without_categories():
    # Listings with no category are still sport by their title: the channel is a sports channel.
    games = [("sn", {"title": f"NHL Hockey {i}"}) for i in range(10)]
    out = _guess(games + [("sn", {"title": "Sportsnet Central"})])
    assert out[len(games)][0] == ["Sports"]


def test_placeholders_stay_in_other():
    games = [("sn", {"title": f"G{i}", "categories": ["Hockey"]}) for i in range(10)]
    titles = ["Paid Programming", "SIGN OFF", "Goal Rush is not live right now",
              "No live 4K event currently scheduled"]
    out = _guess(games + [("sn", {"title": t}) for t in titles]
                 + [("x", {"title": "Paid Programming", "categories": ["Series"]}),
                    ("y", {"title": "Paid Programming"})])
    assert not out


def test_guessed_listings_sort_by_the_sports_sorter():
    f = _fmt()
    games = [("tsn", {"title": f"G{i}", "categories": ["Hockey"]}) for i in range(10)]
    rugby = {"title": "Bath Rugby v Bristol Bears"}
    show = {"title": "SportsCentre"}
    out = _guess(games + [("tsn", show), ("tsn", rugby)], f)
    n = len(games)
    assert f.classify({**show, "categories": out[n][0]})["id"] == "sports_shows"
    assert f.classify({**rugby, "categories": out[n + 1][0]}, 0, 7200)["id"] == "sports"


def test_a_guess_must_get_the_listing_out_of_other():
    # "Anthology"-like categories no type knows don't stop the next clue; "Special" stays.
    games = [("tsn", {"title": f"G{i}", "categories": ["Hockey"]}) for i in range(10)]
    out = _guess(games + [("tsn", {"title": "Sportsnet Central", "categories": ["Special"]})])
    assert out[10] == (["Special", "Sports"], guessing.SPORTS_CHANNEL)
    # A same-title guess that would still be Other isn't used: the news title is.
    out = _guess([("a", {"title": "Eyewitness News", "categories": ["Special"]}), ("b", {"title": "Eyewitness News"})])
    assert out[1] == (["News"], guessing.NEWS_TITLE)


def test_paid_programming_spreads_to_every_airing_of_its_title():
    f = _fmt()
    ad = "Under Eye Bags? SOLUTION!"
    out = _guess([
        ("a", {"title": ad, "categories": ["Consumer"]}),
        ("b", {"title": ad, "categories": ["Series"]}),  # another source calls it a series
        ("c", {"title": ad}),
    ], f)
    assert 0 not in out
    assert out[1] == (["Series", "Consumer"], guessing.AD_TITLE)
    assert out[2][0] == ["Consumer"]
    assert f.classify({"title": ad, "categories": out[1][0]})["id"] == "other"


def test_ads_go_to_other_before_any_type():
    f = _fmt()
    t, why = f.classify_why({"title": "Joint Relief Revolution", "categories": ["Series", "Consumer", "Health"]})
    assert t["id"] == "other" and "paid programming" in why
    assert f.classify({"title": "NFL Shopping Special", "categories": ["Shopping"]})["id"] == "other"


def test_description_genres():
    g = guessing.desc_genres
    assert g("Paid programming. (Consumer, Shopping, Variety)") == ["Consumer", "Shopping", "Variety"]
    assert g("Two rivals meet. (sports) - 2026-11-28") == ["Sports"]
    assert g("Jason Bateman; David Sedaris. (talk) - 2026-11-23") == ["Talk"]
    assert g("Highlights of the day. (news) - 2026-12-04") == []  # also on SportsCentre
    assert g("Bolton host Blackburn. (05.12)") == []
    assert g("The finale. (Part 2)") == []
    assert g("With a special guest. (John Smith)") == []
    assert g("No brackets") == g(None) == []
    assert g("A detective... (Crime drama, Action, Thriller)") == ["Crime drama", "Action", "Thriller"]


def test_description_air_date():
    d = guessing.from_description({"title": "x", "desc": "Hornets at Raptors. (Classic sport event, Basketball) - 2026-11-28"})
    assert d["original_air_date"] == "2026-11-28" and d["categories"] == ["Classic sport event", "Basketball"]
    kept = guessing.from_description({"title": "x", "desc": "y (sports) - 2026-11-28", "original_air_date": "2026-11-27"})
    assert kept["original_air_date"] == "2026-11-27"
    assert "original_air_date" not in guessing.from_description({"title": "x", "desc": "Born 2001-01-01"})


def test_a_recent_replay_tagged_classic_is_not_a_classic():
    f = _fmt()
    start = 1_796_000_000  # 2026-11-30
    desc = "The Raptors host the Hornets. (Classic sport event, Basketball) - 2026-11-28"
    d = guessing.from_description({"title": "TSN Raptors in 30 - Hornets vs. Raptors", "desc": desc})
    assert f.classify(d, start, start + 1800)["id"] == "sports_shows"  # condensed replay
    old = guessing.from_description({"title": d["title"], "desc": desc.replace("2026-11-28", "2019-11-28")})
    assert f.classify(old, start, start + 1800)["id"] == "sports_classics"


def test_same_slot_in_another_source_comes_first_for_other_listings():
    rugby = {"title": "Bath Rugby v Bristol", "_aligned": {"categories": ["Sports", "Rugby"], "source": 2}}
    out = _guess([("x", rugby), ("x", {"title": "Bath Rugby v Bristol", "categories": ["Series"]})])
    assert out[0] == (["Sports", "Rugby"], guessing.SAME_SLOT)
    # A listing a type already takes keeps its own categories.
    typed = {"title": "EFL: Bolton v Blackburn", "categories": ["Soccer"], "_aligned": {"categories": ["Sports non-event"]}}
    assert 0 not in _guess([("x", typed)])


def test_animated_sitcoms_and_lifestyle_shows_are_series():
    f = _fmt()
    assert f.classify({"title": "The Simpsons", "categories": ["Animated", "Sitcom"]})["id"] == "series"
    assert f.classify({"title": "Traveler", "categories": ["Travel", "Educational"]})["id"] == "series"
    assert f.classify({"title": "Paw Patrol", "categories": ["Children", "Animated"]})["id"] == "kids"
    assert f.classify({"title": "Gary's Magic Fort", "categories": ["Family"]})["id"] == "kids"


def test_description_genres_fill_only_listings_without_categories():
    d = {"title": "FBI", "desc": "A case. (Crime drama, Action)"}
    assert guessing.from_description(d)["categories"] == ["Crime drama", "Action"]
    assert guessing.from_description({**d, "categories": ["Drama"]})["categories"] == ["Drama"]
    assert guessing.from_description({"title": "x", "desc": "no genres"}) == {"title": "x", "desc": "no genres"}


def test_description_genres_sort_into_types():
    f = _fmt()
    def tid(desc, start=0, stop=1800):
        return f.classify(guessing.from_description({"title": "Saturday Afternoon", "desc": desc}), start, stop)["id"]
    assert tid("x (Crime drama, Action, Thriller)") == "series"
    assert tid("x (Game show, Comedy)") == "series"
    assert tid("x (Anthology)") == "other"  # sport only on a sports channel, or with another sports category
    assert tid("Relive the final. (Classic sport event, Football)") == "sports_classics"
    assert tid("x (Consumer)") == "other"
    assert tid("x (family) - 2023-06-05") == "kids"


def test_tags_and_dates_are_taken_out_of_the_description():
    f = guessing.from_description
    assert f({"title": "x", "desc": "Paid programming. (Consumer, Shopping, Variety)"})["desc"] == "Paid programming."
    d = f({"title": "x", "desc": "Two rivals meet. (sports) - 2026-11-28"})
    assert d["desc"] == "Two rivals meet." and d["original_air_date"] == "2026-11-28"
    assert f({"title": "x", "desc": "Highlights. (news) - 2026-12-04"})["desc"] == "Highlights."  # not used, still cut
    assert f({"title": "x", "desc": "Bolton host Blackburn. (05.12)"})["desc"] == "Bolton host Blackburn."
    assert f({"title": "x", "desc": "The finale. (Part 2)"})["desc"] == "The finale. (Part 2)"
    assert "desc" not in f({"title": "x", "desc": "(Consumer)"})
    # A listing with its own categories still loses the tags from its text.
    d = f({"title": "x", "desc": "A case. (Crime drama)", "categories": ["Drama"]})
    assert d == {"title": "x", "desc": "A case.", "categories": ["Drama"]}


def test_generic_shows_on_a_sports_channel_are_sport():
    games = [("fs1", {"title": f"G{i}", "categories": ["Football"]}) for i in range(10)]
    shows = [("fs1", {"title": "The Herd With Colin Cowherd", "categories": ["Series"]}) for _ in range(12)]
    cooking = ("fs1", {"title": "TrueSouth", "categories": ["Series", "Travel", "Cooking"]})
    local = [("cbs", {"title": f"Game {i}", "categories": ["Football"]}) for i in range(12)]
    local += [("cbs", {"title": f"Drama {i}", "categories": ["Crime drama"]}) for i in range(10)]
    local += [("cbs", {"title": "CBS Mornings", "categories": ["News"]})]
    out = _guess(games + shows + [cooking] + local)
    n = len(games)
    assert out[n] == (["Series", "Sports"], guessing.SPORTS_CHANNEL)  # generic shows don't lower the share
    assert n + len(shows) not in out  # a cooking show is what it says
    assert len(out) == len(shows)  # nothing on the local station
    f = _fmt()
    assert f.classify({"title": "The Herd With Colin Cowherd", "categories": out[n][0]})["id"] == "sports_shows"


def test_classic_categories_arent_borrowed_by_title():
    # Sky's replays of "Premier League" are classics; the live game, sent bare by another source
    # under the same title, takes their other categories but not that one.
    f = _fmt()
    replay = {"title": "Premier League", "categories": ["Sports", "Sports event", "Classic Sport Event", "Soccer"]}
    listings = [("a", replay), ("a", dict(replay)), ("b", {"title": "Premier League"})]
    out = guessing.guess(listings, _kind(f), f.sorter.cats["sports_classics"])
    assert out[2] == (["Sports", "Sports event", "Soccer"], guessing.SAME_TITLE)
    # Without the per-airing list it would have been borrowed whole.
    assert "Classic Sport Event" in _guess(listings, f)[2][0]


def test_a_news_channels_bare_listings_are_news():
    f = _fmt()
    listings = [("aaj", {"title": "आज सुबह", "sub_title": "x", "episode": 3}), ("aaj", {"title": "A Film", "categories": ["Movie"]}),
                ("star", {"title": "आज सुबह 2", "episode": 3}), ("star", {"title": "10 मिनट 50 ख़बर"}), ("star", {"title": "खबरदार"})]
    out = guessing.guess(listings, _kind(f), news_channels={"aaj"})
    assert out == {0: (["News"], guessing.NEWS_CHANNEL_WHY), 3: (["News"], guessing.NEWS_TITLE)}


def test_which_channels_are_news_channels():
    yes = ["Aaj Tak", "NDTV 24x7", "Republic TV", "US: Fox News HD", "Sky News", "ABC News AU", "CNN International"]
    no = ["Fox Sports News HD", "ESPNews", "Newsmax Sports", "Colors HD", "FOX 25", "Sony SAB HD"]
    assert [n for n in yes + no if guessing.NEWS_CHANNEL.search(n)] == yes


def test_an_anthology_on_a_sports_channel_is_sport():
    games = [("espn", {"title": f"G{i}", "categories": ["Hockey"]}) for i in range(10)]
    out = _guess(games + [("espn", {"title": "Plays of the Month", "categories": ["Series", "Anthology"]})])
    assert out[10] == (["Series", "Anthology", "Sports"], guessing.SPORTS_CHANNEL)
