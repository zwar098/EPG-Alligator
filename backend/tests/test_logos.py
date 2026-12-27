"""Channel logos: each source's, the one picked, uploads, iptv-org's fill-ins, the guide's output
and backups."""

import json
import time
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy import select

from app import backup, config, db, logos, pipeline, scheduler, settings_store, stationlogos
from app.models import ChannelMapping, OutputChannel, Source, SourceChannel
from app.sources.ingest import refresh_source

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
SVG = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>'
HOUR = 3600


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(config, "LOGOS_DIR", tmp_path / "logos")
    monkeypatch.setattr(config, "IPTV_DIR", tmp_path / "iptv-org")
    config.ensure_dirs()
    logos._iptv_cache.update(mtime=None, index=None)
    yield tmp_path
    logos._iptv_cache.update(mtime=None, index=None)


def iptv_list(channels, logo_rows):
    """iptv-org's list as refresh_iptv would save it."""
    index = logos.build_index(channels, logo_rows)
    index["fetched_at"] = 1
    (config.IPTV_DIR / "index.json").write_text(json.dumps(index), encoding="utf-8")


IPTV_CHANNELS = [
    {"id": "ESPN.us", "name": "ESPN", "alt_names": [], "country": "US"},
    {"id": "ESPN2.us", "name": "ESPN 2", "alt_names": ["ESPN2"], "country": "US"},
    {"id": "SkySportsMainEvent.uk", "name": "Sky Sports Main Event", "alt_names": [], "country": "UK"},
    {"id": "TSN1.ca", "name": "TSN 1", "alt_names": [], "country": "CA"},
    {"id": "TSN1.xx", "name": "TSN 1", "alt_names": [], "country": "XX"},
    {"id": "Gone.us", "name": "Gone", "alt_names": [], "country": "US", "closed": "2020-01-01"},
]
IPTV_LOGOS = [
    {"channel": "ESPN.us", "feed": "HD", "in_use": True, "width": 900, "height": 200, "format": "PNG", "url": "https://i/espn-hd.png"},
    {"channel": "ESPN.us", "feed": None, "in_use": True, "width": 512, "height": 512, "format": "PNG", "url": "https://i/espn.png"},
    {"channel": "ESPN.us", "feed": None, "in_use": True, "width": 300, "height": 100, "format": "GIF", "url": "https://i/espn.gif"},
    {"channel": "ESPN2.us", "feed": None, "in_use": True, "width": 512, "height": 512, "format": "PNG", "url": "https://i/espn2.png"},
    {"channel": "SkySportsMainEvent.uk", "feed": None, "in_use": True, "width": 512, "height": 89, "format": "PNG", "url": "https://i/skyme.png"},
    {"channel": "TSN1.ca", "feed": None, "in_use": True, "width": 400, "height": 400, "format": "PNG", "url": "https://i/tsn1.png"},
    {"channel": "TSN1.xx", "feed": None, "in_use": True, "width": 400, "height": 400, "format": "PNG", "url": "https://i/tsn1x.png"},
    {"channel": "Gone.us", "feed": None, "in_use": True, "width": 400, "height": 400, "format": "PNG", "url": "https://i/gone.png"},
]


# ------------------------------------------------------------------ choosing


def resolve(choice, maps=((1, "a"), (2, "b")), icons=None, **kw):
    icons = {(1, "a"): "https://a/logo.png", (2, "b"): "https://b/logo.png"} if icons is None else icons
    kw.setdefault("fill", False)
    return logos.resolve(choice, list(maps), lambda sid, xid: icons.get((sid, xid)), **kw)


def test_automatic_is_the_best_ranked_source_with_a_logo():
    assert (resolve(None).url, resolve(None).how) == ("https://a/logo.png", "auto")
    only_b = {(2, "b"): "https://b/logo.png"}
    assert resolve(None, icons=only_b).url == "https://b/logo.png"  # A has none: B's
    assert resolve(None, maps=[(2, "b"), (1, "a")]).url == "https://b/logo.png"  # ranked the other way
    assert (resolve(None, icons={}).url, resolve(None, icons={}).how) == (None, "missing")


def test_a_picked_source_and_the_other_kinds():
    picked = resolve({"kind": "source", "source_id": 2, "xmltv_id": "b"})
    assert (picked.url, picked.how, picked.note) == ("https://b/logo.png", "source", None)
    assert resolve({"kind": "url", "url": "https://x/y.png"}).url == "https://x/y.png"
    assert resolve({"kind": "iptv", "url": "https://i/espn.png"}).how == "iptv"
    assert (resolve({"kind": "none"}).url, resolve({"kind": "none"}).how) == (None, "none")


def test_a_pick_that_cant_be_followed_goes_back_to_automatic():
    gone = resolve({"kind": "source", "source_id": 3, "xmltv_id": "c"})
    assert gone.url == "https://a/logo.png" and gone.how == "auto" and "isn't mapped to that source" in gone.note
    no_logo = resolve({"kind": "source", "source_id": 2, "xmltv_id": "b"}, icons={(1, "a"): "https://a/logo.png"})
    assert no_logo.url == "https://a/logo.png" and "no longer has a logo" in no_logo.note


def test_uploads_link_through_the_apps_address(dirs):
    name = logos.save_upload(PNG)
    choice = {"kind": "upload", "file": name}
    assert resolve(choice).url == f"/logos/{name}"  # the page's own link
    assert resolve(choice, base="http://192.168.1.60:8080/").url == f"http://192.168.1.60:8080/logos/{name}"
    unset = resolve(choice, base="")  # the guide, with no address set: the automatic one, and why
    assert unset.url == "https://a/logo.png" and "app's address" in unset.note
    (config.LOGOS_DIR / name).unlink()
    assert "missing" in resolve(choice, base="http://h").note


def test_fill_in_only_when_no_source_has_one():
    iptv = lambda: [{"url": "https://i/espn.png"}]  # noqa: E731
    assert resolve(None, iptv=iptv, fill=True).url == "https://a/logo.png"
    filled = resolve(None, icons={}, iptv=iptv, fill=True)
    assert (filled.url, filled.how) == ("https://i/espn.png", "fill")
    assert resolve(None, icons={}, iptv=iptv, fill=False).url is None
    assert resolve({"kind": "none"}, icons={}, iptv=iptv, fill=True).url is None  # "no logo" means none


