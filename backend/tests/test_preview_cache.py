"""The Formats preview remembers its classification per draft: switching types doesn't classify
again; a new guide, another draft or a channel ignored since the build does."""

import time

import pytest

from app import db, preview, settings_store
from app.formatting import sports
from app.formatting.formats import Formatter, normalize_formats
from app.models import OutputChannel, OutputProgramme


@pytest.fixture
def guide(tmp_path, monkeypatch):
    db.init_engine(f"sqlite:///{tmp_path / 'preview.db'}")
    now = int(time.time())
    with db.session_scope() as s:
        ch = OutputChannel(dispatcharr_id=1, name="ESPN", selected=True)
        s.add(ch)
        s.flush()
        for i, (title, cats) in enumerate([("SportsCenter", ["Sports"]), ("The Office", ["Comedy"]), ("News at 6", ["News"])]):
            s.add(OutputProgramme(channel_id=ch.id, start=now + i * 3600, stop=now + (i + 1) * 3600,
                                  data={"title": title, "categories": cats}))
        ch_id = ch.id
    calls = []
    real = Formatter.classify_why
    monkeypatch.setattr(Formatter, "classify_why", lambda self, *a: (calls.append(1), real(self, *a))[1])
    return ch_id, calls


def run(s, formats=None):
    values = settings_store.get_all(s)
    return preview.classified(s, values, formats or normalize_formats(values.get("formats")))


def test_switching_types_reuses_the_classification(guide):
    _, calls = guide
    with db.session_scope() as s:
        first = run(s)
        assert len(first.rows) == 3 and len(calls) == 3
        assert run(s) is first and len(calls) == 3  # another type, the same draft

        draft = normalize_formats(settings_store.get_all(s).get("formats"))
        draft["types"][-1]["templates"]["title"] = "{title|upper}"
        assert run(s, draft) is not first and len(calls) == 6  # an edited draft


def test_a_new_guide_or_an_ignored_channel_starts_over(guide):
    ch_id, calls = guide
    with db.session_scope() as s:
        run(s)
    preview.forget()  # a build saved a new guide
    with db.session_scope() as s:
        assert len(run(s).rows) == 3 and len(calls) == 6
        s.get(OutputChannel, ch_id).ignored = "Created by Teamarr"
        s.flush()
        assert run(s).rows == [] and len(calls) == 6


def test_warming_up_prepares_the_saved_formats(guide):
    _, calls = guide
    preview.warm()
    assert len(calls) == 3
    with db.session_scope() as s:
        run(s)
    assert len(calls) == 3  # the page's first preview was ready


def test_unchanged_show_leagues_keep_remembered_sports():
    sports.set_show_leagues({"all-time games": "mlb"})
    before = sports._show_leagues_version
    sports.set_show_leagues({"all-time games": "mlb"})  # the next build learned the same
    assert sports._show_leagues_version == before
    sports.set_show_leagues({})
    assert sports._show_leagues_version == before + 1
