import httpx

from app.automap import CandidateIndex, compact_name
from app.models import OutputChannel, SourceChannel
from app.sources.ingest import describe_error


def sc(xmltv_id, *names):
    return SourceChannel(source_id=1, xmltv_id=xmltv_id, names=list(names))


def test_compact_name():
    assert compact_name("US: ESPN 2 HD") == "espn2"
    assert compact_name("Fox News Channel") == "foxnews"
    assert compact_name("A&E (US)") == "aande"
    assert compact_name("MTV") == "mtv"


def test_best_match_prefers_tvg_id_then_name():
    idx = CandidateIndex([sc("fnc", "Fox News HD"), sc("fbn", "Fox Business"), sc("ESPN.us", "ESPN")])
    assert idx.best_match(OutputChannel(name="Fox News Channel"), 88)[0].xmltv_id == "fnc"
    assert idx.best_match(OutputChannel(name="Whatever", tvg_id="espn.US"), 88)[0].xmltv_id == "ESPN.us"
    assert idx.best_match(OutputChannel(name="Local Weather"), 88) is None


def test_describe_error_is_short():
    req = httpx.Request("GET", "http://x/guide.xml")
    exc = httpx.HTTPStatusError("boom", request=req, response=httpx.Response(503, request=req))
    assert describe_error(exc) == "The server answered HTTP 503 Service Unavailable"


# ---- matching rules learned from a real Dispatcharr setup

from app.automap import match_channel  # noqa: E402
from app.models import Source  # noqa: E402


def _sources(*specs):
    """specs: (id, url, [SourceChannel...]) -> (sources, indexes)"""
    srcs, idx = [], {}
    for sid, url, chans in specs:
        srcs.append(Source(id=sid, name=f"s{sid}", kind="url", location=url, priority=sid * 10))
        for c in chans:
            c.source_id = sid
        idx[sid] = CandidateIndex(chans)
    return srcs, idx


def test_numbers_must_agree():
    idx = CandidateIndex([sc("FoxSports2.us", "Fox Sports 2")])
    assert idx.best_match(OutputChannel(name="Fox Sports 1"), 88) is None
    idx = CandidateIndex([sc("espn.us", "ESPN")])
    assert idx.best_match(OutputChannel(name="ESPN2"), 88) is None


def test_placeholders_are_skipped():
    idx = CandidateIndex([sc("dummy-888279", "Nbc East")])
    assert idx.best_match(OutputChannel(name="NBC"), 88) is None


def test_country_rules_out_other_feeds():
    idx = CandidateIndex([sc("ESPN.nl", "ESPN"), sc("ESPN.us", "ESPN")])
    assert idx.fuzzy(["espn"], 88, "us")[0].xmltv_id == "ESPN.us"


def test_unbreakable_tie_is_left_unmapped():
    idx = CandidateIndex([sc("K15CZ.us", "K15CZ", "ABC"), sc("KAAA.us", "KAAA", "ABC")])
    assert idx.best_match(OutputChannel(name="ABC"), 88) is None


def test_id_breaks_a_name_tie():
    # One source lists ACC Network with "Usa Network" as an alternate name.
    idx = CandidateIndex([sc("ACCNetwork.us", "Acc Network", "Usa Network"), sc("usanetwork.us", "USA Network")])
    assert idx.best_match(OutputChannel(name="USA Network"), 88)[0].xmltv_id == "usanetwork.us"


def test_dispatcharr_pick_wins_and_feeds_names_to_other_sources():
    srcs, idx = _sources(
        (1, "https://a.example/guide.xml", [sc("wcvb.us", "WCVB ABC 5 Boston"), sc("abc5.us", "ABC 5", "ABC")]),
        (2, "https://b.example/guide.xml", [sc("K15CZ(ABC)(K15CZ).us", "K15CZ", "ABC"), sc("WCVB(ABC)(WCVB).us", "WCVB", "ABC")]),
    )
    ch = OutputChannel(name="ABC", tvg_id="11369",
                       epg_hint={"tvg_id": "wcvb.us", "name": "WCVB", "source_url": "https://a.example/guide.xml/"})
    found = match_channel(ch, srcs, idx, 88)
    assert found[1].xmltv_id == "wcvb.us"
    assert found[2].xmltv_id == "WCVB(ABC)(WCVB).us"