def test_choices_are_checked(dirs):
    assert logos.clean_choice(None) is None
    assert logos.clean_choice({"kind": "url", "url": " https://x/y.png "}) == {"kind": "url", "url": "https://x/y.png"}
    for bad in ({"kind": "url", "url": "javascript:alert(1)"}, {"kind": "what"}, {"kind": "source", "source_id": "1"},
                {"kind": "upload", "file": "../epg-alligator.db"}, {"kind": "upload", "file": "0123456789abcdef.png"}):
        with pytest.raises(logos.LogoError):
            logos.clean_choice(bad)


# ------------------------------------------------------------------ uploads


def test_uploads_are_images_kept_once(dirs):
    assert logos.sniff(PNG) == ".png" and logos.sniff(SVG) == ".svg"
    assert logos.sniff(b"\xff\xd8\xff\xe0" + b"\0" * 8) == ".jpg" and logos.sniff(b"RIFF\0\0\0\0WEBPVP8 ") == ".webp"
    assert logos.sniff(b"<html><body>hi</body></html>") is None
    name = logos.save_upload(PNG)
    assert name.endswith(".png") and logos.save_upload(PNG) == name and len(list(config.LOGOS_DIR.iterdir())) == 1
    for bad, why in ((b"", "empty"), (b"GIF89a" + b"\0" * 10, "PNG, JPEG"), (PNG + b"\0" * logos.MAX_UPLOAD, "2 MB")):
        with pytest.raises(logos.LogoError, match=why):
            logos.save_upload(bad)
    other = logos.save_upload(SVG)
    assert logos.remove_unused([other]) == 1 and logos.upload_path(name) is None and logos.upload_path(other)


# ------------------------------------------------------------------ iptv-org


def test_names_for_matching():
    assert logos.norm("US: ESPN 2 HD") == logos.norm("ESPN2") == "espn2"
    assert logos.norm("Sky Sports Main Event (UK)") == "skysportsmainevent"
    assert logos.norm("AMC+ FHD") == "amcplus"


def test_the_check_files_and_iptv_orgs_list_are_kept_apart(dirs):
    logos._save_checks({"https://a/x.png": {"ok": True, "dark": False}})
    assert logos.check_info("https://a/x.png")["ok"] is True and logos.gracenote_history("https://a/l*_h15_**.png") is None
    iptv_list(IPTV_CHANNELS, IPTV_LOGOS)
    assert logos.iptv_matches(["espn.us"], [])[0]["url"] == "https://i/espn.png"
    assert logos.check_info("https://a/x.png")["ok"] is True


def test_iptv_org_matches_by_id_then_by_name_in_the_country(dirs):
    iptv_list(IPTV_CHANNELS, IPTV_LOGOS)
    by_id = logos.iptv_matches(["espn.us@East", "other"], ["Whatever"])
    # The main feed's logo first, then the HD feed's; GIFs left out.
    assert [m["url"] for m in by_id] == ["https://i/espn.png", "https://i/espn-hd.png"] and by_id[0]["match"] == "id"
    by_name = logos.iptv_matches(["espn2.hd"], ["US: ESPN 2 HD"])
    assert [m["url"] for m in by_name] == ["https://i/espn2.png"] and by_name[0]["match"] == "name"
    assert logos.iptv_matches(["x.ca"], ["TSN1"])[0]["url"] == "https://i/tsn1.png"  # Canada's, from ".ca"
    assert logos.iptv_matches(["x"], ["TSN 1"]) == []  # two countries have a "TSN 1": no guess
    assert logos.iptv_matches(["x.us"], ["Sky Sports Main Event"]) == []  # not in the US
    assert logos.iptv_matches(["Gone.us"], ["Gone"]) == []  # closed channels are left out
    assert logos.iptv_status()["channels"] == 5


def test_no_list_yet_means_no_matches(dirs):
    assert logos.iptv_matches(["ESPN.us"], ["ESPN"]) == [] and logos.iptv_status() == {"channels": 0, "fetched_at": None}


def test_the_list_is_downloaded_once_a_day(dirs, monkeypatch):
    calls = []

    class Reply:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class Client:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get(self, url):
            calls.append(url)
            return Reply(IPTV_CHANNELS if url == logos.IPTV_CHANNELS else IPTV_LOGOS)

    monkeypatch.setattr(logos.httpx, "Client", Client)
    assert logos.refresh_iptv() is True and len(calls) == 2
    assert logos.refresh_iptv() is False and len(calls) == 2  # fresh enough
    assert logos.iptv_matches(["ESPN.us"], [])[0]["url"] == "https://i/espn.png"


# ------------------------------------------------------------------ the Channels page


@pytest.fixture
def client(dirs, monkeypatch):
    db.init_engine(f"sqlite:///{dirs / 'logos.db'}")
    builds = []
    monkeypatch.setattr(scheduler, "request_build", lambda **kw: builds.append(kw))
    monkeypatch.setattr(scheduler, "request_reload", lambda **kw: None)
    with db.session_scope() as s:
        s.add_all([Source(id=1, name="Guru", kind="url", location="http://g", priority=10),
                   Source(id=2, name="Ganja", kind="url", location="http://j", priority=20),
                   Source(id=3, name="Off", kind="url", location="http://o", priority=30, enabled=False)])
        s.add_all([OutputChannel(id=1, dispatcharr_id=101, name="ESPN", selected=True, dispatcharr_logo_id=7),
                   OutputChannel(id=2, dispatcharr_id=102, name="Local 5", selected=True)])
        s.flush()
        s.add_all([ChannelMapping(channel_id=1, source_id=1, xmltv_id="ESPN.us", rank=0),
                   ChannelMapping(channel_id=1, source_id=2, xmltv_id="espn", rank=1),
                   ChannelMapping(channel_id=1, source_id=3, xmltv_id="espn-off", rank=2),
                   ChannelMapping(channel_id=2, source_id=2, xmltv_id="local5", rank=0)])
        s.add_all([SourceChannel(source_id=1, xmltv_id="ESPN.us", names=["ESPN"], icon="https://g/espn.png"),
                   SourceChannel(source_id=2, xmltv_id="espn", names=["ESPN"], icon="https://g/espn.png"),
                   SourceChannel(source_id=3, xmltv_id="espn-off", names=["ESPN"], icon="https://o/espn.png"),
                   SourceChannel(source_id=2, xmltv_id="local5", names=["Local 5"], icon=None)])
    from app.main import app

    return TestClient(app), builds


