from pathlib import Path

from app.sources.xmltv_parser import parse_file, parse_onscreen, parse_xmltv_ns, parse_xmltv_time

SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="espn.us"><display-name>ESPN</display-name><display-name>ESPN HD</display-name>
    <icon src="http://x/espn.png"/></channel>
  <channel id="cnn.us"><display-name>CNN</display-name></channel>
  <programme start="20261203180000 +0000" stop="20261203190000 +0000" channel="espn.us">
    <title lang="fr">Le Football</title><title lang="en">NFL Football</title>
    <sub-title>Bills at Chiefs</sub-title>
    <desc>Short.</desc><desc>A much longer description of the game.</desc>
    <category>Sports</category><category>Football</category><category>Sports</category>
    <episode-num system="xmltv_ns">2.4.0/1</episode-num>
    <date>20261203</date>
    <live/><new/>
    <icon src="http://x/game.png"/>
  </programme>
  <programme start="20261203130000 -0500" stop="20261203140000 -0500" channel="espn.us">
    <title>SportsCenter</title>
    <episode-num system="onscreen">S12E34</episode-num>
    <previously-shown start="20200101"/>
  </programme>
  <programme start="20261203180000 +0000" stop="20261203190000 +0000" channel="cnn.us">
    <title>News</title>
  </programme>
</tv>"""


def test_time_parsing():
    assert parse_xmltv_time("20261203180000 +0000") == parse_xmltv_time("20261203130000 -0500")
    assert parse_xmltv_time("20261203180000") == parse_xmltv_time("20261203180000 +0000")
    assert parse_xmltv_time("20261203180000 +0000", offset_minutes=60) == parse_xmltv_time("20261203170000 +0000")
    assert parse_xmltv_time("garbage") is None


def test_episode_parsing():
    assert parse_xmltv_ns("2.4.0/1") == (3, 5, 1)
    assert parse_xmltv_ns(".4.") == (None, 5, None)
    assert parse_onscreen("S03E05") == (3, 5)
    assert parse_onscreen("Season 2 Episode 10") == (2, 10)
    assert parse_onscreen("3x07") == (3, 7)
    assert parse_onscreen("E12") == (None, 12)


def test_parse_file_keeps_only_wanted(tmp_path: Path):
    f = tmp_path / "a.xml"
    f.write_text(SAMPLE, encoding="utf-8")
    kept = []
    result = parse_file(f, {"espn.us"}, lambda cid, s, e, d: kept.append((cid, s, e, d)))
    assert [c.xmltv_id for c in result.channels] == ["espn.us", "cnn.us"]
    assert result.channels[0].names == ["ESPN", "ESPN HD"]
    assert result.programmes == 3 and len(kept) == 2
    game = kept[0][3]
    assert game["title"] == "NFL Football"  # English preferred
    assert game["desc"] == "A much longer description of the game."
    assert game["categories"] == ["Sports", "Football"]
    assert (game["season"], game["episode"]) == (3, 5)
    assert game["is_live"] and game["is_new"] and game["icon"] == "http://x/game.png"
    assert game["original_air_date"] == "2026-12-03"
    sc = kept[1][3]
    assert (sc["season"], sc["episode"]) == (12, 34)
    assert sc["previously_shown"] and sc["original_air_date"] == "2020-01-01"


def test_parse_gzip_and_reject_non_xmltv(tmp_path: Path):
    import gzip

    import pytest

    gz = tmp_path / "a.xml.gz"
    gz.write_bytes(gzip.compress(SAMPLE.encode()))
    result = parse_file(gz, None, lambda *a: None)
    assert len(result.channels) == 2

    bad = tmp_path / "bad.xml"
    bad.write_text("<html><body>Not found</body></html>")
    with pytest.raises(ValueError):
        parse_file(bad, None, lambda *a: None)


def test_tiny_letter_tags_become_flags():
    from app.sources.xmltv_parser import split_title_tags

    assert split_title_tags("First Take ᴸᶦᵛᵉ") == ("First Take", ["live"])
    assert split_title_tags("Seinfeld ᴺᵉʷ") == ("Seinfeld", ["new"])
    assert split_title_tags("Plain Title") == ("Plain Title", [])
    assert split_title_tags("ᴸᶦᵛᵉ") == ("ᴸᶦᵛᵉ", [])  # never empty a title


def test_a_providers_number_isnt_a_category():
    from lxml import etree

    from app.sources.xmltv_parser import normalize_programme
    el = etree.fromstring("<programme><title>x</title><category>178</category><category>News</category></programme>")
    assert normalize_programme(el)["categories"] == ["News"]


def test_a_guide_that_calls_everything_a_premiere():
    from app.sources.ingest import _all_premieres
    every = {"a": [(0, 1, {"title": "x", "is_premiere": True}) for _ in range(60)]}
    assert _all_premieres(every) and not any("is_premiere" in d for _, _, d in every["a"])
    some = {"a": [(0, 1, {"title": "x", "is_premiere": i < 40}) for i in range(60)]}
    assert not _all_premieres(some) and some["a"][0][2]["is_premiere"]
    assert not _all_premieres({"a": [(0, 1, {"is_premiere": True})] * 10})  # too few to say
