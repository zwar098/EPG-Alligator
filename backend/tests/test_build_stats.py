"""The dashboard's build counts, for builds from before they were stored."""

from types import SimpleNamespace

from app.api.system import _stats_from_message


def build(message, status="ok"):
    return SimpleNamespace(status=status, message=message)


def test_counts_read_back_from_the_message():
    msg = "65 channels, 8278 programmes, 3 TBA games filled and 1 college game recognised and 634 replays marked from ESPN, 1403 filled from TMDB"
    assert _stats_from_message(build(msg)) == {"tba": 3, "college": 1, "replays": 634, "tmdb": 1403}
    assert _stats_from_message(build("65 channels, 8278 listings, 2 college leagues added from ESPN"))["college"] == 2
    assert _stats_from_message(build("65 channels, 8278 programmes")) == {"tba": 0, "college": 0, "replays": 0, "tmdb": 0}


def test_a_failed_build_has_no_counts():
    assert _stats_from_message(build("ValueError: boom", status="error")) is None