def test_the_channel_list_shows_each_logo_and_finds_the_missing(client):
    c, _ = client
    rows = {r["name"]: r["logo"] for r in c.get("/api/channels").json()}
    assert rows["ESPN"] == {"url": "https://g/espn.png", "how": "auto", "note": None, "via": None, "choice": None}
    assert rows["Local 5"]["url"] is None and rows["Local 5"]["how"] == "missing"
    assert [r["name"] for r in c.get("/api/channels", params={"logo": "missing"}).json()] == ["Local 5"]


def test_the_guide_page_shows_each_channels_logo(client):
    c, _ = client
    assert c.put("/api/channels/2/logo", json={"choice": {"kind": "url", "url": "https://mine/local5.png"}}).status_code == 200
    got = {ch["name"]: ch["logo"] for ch in c.get("/api/guide").json()["channels"]}
    assert got == {"ESPN": "https://g/espn.png", "Local 5": "https://mine/local5.png"}


def test_the_picker_lists_each_image_once(client):
    c, _ = client
    data = c.get("/api/channels/1/logos").json()
    # Guru and Ganja share one image; the turned-off source's is there too, marked so.
    assert [(e["url"], [x["name"] for x in e["sources"]]) for e in data["sources"]] == [
        ("https://g/espn.png", ["Guru", "Ganja"]), ("https://o/espn.png", ["Off"])]
    assert data["sources"][1]["sources"][0]["enabled"] is False
    assert data["dispatcharr"] == "/api/channels/1/dispatcharr-logo" and data["current"]["how"] == "auto"
    assert c.get("/api/channels/2/logos").json()["unmapped"] == [{"source_id": 2, "name": "Ganja", "rank": 1}]
    assert c.get("/api/channels/2/dispatcharr-logo").status_code == 404


