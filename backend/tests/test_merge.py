from app.merge.engine import MergeOptions, Prog, merge_channel

H = 3600
T0 = 1_800_000_000 // H * H


def p(source, rank, start_h, stop_h, title, **data):
    return Prog(source, rank, int(T0 + start_h * H), int(T0 + stop_h * H), {"title": title, **data})


def titles(merged):
    return [(m.data.get("title"), (m.start - T0) / H, (m.stop - T0) / H) for m in merged]


def test_priority_uses_top_source_and_fills_gaps():
    a = [p(1, 0, 0, 1, "Show A"), p(1, 0, 2, 3, "Show C")]  # gap 1-2
    b = [p(2, 1, 0, 1, "Different"), p(2, 1, 1, 2, "Show B"), p(2, 1, 2, 3, "Other")]
    merged = merge_channel([a, b], MergeOptions())
    assert titles(merged) == [("Show A", 0, 1), ("Show B", 1, 2), ("Show C", 2, 3)]
    assert [m.method for m in merged] == ["primary", "gap", "primary"]


def test_enrichment_fills_missing_fields_from_matching_programme():
    a = [p(1, 0, 0, 1, "The Office")]
    b = [p(2, 1, 0, 1, "Office, The", sub_title="Diversity Day", season=1, episode=2, desc="Michael...",
           icon="http://img")]
    merged = merge_channel([a, b], MergeOptions())
    d = merged[0].data
    assert d["title"] == "The Office" and d["sub_title"] == "Diversity Day"
    assert (d["season"], d["episode"]) == (1, 2)
    assert merged[0].provenance["title"] == 1 and merged[0].provenance["sub_title"] == 2


def test_enrichment_ignores_different_programme_in_same_slot():
    a = [p(1, 0, 0, 1, "Seinfeld")]
    b = [p(2, 1, 0, 1, "Friends", sub_title="The One With...")]
    merged = merge_channel([a, b], MergeOptions())
    assert "sub_title" not in merged[0].data


def test_longest_description_strategy():
    a = [p(1, 0, 0, 1, "X", desc="short")]
    b = [p(2, 1, 0, 1, "X", desc="a much longer description")]
    assert merge_channel([a, b], MergeOptions())[0].data["desc"] == "short"
    assert merge_channel([a, b], MergeOptions(description_strategy="longest"))[0].data["desc"] == "a much longer description"


def test_gap_fill_clips_partial_overlap_and_skips_slivers():
    a = [p(1, 0, 0, 1, "A"), p(1, 0, 1.5, 3, "C")]
    b = [p(2, 1, 0.5, 1.5, "B")]  # half free -> clipped to 1-1.5
    merged = merge_channel([a, b], MergeOptions())
    assert titles(merged) == [("A", 0, 1), ("B", 1, 1.5), ("C", 1.5, 3)]

    c = [p(3, 1, 0, 1.05, "Sliver")]  # only 3 free minutes and <50% free
    merged = merge_channel([a, c], MergeOptions())
    assert ("Sliver", 1, 1.05) not in titles(merged)


def test_source_down_other_sources_still_produce_guide():
    b = [p(2, 1, 0, 1, "Only B")]
    merged = merge_channel([[], b], MergeOptions())
    assert titles(merged) == [("Only B", 0, 1)]


def test_majority_overrides_priority_when_others_agree():
    a = [p(1, 0, 0, 1, "Wrong Show")]
    b = [p(2, 1, 0, 1, "Right Show")]
    c = [p(3, 2, 0, 1, "Right Show")]
    merged = merge_channel([a, b, c], MergeOptions(mode="majority"))
    assert titles(merged) == [("Right Show", 0, 1)]
    assert merged[0].method == "majority"


def test_majority_uses_consensus_times():
    a = [p(1, 0, 0, 1.25, "Game")]  # top source has a different end time
    b = [p(2, 1, 0, 1.5, "Game")]
    c = [p(3, 2, 0, 1.5, "Game")]
    merged = merge_channel([a, b, c], MergeOptions(mode="majority"))
    assert titles(merged)[0] == ("Game", 0, 1.5)


def test_majority_falls_back_to_priority_without_majority():
    a = [p(1, 0, 0, 1, "Alpha")]
    b = [p(2, 1, 0, 1, "Beta")]
    c = [p(3, 2, 0, 1, "Gamma")]
    merged = merge_channel([a, b, c], MergeOptions(mode="majority"))
    assert titles(merged) == [("Alpha", 0, 1)]
    assert merged[0].method == "fallback"

    # Two sources that disagree: no majority, top source wins.
    merged = merge_channel([a, b], MergeOptions(mode="majority"))
    assert titles(merged) == [("Alpha", 0, 1)]