def test_call_sign_in_brackets_is_searched():
    srcs, idx = _sources((1, "u", [sc("WFTS(ABC)(WFTS).us", "WFTS", "ABC"), sc("WABC.us", "WABC", "ABC")]))
    found = match_channel(OutputChannel(name="ABC - Tampa, FL (WFTS)"), srcs, idx, 88)
    assert found[1].xmltv_id == "WFTS(ABC)(WFTS).us"


def test_hint_for_another_station_is_ignored():
    # Dispatcharr had FOX Boston (WFXT) pointed at Fort Myers' WFTX.
    srcs, idx = _sources((1, "https://a.example/g.xml", [sc("wftx.us", "Fox 36 WFTX Fort Myers"), sc("wfxt.us", "Fox 25 WFXT Boston")]))
    ch = OutputChannel(name="FOX - Boston, MA (WFXT)",
                       epg_hint={"tvg_id": "wftx.us", "name": "Fox 36 WFTX Fort Myers", "source_url": "https://a.example/g.xml"})
    assert match_channel(ch, srcs, idx, 88)[1].xmltv_id == "wfxt.us"


def test_call_sign_beats_network_name():
    srcs, idx = _sources(
        (1, "a", [sc("11456", "WFXT", "FOX")]),
        (2, "b", [sc("foxny.us", "FOX NY", "FOX"), sc("wfxt.us", "Fox 25 WFXT Boston Manchester")]),
    )
    found = match_channel(OutputChannel(name="FOX - Boston, MA (WFXT)", tvg_id="11456"), srcs, idx, 88)
    assert found[2].xmltv_id == "wfxt.us"


# ---- station-style ids: "KGO(ABC)(KGO).us"

GURU = [
    sc("KGO(ABC)(KGO).us", "KGO", "ABC"), sc("KGO-DT(ABC)(KGODT).us", "KGO-DT", "ABC"),
    sc("KGO-DT2(LAFF)(KGODT2).us", "KGO-DT2"),
    sc("WBTS-CD(NBC)(WBTSCD).us", "WBTS-CD", "NBC", "WBTSCD"),
    sc("WBTS-CD(SDFeed)(NBC)(WBTSSD).us", "WBTS-CD", "NBC"), sc("WBTS-CD2(COZITV)(WBTSCD2).us", "WBTS-CD2"),
    sc("ACCNetwork(ACC).us", "ACC Network", "ACC"), sc("ACCNetwork(ACCSD).us", "ACC Network", "ACCSD"),
    sc("USANetwork(USA).us", "USA Network", "USA"), sc("USA4K(USA4K).us", "USA 4K"),
    sc("FS1(FS1).us", "FS1"), sc("FS1HD(FS1HD).us", "FS1 HD", "FS1HD"),
]


def test_a_call_sign_finds_its_station():
    idx = CandidateIndex(GURU)
    assert idx.best_match(OutputChannel(name="ABC - San Francisco, CA (KGO)"), 88)[0].xmltv_id == "KGO(ABC)(KGO).us"


def test_dispatcharr_ids_find_the_station_or_the_name_in_front():
    srcs, idx = _sources((1, "https://guru.example/us.xml.gz", list(GURU)))
    pick = lambda **kw: match_channel(OutputChannel(**kw), srcs, idx, 88)[1].xmltv_id  # noqa: E731
    # The SD feed and the subchannel share "WBTS"; the station id says which is meant.
    assert pick(name="NBC - Boston, MA (WBTS)", tvg_id="wbtscd.us") == "WBTS-CD(NBC)(WBTSCD).us"
    # Dispatcharr's own number is no help; its guide pick is.
    assert pick(name="USA Network", tvg_id="11207", epg_hint={"tvg_id": "usanetwork.us", "name": "USA Network"}) \
        == "USANetwork(USA).us"
    # Two feeds of one channel: the plain one.
    assert pick(name="ACC Network", epg_hint={"tvg_id": "ACCNetwork.us", "name": "ACC Network US"}) == "ACCNetwork(ACC).us"


def test_two_channels_by_one_name_are_left_alone():
    idx = CandidateIndex([sc("Bounce(BNCE1).us", "Bounce"), sc("Bounce(BNCE2).us", "Bounce")])
    assert idx.by_station(["bounce"]) is None


def test_a_station_in_another_country_is_skipped():
    idx = CandidateIndex([sc("CBC(CBC)(CBLT).us", "CBC")])
    assert idx.by_station(["cblt"], "ca") is None and idx.by_station(["cblt"], "us")