def test_picking_saving_and_uploading(client):
    c, builds = client
    r = c.put("/api/channels/1/logo", json={"choice": {"kind": "source", "source_id": 3, "xmltv_id": "espn-off"}})
    # Picked, but its source is turned off: the guide keeps the automatic one, and says why.
    assert r.status_code == 200 and r.json()["url"] == "https://g/espn.png" and r.json()["note"] and builds
    bad = c.put("/api/channels/1/logo", json={"choice": {"kind": "source", "source_id": 2, "xmltv_id": "local5"}})
    assert bad.status_code == 400 and "isn't mapped" in bad.json()["detail"]
    assert c.put("/api/channels/1/logo", json={"choice": {"kind": "url", "url": "ftp://x"}}).status_code == 400

    up = c.post("/api/channels/2/logo/upload", files={"file": ("mine.png", PNG, "image/png")})
    assert up.status_code == 200 and up.json()["how"] == "upload"
    link = up.json()["url"]
    served = c.get(link)
    assert served.status_code == 200 and served.content == PNG and served.headers["content-type"] == "image/png"
    assert "sandbox" in served.headers["content-security-policy"]
    assert c.post("/api/channels/2/logo/upload", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 400

    # Back to automatic: the upload no channel uses any more is deleted.
    assert c.put("/api/channels/2/logo", json={"choice": None}).json()["how"] == "missing"
    assert c.get(link).status_code == 404 and list(config.LOGOS_DIR.iterdir()) == []


# ------------------------------------------------------------------ the guide


def ts(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def test_the_guide_writes_the_chosen_logo(dirs):
    db.init_engine(f"sqlite:///{dirs / 'guide.db'}")
    base = int(time.time()) // HOUR * HOUR
    files = {}
    for name, cid, icon in (("a", "espn.a", "https://a/espn.png"), ("b", "ESPN.b", "https://b/espn.png")):
        files[name] = dirs / f"{name}.xml"
        files[name].write_text(
            f'<?xml version="1.0"?><tv><channel id="{cid}"><display-name>ESPN</display-name><icon src="{icon}"/></channel>'
            f'<programme start="{ts(base)}" stop="{ts(base + HOUR)}" channel="{cid}"><title>SportsCenter</title></programme></tv>')
    with db.session_scope() as s:
        s.add_all([Source(id=1, name="A", kind="file", location=str(files["a"]), priority=10),
                   Source(id=2, name="B", kind="file", location=str(files["b"]), priority=20)])
        s.add(OutputChannel(id=1, dispatcharr_id=42, name="ESPN", number=206, selected=True))
        s.flush()
        s.add_all([ChannelMapping(channel_id=1, source_id=1, xmltv_id="espn.a", rank=0),
                   ChannelMapping(channel_id=1, source_id=2, xmltv_id="ESPN.b", rank=1)])
    assert refresh_source(1) and refresh_source(2)

    def icon():
        pipeline.build()
        return etree.parse(str(config.OUTPUT_DIR / "epg.xml")).xpath("/tv/channel/icon/@src")

    assert icon() == ["https://a/espn.png"]  # automatic: A, the best-ranked
    with db.session_scope() as s:
        s.get(OutputChannel, 1).logo = {"kind": "source", "source_id": 2, "xmltv_id": "ESPN.b"}
    assert icon() == ["https://b/espn.png"]
    name = logos.save_upload(PNG)
    with db.session_scope() as s:
        s.get(OutputChannel, 1).logo = {"kind": "upload", "file": name}
        settings_store.set_many(s, {"public_base_url": "http://192.168.1.60:8080/"})
    assert icon() == [f"http://192.168.1.60:8080/logos/{name}"]
    with db.session_scope() as s:
        s.get(OutputChannel, 1).logo = {"kind": "none"}
    assert icon() == []


# ------------------------------------------------------------------ backups


def test_logo_choices_and_uploads_move_with_a_backup(dirs):
    db.init_engine(f"sqlite:///{dirs / 'old.db'}")
    name = logos.save_upload(PNG)
    with db.session_scope() as s:
        s.add_all([Source(id=1, name="Guru", kind="url", location="http://g"),
                   Source(id=2, name="Ganja", kind="url", location="http://j")])
        s.add_all([OutputChannel(id=1, dispatcharr_id=101, name="ESPN", selected=True,
                                 logo={"kind": "source", "source_id": 2, "xmltv_id": "espn"}),
                   OutputChannel(id=2, dispatcharr_id=102, name="Local 5", selected=True, logo={"kind": "upload", "file": name}),
                   OutputChannel(id=3, dispatcharr_id=103, name="QVC", logo={"kind": "none"})])
        s.flush()
        s.add_all([ChannelMapping(channel_id=1, source_id=1, xmltv_id="ESPN.us", rank=0),
                   ChannelMapping(channel_id=1, source_id=2, xmltv_id="espn", rank=1)])
        data = backup.export(s)
    by_name = {c["name"]: c for c in data["channels"]}
    assert by_name["ESPN"]["logo"] == {"kind": "source", "source": "Ganja", "xmltv_id": "espn"}
    assert by_name["QVC"]["logo"] == {"kind": "none"}  # kept for its logo alone
    assert list(data["logo_files"]) == [name]

    (config.LOGOS_DIR / name).unlink()  # a fresh install, without the file
    db.init_engine(f"sqlite:///{dirs / 'new.db'}")
    with db.session_scope() as s:
        s.add(Source(id=5, name="Ganja", kind="url", location="http://j"))  # other ids here
        s.add_all([OutputChannel(id=7, dispatcharr_id=101, name="ESPN"), OutputChannel(id=8, dispatcharr_id=102, name="Local 5"),
                   OutputChannel(id=9, dispatcharr_id=103, name="QVC")])
    with db.session_scope() as s:
        result = backup.apply(s, data, "replace")
    assert result["channels"]["logos"] == 3 and not result["warnings"]
    with db.session_scope() as s:
        got = {c.name: c.logo for c in s.scalars(select(OutputChannel))}
    assert got["ESPN"] == {"kind": "source", "source_id": 5, "xmltv_id": "espn"}  # Ganja, by name
    assert got["Local 5"] == {"kind": "upload", "file": name} and logos.upload_path(name).read_bytes() == PNG
    assert got["QVC"] == {"kind": "none"}


# ------------------------------------------------------------------ readable logos


def png(color, see_through=True, size=(40, 20)):
    """A logo: a `color` block on a see-through (or white) background."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGBA", size, (0, 0, 0, 0) if see_through else (255, 255, 255, 255))
    ImageDraw.Draw(im).rectangle((5, 5, 30, 15), fill=color)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def drawn(*shapes, size=(200, 60), background=(0, 0, 0, 0)):
    """A logo made of (box, colour) rectangles."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGBA", size, background)
    for box, colour in shapes:
        ImageDraw.Draw(im).rectangle(box, fill=colour)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


BLACK, NAVY, RED, WHITE = (0, 0, 0, 255), (25, 48, 90, 255), (200, 20, 30, 255), (250, 250, 250, 255)


def test_measuring_logos():
    hard = lambda *shapes, **kw: logos.measure(drawn(*shapes, **kw))["dark"]  # noqa: E731
    assert hard(((10, 10, 190, 50), BLACK))  # black on see-through
    assert hard(((10, 10, 190, 50), NAVY))  # navy too
    assert not hard(((10, 10, 190, 50), WHITE))
    assert not hard(((10, 10, 190, 50), RED))  # bright colours show, even when not light
    assert hard(((5, 10, 45, 50), RED), ((60, 10, 195, 50), BLACK))  # black lettering beside a red emblem
    assert not hard(((5, 5, 195, 55), NAVY), ((30, 15, 170, 45), WHITE))  # white lettering on a navy box
    assert not hard(((30, 15, 170, 45), BLACK), background=WHITE)  # black lettering on a white box
    assert hard(((5, 5, 195, 55), NAVY), ((150, 5, 153, 55), WHITE))  # a sliver of white is no help
    assert not hard(((5, 10, 150, 50), RED), ((160, 10, 195, 50), BLACK))  # a little black beside it
    assert logos.measure(png((0, 0, 0, 255))) == {"ok": True, "dark": True, "light": False}
    assert logos.measure(b"<!DOCTYPE html><html>GitHub</html>") == {"ok": False, "dark": None, "light": None}  # a web page
    assert logos.measure(SVG) == {"ok": True, "dark": None, "light": None}


def test_measuring_logos_for_a_light_guide():
    hard = lambda *shapes, **kw: logos.measure(drawn(*shapes, **kw))["light"]  # noqa: E731
    assert hard(((10, 10, 190, 50), WHITE))  # white on see-through
    for colour in (BLACK, NAVY, RED, (255, 200, 0, 255)):  # gold too
        assert not hard(((10, 10, 190, 50), colour))
    assert hard(((5, 10, 45, 50), RED), ((60, 10, 195, 50), WHITE))  # white lettering beside a red emblem
    assert not hard(((5, 5, 195, 55), NAVY), ((30, 15, 170, 45), WHITE))  # white lettering on a navy box
    assert not hard(((30, 15, 170, 45), BLACK), background=WHITE)  # a white box with black lettering
    # An emblem edged in white beside white lettering ("NBC 10"): no box behind it.
    assert hard(((5, 5, 60, 55), WHITE), ((10, 10, 55, 50), RED), ((70, 5, 125, 55), WHITE), ((135, 5, 195, 55), WHITE))


def test_logos_for_a_light_guide(monkeypatch):
    gracenote(monkeypatch, HISTORIES)
    dark, light = FOX.format("d", "ab"), FOX.format("l", "ab")
    assert logos.twin(dark, light=True) == light and logos.twin(light, light=True) is None
    icons = {(1, "a"): dark, (2, "b"): "https://b/logo.png"}
    found = {dark: {"ok": True, "dark": False, "light": True}}
    pick = lambda choice=None, **kw: resolve(choice, icons=icons, info=lambda u: found.get(u), **{"light": True, **kw}).url  # noqa: E731
    assert pick() == "https://b/logo.png" and pick(light=False) == dark
    found[light] = {"ok": True, "dark": True, "light": False}
    assert pick() == light and pick(light=False) == dark
    # A version picked for one background stays, whatever the setting.
    choice = {"kind": "source", "source_id": 1, "xmltv_id": "a", "twin": "light"}
    assert logos.clean_choice(choice) == choice and pick(choice, light=False) == pick(choice) == light
    # The newest: CBS's 2020 design was only made for light backgrounds.
    assert logos.newest_logos(CBS.format("d", "aa"), light=True) == [CBS.format("l", "ac")]
    assert logos.logo_kind(CBS.format("l", "ac"), CBS.format("d", "aa"), light=True) == "newest"
    assert logos.newest_logos(TNT4.format("d", "aa"), light=True) == [TNT4.format("l", "ae")]


# ------------------------------------------------------------------ local stations

US = "countries/united-states/us-local/"
STATION_FILES = [US + f for f in (
    "abc-7-wabc-us.png", "nbc-10-wbts-cd-us.png", "abc-13-wham-us.png", "cw/cw-wham-dt2-us.png", "abc-7-kgo-us.png",
    "abc-13-ktnv-hz-us.png", "abc-13-ktnv-us.png", "univision-us.png")] + ["countries/united-states/abc-us.png", "README.md"]


@pytest.fixture
def stations(dirs):
    (dirs / "station-logos.json").write_text(json.dumps({"fetched_at": 1, "stations": stationlogos.build(STATION_FILES)}), encoding="utf-8")


def files(name):
    return [m["url"].rsplit("/", 1)[1] for m in stationlogos.listed(name)]


def test_a_stations_logos_are_found_by_call_sign(stations):
    assert files("ABC - New York, NY (WABC)") == files("US: WABC New York HD") == ["abc-7-wabc-us.png"]
    assert files("NBC - Boston, MA (WBTS)") == files("NBC 10 (WBTS-CD)") == ["nbc-10-wbts-cd-us.png"]
    assert files("ABC - Las Vegas (KTNV)") == ["abc-13-ktnv-us.png", "abc-13-ktnv-hz-us.png"]  # the plain one first
    # A station on two networks: the channel's own.
    assert files("CW - Rochester (WHAM)") == ["cw-wham-dt2-us.png"] and files("ABC - Rochester (WHAM)") == ["abc-13-wham-us.png"]
    assert files("MeTV - New York (WABC)") == files("NBC - New York (WABC)") == []  # not the station's main channel
    assert files("ABC") == files("WEST Coast ABC") == files("HBO (WEST)") == files("KIDS TV") == files("ABC (WZZZ)") == []


def test_a_sources_logo_that_names_the_station(stations):
    network, own = "https://e.tmsimg.com/s10003_ld_h15_ac.png", "https://x/?u=https%3A%2F%2Fr.com%2FABC-WFTS-Tampa.png"
    assert stationlogos.own_logos("ABC - Tampa, FL (WFTS)", [network, own]) == [own]
    assert stationlogos.own_logos("ABC", [network, own]) == []
    assert stationlogos.names_station("https://l/abc7wabcnewyorkny.png", "WABC")
    assert not stationlogos.names_station("https://l/cbslosangeles.png", "WCBS")  # another city's
    assert stationlogos.names_station("https://l/ABC%207%20-%20KGO.png", "KGO")
    assert not stationlogos.names_station("https://l/bangkgold.png", "KGO")
    # Automatic: ahead of the network's, if it's easy to see; the setting is named only when it's its doing.
    icons = {(1, "a"): network, (2, "b"): own}
    kw = {"icons": icons, "stations": lambda urls: stationlogos.own_logos("ABC - Tampa, FL (WFTS)", urls)}
    got = resolve(None, **kw)
    assert (got.url, got.via) == (own, "station")
    got = resolve(None, info=lambda u: {"ok": True, "dark": u == own}, **kw)
    assert (got.url, got.via) == (network, None)
    got = resolve(None, info=lambda u: {"ok": True, "dark": u == network}, **kw)
    assert (got.url, got.via) == (own, None)
    assert resolve({"kind": "none"}, **kw).url is None


def test_the_station_list_is_downloaded_once_a_day(dirs, monkeypatch):
    replies = [httpx.Response(200, json={"tree": [{"path": p} for p in STATION_FILES]}), httpx.Response(403), httpx.Response(200, json={"tree": []})]
    real = httpx.Client
    monkeypatch.setattr(stationlogos.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(
        lambda r: replies.pop(0)), headers=kw.get("headers")))
    assert stationlogos.refresh() is True and stationlogos.refresh() is False  # fresh enough
    assert stationlogos.status()["stations"] == 5
    assert stationlogos.refresh(force=True) is False and stationlogos.refresh(force=True) is False  # refused, then empty
    assert not replies and stationlogos.status()["stations"] == 5  # the list here is kept