def test_majority_title_vote_and_flags():
    a = [p(1, 0, 0, 1, "NEW: Jeopardy!", is_new=True)]
    b = [p(2, 1, 0, 1, "Jeopardy!", season=40, episode=12)]
    c = [p(3, 2, 0, 1, "Jeopardy", season=40, episode=12)]
    merged = merge_channel([a, b, c], MergeOptions(mode="majority"))
    d = merged[0].data
    assert d["is_new"] is True and (d["season"], d["episode"]) == (40, 12)


def test_overlaps_within_a_source_are_trimmed():
    a = [p(1, 0, 0, 1.5, "A"), p(1, 0, 1, 2, "B")]
    merged = merge_channel([a], MergeOptions())
    assert titles(merged) == [("A", 0, 1), ("B", 1, 2)]


def test_outlier_source_is_found():
    from app.merge.engine import find_outliers

    hour = 3600
    shows = ["News", "Wheel", "Jeopardy", "Drama", "Late Show", "Talk", "Infomercial", "Morning"]
    other = ["Local News", "Sitcom", "Game Night", "Drama", "Movie", "Talk Late", "Paid", "Wake Up"]

    def src(sid, titles):
        return [Prog(sid, sid, i * hour, (i + 1) * hour, {"title": t}) for i, t in enumerate(titles)]

    assert find_outliers([src(0, shows), src(1, shows), src(2, other)], 80) == {2: 0.375}
    assert find_outliers([src(0, shows), src(1, other)], 80) == {}  # two sources: can't tell who is wrong


def test_categories_from_the_same_slot_under_another_title():
    a = [p(1, 0, 0, 2, "Bath Rugby v Bristol Bears"), p(1, 0, 2, 3, "Highlights")]
    b = [p(2, 1, 0, 2, "PREM Rugby", categories=["Sports", "Rugby"], sub_title="Not this"),
         p(2, 1, 2, 2.5, "Something", categories=["Series"])]
    merged = merge_channel([a, b], MergeOptions())
    d = merged[0].data
    assert d["_aligned"] == {"categories": ["Sports", "Rugby"], "source": 2} and "categories" not in d
    assert "sub_title" not in d  # only categories, and only noted: the titles don't match
    assert "_aligned" not in merged[1].data  # half the slot isn't the same programme


def test_aligned_categories_only_when_the_slot_has_none():
    a = [p(1, 0, 0, 1, "Bath v Bristol", categories=["Rugby"])]
    b = [p(2, 1, 0, 1, "PREM Rugby", categories=["Series"])]
    d = merge_channel([a, b], MergeOptions())[0].data
    assert d["categories"] == ["Rugby"] and "_aligned" not in d


def test_a_tba_listing_keeps_the_other_sources_wording():
    a = [p(1, 0, 0, 2, "2026 FIFA U-17 World Cup", sub_title="Last 16: Teams TBA")]
    b = [p(2, 1, 0, 2, "2026 FIFA U-17 World Cup - Japan U17 vs. Colombia U17")]
    out = merge_channel([a, b], MergeOptions())
    assert out[0].data["_alts"] == [{"title": "2026 FIFA U-17 World Cup - Japan U17 vs. Colombia U17",
                                     "sub_title": None, "source": 2}]
    plain = merge_channel([[p(1, 0, 0, 2, "News")], [p(2, 1, 0, 2, "News")]], MergeOptions())
    assert "_alts" not in plain[0].data


def test_live_from_one_source_and_repeat_from_another():
    live, again = {"is_live": True}, {"previously_shown": True, "previously_shown_date": "2026-12-31"}

    def marks(first, second, **opts):
        out = merge_channel([[p(1, 0, 0, 1, "Ref Watch", **first)], [p(2, 1, 0, 1, "Ref Watch", **second)]], MergeOptions(**opts))
        return {k for k in ("is_live", "is_new", "previously_shown", "previously_shown_date") if out[0].data.get(k)}

    assert marks(again, live) == {"previously_shown", "previously_shown_date"}
    assert marks(live, again) == {"is_live"}
    assert marks(live, again, flag_strategy="priority") == {"is_live"}
    assert marks({**live, **again}, {}) == {"previously_shown", "previously_shown_date"}
    assert marks(again, {**live, "is_new": True}) == {"is_live", "is_new"}  # New from any source means it's no repeat