def test_a_leading_channel_number_is_dropped():
    # Another source calls Fox Sports 1 "219 FS1".
    srcs, idx = _sources((1, "a", [sc("219", "219 FS1")]), (2, "b", list(GURU)))
    found = match_channel(OutputChannel(name="Fox Sports 1", tvg_id="219"), srcs, idx, 88)
    assert found[2].xmltv_id == "FS1(FS1).us"


def test_existing_mappings_tell_the_country():
    # A restored setup: Dispatcharr's numeric id, no pick of its own, but mapped to a US feed already.
    from app.models import ChannelMapping
    srcs, idx = _sources((1, "a", [sc("11207", "USA Network")]), (2, "b", [sc("USANetwork(USA).us", "USA Network")]),
                         (3, "c", [sc("USANetwork(USA).ca", "USA Network")]))
    ch = OutputChannel(name="USA Network", tvg_id="11207")
    assert 3 in match_channel(ch, srcs, idx, 85)  # nothing says which country: the Canadian feed fits
    ch.mappings.append(ChannelMapping(source_id=2, xmltv_id="USANetwork(USA).us"))
    assert set(match_channel(ch, srcs, idx, 85)) == {1, 2}


def _pick(name, *chans, **kw):
    hit = CandidateIndex(list(chans)).best_match(OutputChannel(name=name, **kw), 88)
    return hit and hit[0].xmltv_id


def test_copies_of_one_channel():
    """Guides list HD, SD and 4K copies of a channel, which look the same without their quality."""
    colors = [sc("hd", "Colors HD"), sc("sd", "Colors SD")]
    assert _pick("IN: Colors HD", *colors) == "hd"
    assert _pick("Colors", *colors) == "sd"
    assert _pick("Star Sports 2", sc("SS2.HD.in", "STAR SPORTS 2 HD"), sc("SS2.in", "STAR SPORTS 2")) == "SS2.in"
    assert _pick("BBC One London", sc("BBC1HD", "BBC One London HD"), sc("BBC1", "BBC One London")) == "BBC1"
    assert _pick("Sky Sports Main Event", sc("SSME4", "Sky Sports Main Event UHD"), sc("SSME1", "Sky Sports Main Event HD")) == "SSME1"
    assert _pick("Sky Sports Main Event 4K", sc("SSME4", "Sky Sports Main Event UHD"), sc("SSME1", "Sky Sports Main Event HD")) == "SSME4"


def test_a_channel_listed_twice():
    def twice(*icons):
        out = [sc("TNTSports1(TNTSP1UK).uk", "TNT Sports 1"), sc("TNTSports1(TNTSPORT1).uk", "TNT Sports 1")]
        for c, icon in zip(out, icons):
            c.icon = icon
        return out
    assert _pick("TNT Sports 1", *twice("http://x/1.png", "http://x/1.png")) == "TNTSports1(TNTSP1UK).uk"
    assert _pick("TNT Sports 1", *twice("http://x/1.png", "http://x/2.png")) is None
    assert _pick("TNT Sports 1", *twice()) is None


def test_a_networks_name_is_never_settled_by_spelling():
    assert _pick("ABC", sc("a", "ABC"), sc("b", "ABC HD")) is None
    assert _pick("US: FOX HD", sc("a", "FOX"), sc("b", "FOX HD")) is None


def test_names_too_short_to_compare():
    uk = [sc("4", "Channel 4"), sc("4+1", "Channel 4 +1"), sc("e4", "E4"), sc("e4x", "E4 Extra"), sc("5", "5"), sc("f4", "Film4")]
    assert [_pick(n, *uk) for n in ("Channel 4", "E4 HD", "Channel 5")] == ["4", "e4", "5"]
    assert _pick("E5", *uk) is None


def test_a_country_at_the_end_of_the_name():
    assert _pick("ESPN 2 AU", sc("ESPN.au", "ESPN"), sc("ESPN2.au", "ESPN2")) == "ESPN2.au"
    assert _pick("ABC News AU", sc("n", "ABC NEWS")) == "n"
    assert _pick("ESPN Australia HD", sc("ESPN.us", "ESPN"), sc("ESPN.au", "ESPN")) == "ESPN.au"
    assert _pick("Sky News Australia", sc("SkyNews.uk", "Sky News")) is None  # the British one
    assert _pick("Zee Cinema USA", sc("a", "Zee Cinema USA"), sc("b", "Zee Cinema")) == "a"  # its own name first