def test_station_logos_and_the_background_in_the_app(client, stations):
    c, builds = client
    with db.session_scope() as s:
        s.get(OutputChannel, 1).name = "ABC - New York, NY (WABC)"
    logo = lambda: c.get("/api/guide").json()["channels"][0]  # noqa: E731
    data = c.get("/api/channels/1/logos").json()
    assert [m["name"] for m in data["stations"]] == ["WABC"] and "is off" in data["stations"][0]["why"]
    assert logo()["logo"] == "https://g/espn.png" and data["background"] == c.get("/api/status").json()["logo_background"] == "dark"
    assert c.put("/api/settings", json={"logo_stations": True, "logo_background": "light"}).status_code == 200 and builds
    assert logo()["logo"].endswith("/abc-7-wabc-us.png") and logo()["logo_via"] == "station"
    data = c.get("/api/channels/1/logos").json()
    assert data["background"] == "light" and "Automatic uses this" in data["stations"][0]["why"]
    with db.session_scope() as s:
        assert any(u.endswith("/abc-7-wabc-us.png") for u in logos.candidate_urls(s))
    assert c.put("/api/settings", json={"logo_background": "blue"}).status_code == 400


def test_a_server_that_refuses_programs_isnt_a_broken_logo(client, monkeypatch):
    c, _ = client
    logos._save_checks({"https://g/espn.png": {"ok": True, "dark": True, "at": 1, "v": 1}})
    calls = []
    def reply(request):  # noqa: E306
        calls.append(str(request.url))
        return httpx.Response(403, text="Please respect our robot policy https://w.wiki/4wJS when crawling us.")
    serve(monkeypatch, reply)
    scheduler.job_check_logos()
    check = logos.check_info("https://g/espn.png")
    assert (check["ok"], check["dark"], check["refused"]) == (True, True, True)  # as it was found before
    calls.clear()
    scheduler.job_check_logos()
    assert not calls  # not asked again this week


