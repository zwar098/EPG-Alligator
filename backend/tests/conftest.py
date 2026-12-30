import os
import tempfile

# Point the app at a throwaway data dir before anything imports app.config.
os.environ.setdefault("EPGALLIGATOR_DATA_DIR", tempfile.mkdtemp(prefix="epgagg-test-"))
os.environ.setdefault("EPGALLIGATOR_DISABLE_SCHEDULER", "1")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_college_lookup(monkeypatch):
    """The artwork check doesn't ask ESPN for colleges' full names in tests (it would go online);
    test_thumbs.py tries it with ESPN's team list stubbed."""
    from app.sportsdata import espn, thumbs

    monkeypatch.setattr(thumbs, "college_full_name", lambda team, league: None)
    monkeypatch.setattr(espn, "school_name", lambda league, name: None)  # test_ranks.py tries the real one
    thumbs._college.clear()
    yield
    thumbs._college.clear()