def test_busy_servers_are_asked_again():
    import httpx

    replies = {"https://a/busy.png": httpx.Response(429), "https://a/down.png": httpx.Response(503),
               "https://a/gone.png": httpx.Response(404), "https://a/ok.png": httpx.Response(200, content=png(WHITE))}
    with httpx.Client(transport=httpx.MockTransport(lambda r: replies[str(r.url)])) as http:
        got = {u: logos.check_url(http, u) for u in replies}
    assert got["https://a/busy.png"] is None and got["https://a/down.png"] is None  # tried next time
    assert got["https://a/gone.png"]["ok"] is False and got["https://a/ok.png"]["dark"] is False
    assert got["https://a/ok.png"]["v"] == logos.CHECK_VERSION


def gracenote(monkeypatch, histories):
    """Gracenote stations' logo histories, as find_history would have found them."""
    monkeypatch.setattr(logos, "gracenote_history", lambda station: histories.get(station))


Y2015, Y2018, Y2020, Y2022, Y2023 = 1436313600, 1518024268, 1602691228, 1664548007, 1689767788
FOX = "https://zpmc.tmsimg.com/h3/NowShowing/10212/s10212_l{}_h15_{}.png"
TNT4 = "https://ebyl.tmsimg.com/assets/s46594_l{}_h15_{}.png"
CBS = "https://ebyl.tmsimg.com/assets/s10098_l{}_h15_{}.png"


def station(url):
    return logos.gracenote_parts(url)[0]


HISTORIES = {
    station(FOX.format("d", "aa")): {"d": {"aa": Y2015, "ab": Y2018 + 5}, "l": {"aa": Y2015 + 3, "ab": Y2018}},
    # The two series numbered apart: ll "ae" (2023) goes with ld "ad"; ll "ad" (2022) with ld "ac".
    station(TNT4.format("d", "aa")): {"d": {"aa": Y2015, "ab": Y2018, "ac": Y2022 + 60, "ad": Y2023},
                                      "l": {"aa": Y2015 + 4, "ab": Y2018 + 8, "ad": Y2022, "ae": Y2023 + 53}},
    # The newest design (2020) only for light backgrounds.
    station(CBS.format("d", "aa")): {"d": {"aa": Y2015, "ab": Y2018}, "l": {"aa": Y2015, "ab": Y2018, "ac": Y2020}},
}


def test_gracenote_twins(monkeypatch):
    gracenote(monkeypatch, HISTORIES)
    assert logos.twin(FOX.format("l", "ab")) == FOX.format("d", "ab")
    assert logos.twin(TNT4.format("l", "ae")) == TNT4.format("d", "ad")  # found by date, not by letter
    assert logos.twin(TNT4.format("l", "ad")) == TNT4.format("d", "ac")
    assert logos.twin(CBS.format("l", "ac")) is None  # no dark one uploaded with it
    assert logos.twin(CBS.format("l", "ac") + "?w=360") is None
    assert logos.twin(FOX.format("l", "ab").replace(".png", ".png?w=360")) == FOX.format("d", "ab").replace(".png", ".png?w=360")
    assert logos.twin(FOX.format("d", "ab")) is None  # already for dark
    assert logos.twin("https://ebyl.tmsimg.com/assets/s99999_ll_h15_aa.png") is None  # history not known yet
    assert logos.twin("https://example.com/s10003_ll_h15_ac.png") is None


def test_automatic_prefers_a_readable_logo(monkeypatch):
    gracenote(monkeypatch, HISTORIES)
    light = FOX.format("l", "ab")
    icons = {(1, "a"): light, (2, "b"): "https://b/logo.png"}
    found = {light: {"ok": True, "dark": True}}
    pick = lambda **kw: resolve(None, icons=icons, info=lambda u: found.get(u), **kw).url  # noqa: E731
    assert pick() == "https://b/logo.png"  # A's is dark: B's, ranked lower, reads
    found[logos.twin(light)] = {"ok": True, "dark": False}
    assert pick() == logos.twin(light)  # A's own version for dark backgrounds, once it's known to be there
    found[logos.twin(light)] = {"ok": False, "dark": None}
    found["https://b/logo.png"] = {"ok": True, "dark": True}
    assert pick() == light  # nothing reads: the best-ranked that loads
    found[light] = {"ok": False, "dark": None}
    assert pick() == "https://b/logo.png"  # A's doesn't load at all
    assert resolve(None, icons=icons).url == light  # nothing checked yet: as before
    # A pick is followed even when dark; a picked twin while it's there.
    assert resolve({"kind": "source", "source_id": 1, "xmltv_id": "a"}, icons=icons, info=lambda u: found.get(u)).url == light
    found[logos.twin(light)] = {"ok": True, "dark": False}
    twin_pick = {"kind": "source", "source_id": 1, "xmltv_id": "a", "twin": True}
    assert resolve(twin_pick, icons=icons, info=lambda u: found.get(u)).url == logos.twin(light)
    assert logos.clean_choice(twin_pick) == twin_pick


def big(image: bytes) -> bytes:
    """An image as big as a real logo (a few dozen bytes is a placeholder's size)."""
    return image + b"\0" * logos.PLACEHOLDER_BYTES


def gracenote_server(files):
    """A fake logo server: address -> (uploaded, image); a 404 for any other."""
    import httpx
    from email.utils import formatdate

    calls = []

    def reply(request):
        calls.append((request.method, str(request.url)))
        found = files.get(str(request.url))
        if found is None:
            return httpx.Response(404)
        when, body = found
        return httpx.Response(200, headers={"last-modified": formatdate(when, usegmt=True)}, content=body)

    return reply, calls


def serve(monkeypatch, reply):
    import httpx

    real = httpx.Client
    monkeypatch.setattr(logos.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(reply), **kw))


def test_logos_are_checked_in_the_background(client, monkeypatch):
    c, builds = client
    light, dark = FOX.format("l", "ab"), FOX.format("d", "ab")
    with db.session_scope() as s:  # ESPN's sources: Guru's is a dark logo for light backgrounds, Ganja's reads
        s.query(SourceChannel).filter_by(source_id=1).update({"icon": light})
        s.query(SourceChannel).filter_by(source_id=2, xmltv_id="espn").update({"icon": "https://j/espn.png"})
    files = {light: (Y2018, big(png(BLACK))), dark: (Y2018 + 5, big(png(WHITE))),
             FOX.format("l", "aa"): (Y2015, big(png(BLACK))), FOX.format("d", "aa"): (Y2015, big(png(BLACK))),
             "https://j/espn.png": (Y2015, png(RED))}
    reply, calls = gracenote_server(files)
    serve(monkeypatch, reply)
    assert c.get("/api/guide").json()["channels"][0]["logo"] == light  # not checked yet: as before
    scheduler.job_check_logos()
    heads = [u for m, u in calls if m == "HEAD"]
    assert set(heads) >= {light, dark, FOX.format("d", "ac"), FOX.format("l", "ad")}  # the station's history
    assert sorted(u for m, u in calls if m == "GET") == sorted([light, dark, "https://j/espn.png", "https://o/espn.png"])
    assert builds  # ESPN's logo changed: rebuild
    assert c.get("/api/guide").json()["channels"][0]["logo"] == dark
    data = c.get("/api/channels/1/logos").json()
    assert [(e["url"], e["twin"], e["check"]["dark"]) for e in data["sources"][:2]] == [(dark, True, False), (light, False, True)]
    assert data["sources"][-1]["check"]["ok"] is False and data["auto"]["url"] == dark
    calls.clear()
    builds.clear()
    scheduler.job_check_logos()
    assert not calls and not builds  # looked up and checked this week already


# ------------------------------------------------------------------ newest Gracenote versions


GN = "https://ebyl.tmsimg.com/assets/s46594_ld_h15_{}.png"


def test_gracenote_versions():
    assert logos.version_code(GN.format("ad")) == "ad"
    assert logos.gracenote_parts("https://zpmc.tmsimg.com/h3/NowShowing/11456/s10212_ll_h15_ab.png?w=360") == (
        "https://zpmc.tmsimg.com/h3/NowShowing/11456/s10212_l*_h15_**.png", "l", "ab")
    assert logos.version_code("https://ebyl.tmsimg.com/assets/GNLZZGG0027JLHC.png") is None
    assert logos.version_code("https://example.com/s46594_ld_h15_aa.png") is None
    assert logos.gracenote_url(station(GN.format("aa")), "l", "ac") == TNT4.format("l", "ac")
    assert [logos.next_code(c) for c in ("aa", "az", "zy", "zz")] == ["ab", "ba", "zz", None]


def test_finding_a_stations_history():
    import httpx

    files = {TNT4.format("d", c): (when, big(png(WHITE))) for c, when in (("aa", Y2015), ("ab", Y2018), ("ad", Y2023))}
    files[TNT4.format("d", "ae")] = (Y2023 + 99, drawn(size=(1, 1)))  # a retired logo's placeholder
    files.update({TNT4.format("l", c): (when, big(png(BLACK))) for c, when in (("aa", Y2015), ("ae", Y2023))})
    reply, calls = gracenote_server(files)
    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        rec = logos.find_history(http, station(TNT4.format("d", "aa")))
    # One missing letter is passed over (ld "ac"), two in a row end a series; only HEADs, nothing downloaded.
    assert rec == {"d": {"aa": Y2015, "ab": Y2018, "ad": Y2023}, "l": {"aa": Y2015}}
    assert {m for m, _ in calls} == {"HEAD"}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429))) as http:
        assert logos.find_history(http, station(TNT4.format("d", "aa"))) is None  # asked again next time


def test_empty_images_dont_load():
    assert logos.measure(drawn(size=(1, 1)))["ok"] is False
    assert logos.measure(drawn(size=(200, 60)))["ok"] is False  # all see-through


def test_automatic_with_newest_versions_and_iptv_org_first(monkeypatch):
    gracenote(monkeypatch, HISTORIES)
    newest = logos.newest_logos
    # TNT Sports 4: the newest design is ll "ae" (2023); its dark one is ld "ad".
    assert newest(TNT4.format("d", "aa")) == [TNT4.format("d", "ad"), TNT4.format("l", "ae")]
    # CBS: the newest design (2020) is only for light backgrounds; then the newest for dark (2018).
    assert newest(CBS.format("d", "aa")) == [CBS.format("l", "ac"), CBS.format("d", "ab")]
    assert newest("https://k/logo.png") == ["https://k/logo.png"]
    assert newest("https://ebyl.tmsimg.com/assets/s99999_ld_h15_aa.png") == ["https://ebyl.tmsimg.com/assets/s99999_ld_h15_aa.png"]

    icons = {(1, "a"): CBS.format("d", "aa"), (2, "b"): "https://k/logo.png"}
    found: dict = {}
    info = lambda u: found.get(u)  # noqa: E731
    assert resolve(None, icons=icons, newest=newest).url == CBS.format("l", "ac")  # not checked yet
    found[CBS.format("l", "ac")] = {"ok": True, "dark": True}
    assert resolve(None, icons=icons, newest=newest, info=info).url == CBS.format("d", "ab")  # the newest for dark
    assert resolve(None, icons=icons, info=info).url == CBS.format("d", "aa")  # setting off
    pick = {"kind": "source", "source_id": 1, "xmltv_id": "a"}
    assert resolve(pick, icons=icons, newest=newest, info=info).url == CBS.format("d", "aa")  # picks stay as picked
    found[CBS.format("d", "ab")] = {"ok": True, "dark": True}
    assert resolve(None, icons=icons, newest=newest, info=info).url == "https://k/logo.png"  # next source, not aa

    iptv = lambda: [{"url": "https://i/logo.png"}]  # noqa: E731
    order = lambda **kw: resolve(None, icons=icons, iptv=iptv, prefer_iptv=True, info=info, **kw).url  # noqa: E731
    found.clear()
    assert order() == CBS.format("d", "aa")  # Gracenote's still first
    found[CBS.format("d", "aa")] = {"ok": True, "dark": True}
    assert order() == "https://i/logo.png"  # then iptv-org's, ahead of source 2's own
    assert resolve(None, icons=icons, iptv=iptv, info=info).url == "https://k/logo.png"  # setting off
    assert resolve(None, icons={(2, "b"): "https://k/logo.png"}, iptv=iptv, prefer_iptv=True).url == "https://i/logo.png"


def test_newest_versions_are_found_when_the_setting_is_on(client, monkeypatch):
    c, builds = client
    with db.session_scope() as s:
        s.query(SourceChannel).filter_by(source_id=1).update({"icon": CBS.format("d", "aa")})
    files = {CBS.format("d", "aa"): (Y2015, big(png(WHITE))), CBS.format("d", "ab"): (Y2018, big(png(WHITE))),
             CBS.format("l", "aa"): (Y2015, big(png(NAVY))), CBS.format("l", "ab"): (Y2018, big(png(NAVY))),
             CBS.format("l", "ac"): (Y2020, big(png(NAVY)))}
    reply, calls = gracenote_server(files)
    serve(monkeypatch, reply)
    scheduler.job_check_logos()
    assert CBS.format("l", "ac") not in [u for m, u in calls if m == "GET"]  # setting off: newest not checked
    assert c.get("/api/guide").json()["channels"][0]["logo"] == CBS.format("d", "aa")
    assert c.put("/api/settings", json={"logo_newest_gracenote": True}).status_code == 200
    builds.clear()
    scheduler.job_check_logos()
    assert builds  # the newest were checked: ESPN's logo changed
    # The 2020 design is navy, hard to see on dark: the newest made for dark backgrounds (2018).
    assert c.get("/api/guide").json()["channels"][0]["logo"] == CBS.format("d", "ab")
    data = c.get("/api/channels/1/logos").json()
    assert data["newest"] is True and [(e["url"], e["newest"], e["twin"]) for e in data["sources"][:3]] == [
        (CBS.format("l", "ac"), True, False), (CBS.format("d", "ab"), True, False), (CBS.format("d", "aa"), False, False)]
    assert [(e["kind"], e["uploaded"], e["series"]) for e in data["sources"][:3]] == [
        ("newest", Y2020, "l"), ("newest_dark", Y2018, "d"), ("given", Y2015, "d")]
    assert (data["auto"]["url"], data["auto"]["via"]) == (CBS.format("d", "ab"), "newest_dark")
    calls.clear()
    scheduler.job_check_logos()
    assert not calls  # looked this week already


def test_any_tmsimg_logo_counts_as_gracenotes_for_the_iptv_org_preference():
    icons = {(1, "a"): "https://ebyl.tmsimg.com/assets/GNLZZGG0027JLHC.png", (2, "b"): "https://k/logo.png"}
    iptv = lambda: [{"url": "https://i/logo.png"}]  # noqa: E731
    got = resolve(None, icons=icons, iptv=iptv, prefer_iptv=True).url
    assert got == "https://ebyl.tmsimg.com/assets/GNLZZGG0027JLHC.png"


def test_which_setting_gave_a_logo(monkeypatch):
    gracenote(monkeypatch, HISTORIES)
    icons = {(1, "a"): TNT4.format("d", "aa"), (2, "b"): "https://k/logo.png"}
    iptv = lambda: [{"url": "https://i/logo.png"}]  # noqa: E731
    assert resolve(None, icons=icons).via is None
    assert resolve(None, icons=icons, newest=logos.newest_logos).via == "newest"
    cbs = {(1, "a"): CBS.format("d", "aa")}
    hard = {CBS.format("l", "ac"): {"ok": True, "dark": True}}
    got = resolve(None, icons=cbs, newest=logos.newest_logos, info=lambda u: hard.get(u))
    assert (got.url, got.via) == (CBS.format("d", "ab"), "newest_dark")  # the newest for dark, an older design
    found = {TNT4.format("d", "aa"): {"ok": True, "dark": True}}
    got = resolve(None, icons=icons, iptv=iptv, prefer_iptv=True, info=lambda u: found.get(u))
    assert (got.url, got.via) == ("https://i/logo.png", "prefer_iptv")
    assert resolve(None, icons={}, iptv=iptv, fill=True).via == "fill"
    light = FOX.format("l", "ab")  # a twin isn't a setting's doing
    got = resolve(None, icons={(1, "a"): light}, info=lambda u: {"ok": True, "dark": False})
    assert (got.url, got.via) == (FOX.format("d", "ab"), None)
    assert resolve({"kind": "url", "url": "https://x/y.png"}, icons=icons, newest=logos.newest_logos).via is None


def test_the_channel_list_finds_logos_from_a_setting(client):
    c, _ = client
    assert c.get("/api/channels", params={"logo": "setting"}).json() == []
    iptv_list(IPTV_CHANNELS, IPTV_LOGOS)  # ESPN's in iptv-org's list, by name
    assert c.put("/api/settings", json={"logo_prefer_iptv": True}).status_code == 200
    rows = c.get("/api/channels", params={"logo": "setting"}).json()
    assert [(r["name"], r["logo"]["url"], r["logo"]["via"]) for r in rows] == [("ESPN", "https://i/espn.png", "prefer_iptv")]
    assert c.get("/api/guide").json()["channels"][0]["logo_via"] == "prefer_iptv"
