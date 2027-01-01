"""What attacking a throwaway copy found, December 2026."""

import gzip
import json
import logging

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, backup, config, db, guard, logos, redact, settings_store
from app.main import app
from app.models import Source
from app.sources import xmltv_parser
from app.sources.xmltv_parser import parse_file

LOGIN = {"username": "me", "password": "made-up-pass"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "b", raising=False)
    db.init_engine(f"sqlite:///{tmp_path / 'a.db'}")
    monkeypatch.setattr(auth, "guesses", auth.Guesses())
    return TestClient(app)


@pytest.fixture
def locked(client):
    assert client.post("/api/auth/configure", json={"enabled": True, **LOGIN}).status_code == 200
    return client


# ------------------------------------------------------------------ passwords and sessions


def test_guessing_has_to_wait(locked):
    other = TestClient(app)
    codes = [other.post("/api/auth/login", json={**LOGIN, "password": f"guess{i}"}).status_code for i in range(10)]
    assert codes == [401] * 8 + [429] * 2
    r = other.post("/api/auth/login", json=LOGIN)  # the right one waits too, or it'd be told apart
    assert r.status_code == 429 and "Try again in 5 minutes" in r.json()["detail"] and int(r.headers["retry-after"]) > 200
    assert locked.get("/api/settings").status_code == 200  # logged in already


def test_the_right_password_clears_the_count(locked):
    other = TestClient(app)
    for _ in range(3):
        for _ in range(7):
            assert other.post("/api/auth/login", json={**LOGIN, "password": "no"}).status_code == 401
        assert other.post("/api/auth/login", json=LOGIN).status_code == 200


def test_made_up_addresses_share_a_limit():
    g = auth.Guesses()
    for i in range(g.ALL):
        g.start(f"10.0.0.{i}")
    with pytest.raises(HTTPException) as e:
        g.start("10.1.1.1")
    assert e.value.status_code == 429
    g.wrong = [(t - g.WINDOW, a) for t, a in g.wrong]
    g.start("10.1.1.1")
    assert len(g.wrong) == 1


def test_a_wrong_username_checks_a_password_too(monkeypatch):
    seen = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda p, h: seen.append(h) or real(p, h))
    values = {"auth_username": "me", "auth_password_hash": auth.hash_password("made-up-pass")}
    assert auth.check_login("me", "made-up-pass", values)
    assert not auth.check_login("you", "made-up-pass", values) and not auth.check_login("me", "no", values)
    assert not auth.check_login("", "nobody", {}) and len(seen) == 4


def works(cookie):
    return TestClient(app, cookies={auth.COOKIE: cookie}).get("/api/settings").status_code == 200


def test_sessions_end(locked):
    first, second = locked.cookies[auth.COOKIE], TestClient(app)
    second.post("/api/auth/login", json=LOGIN)
    copy = second.cookies[auth.COOKIE]
    assert works(first) and works(copy)
    second.post("/api/auth/logout")
    assert works(first) and not works(copy)
    assert "revoked_sessions" not in locked.get("/api/settings").json()
    locked.post("/api/auth/configure", json={"enabled": True, "username": "me", "password": "another-pass"})
    assert not works(first) and works(locked.cookies[auth.COOKIE])
    old = locked.cookies[auth.COOKIE]
    locked.post("/api/auth/configure", json={"enabled": True, "username": "renamed", "password": ""})
    assert not works(old) and works(locked.cookies[auth.COOKIE])


def test_the_cookie_over_https(locked):
    r = TestClient(app, base_url="https://testserver").post("/api/auth/login", json=LOGIN)
    assert "Secure" in r.headers["set-cookie"]
    assert "Secure" not in TestClient(app).post("/api/auth/login", json=LOGIN).headers["set-cookie"]


# ------------------------------------------------------------------ requests


@pytest.mark.parametrize("headers, ok", [
    ({}, True), ({"origin": "http://testserver"}, True), ({"origin": "http://evil.example"}, False), ({"origin": "null"}, False),
    ({"origin": "http://testserver:9000"}, True),  # a proxy that drops the port from Host
    ({"origin": "http://nas:8181", "host": "nas:8181"}, True), ({"origin": "http://nas:9000", "host": "nas:8181"}, False),
    ({"origin": "https://epg.example", "host": "app:8080", "x-forwarded-host": "epg.example"}, True),
    ({"origin": "https://epg.example", "host": "app:8080", "sec-fetch-site": "same-origin"}, True),
    ({"origin": "http://epg.lan", "host": "app:8080"}, False),  # nginx passing nothing on: told apart by the app's own header
    ({"origin": "http://epg.lan", "host": "app:8080", "x-epg-alligator": "1"}, True),
    ({"origin": "http://testserver", "sec-fetch-site": "cross-site"}, False), ({"sec-fetch-site": "same-site"}, False)])
def test_changes_from_other_sites(client, headers, ok):
    r = client.post("/api/auth/logout", headers=headers)
    assert r.status_code == (200 if ok else 403)
    assert client.get("/api/status", headers=headers).status_code == 200  # reading is the browser's to guard


def test_another_site_cant_send_the_apps_own_header(client):
    r = client.options("/api/auth/logout", headers={"origin": "http://evil.example", "access-control-request-method": "POST",
                                                    "access-control-request-headers": "x-epg-alligator"})
    assert r.status_code == 405 and not [h for h in r.headers if h.startswith("access-control")]  # the browser stops there


def test_refused_before_the_body_is_read(locked, monkeypatch):
    read = []

    def body():
        for _ in range(50):
            read.append(1)
            yield b"x" * 1000

    kind = {"content-type": "multipart/form-data; boundary=x"}
    r = TestClient(app).post("/api/sources/upload", content=body(), headers=kind)
    assert r.status_code == 401
    monkeypatch.setattr(guard, "UPLOAD_LIMIT", 10_000)
    r = locked.post("/api/sources/upload", content=b"x" * 20_000, headers=kind)
    assert r.status_code == 413 and "too big" in r.json()["detail"]
    head = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.xml"\r\n\r\n'
    r = locked.post("/api/sources/upload", content=iter([head, b"x" * 20_000, b"\r\n--x--\r\n"]), headers=kind)  # no length given
    assert r.status_code == 413


def test_every_change_needs_the_login(locked):
    out = TestClient(app)
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if path in ("/api/health", "/api/status", *guard.OPEN):
                continue
            url = path
            while "{" in url:
                url = url[: url.index("{")] + "1" + url[url.index("}") + 1 :]
            assert out.request(method, url).status_code == 401, (method, path)


def test_page_headers(client):
    h = client.get("/api/health").headers
    assert h["content-security-policy"] == "frame-ancestors 'self'" and h["x-content-type-options"] == "nosniff"


# ------------------------------------------------------------------ passwords in addresses

ADDRESS = "http://me:pa55word@host.example/get.php?username=me&password=s3cret&type=xmltv&api_key=k3y"
SHOWN = "http://me:***@host.example/get.php?username=me&password=***&type=xmltv&api_key=***"


def test_hiding():
    assert redact.hide(f"Client error for url '{ADDRESS}' (404)") == f"Client error for url '{SHOWN}' (404)"
    for plain in ("http://host:8080/epg.xml?days=7&monkey=1&author=x", "a = b", "12:30 mail me@example.com"):
        assert redact.hide(plain) == plain


def test_logs_hide_them(capsys):
    handler = logging.StreamHandler()
    logger = logging.getLogger("uvicorn.access")
    logger.addHandler(handler)
    try:
        redact.protect_logs()
        redact.protect_logs()
        try:
            raise ValueError(ADDRESS)
        except ValueError:
            logger.exception("Failed: %s", ADDRESS)
    finally:
        logger.removeHandler(handler)
    said = capsys.readouterr().err
    assert SHOWN in said and "s3cret" not in said and "pa55word" not in said and "Traceback" in said


def test_an_exported_file(client):
    with db.session_scope() as s:
        s.add_all([Source(name="A", kind="url", location=ADDRESS), Source(name="B", kind="url", location="http://b/x.xml")])
    data = client.get("/api/backup/export").json()
    assert [x["location"] for x in data["sources"]] == [SHOWN, "http://b/x.xml"]
    assert "s3cret" not in client.get("/api/backup/export", params={"secrets": True}).text  # no login is on
    with db.session_scope() as s:
        assert "s3cret" in json.dumps(backup.export(s))  # the app's own copy

    def address():
        with db.session_scope() as s:
            return s.scalar(select(Source.location).where(Source.name == "A"))

    r = client.post("/api/backup/import", json={"data": data})
    assert r.status_code == 200 and r.json()["warnings"] == [] and address() == ADDRESS
    with db.session_scope() as s:
        s.delete(s.scalar(select(Source).where(Source.name == "A")))
    r = client.post("/api/backup/import", json={"data": data})
    assert address() == SHOWN and any("leaves out the password" in w for w in r.json()["warnings"])


def test_a_source_without_its_password_says_so(client, tmp_path, monkeypatch):
    from app.sources import ingest

    monkeypatch.setattr(config, "SOURCES_DIR", tmp_path)
    monkeypatch.setattr(ingest, "_download", lambda *a: pytest.fail("asked the server anyway"))
    for address in (SHOWN, "http://me:***@h/x.xml", "http://h/x?token=***"):
        with db.session_scope() as s:
            src = Source(name=address, kind="url", location=address)
            s.add(src)
            s.flush()
            sid = src.id
        assert not ingest.refresh_source(sid)
        with db.session_scope() as s:
            assert "password was left out" in s.get(Source, sid).last_error
    assert not redact.left_out("http://h/***/x.xml") and not redact.left_out(ADDRESS)


# ------------------------------------------------------------------ guides made to use up the memory


@pytest.mark.parametrize("text, encoding", [
    ("<tv><!--" + " " * 3000 + "--></tv>", "utf-8"), ("<tv><!--" + " " * 3000 + "--></tv>", "utf-16"),
    ("<!--" + " " * 3000 + "--><tv></tv>", "utf-8"), ("<tv>" + "<x>y</x>" * 500 + "</tv>", "utf-16")])
def test_too_much_without_a_listing(tmp_path, monkeypatch, text, encoding):
    monkeypatch.setattr(xmltv_parser, "MAX_GAP", 2000)
    monkeypatch.setattr(xmltv_parser, "CHUNK", 500)
    (tmp_path / "g.xml").write_bytes(gzip.compress(text.encode(encoding)))
    with pytest.raises(ValueError, match="isn't a usable guide"):
        parse_file(tmp_path / "g.xml", None, lambda *a: None)


def test_too_big_unpacked_or_too_many_channels(tmp_path, monkeypatch):
    path = tmp_path / "g.xml"
    path.write_bytes(gzip.compress(b"<tv>" + b'<channel id="a"><display-name>A</display-name></channel>' * 50 + b"</tv>"))
    assert len(parse_file(path, None, lambda *a: None).channels) == 50
    monkeypatch.setattr(xmltv_parser, "MAX_CHANNELS", 40)
    with pytest.raises(ValueError, match="more than 40 channels"):
        parse_file(path, None, lambda *a: None)
    monkeypatch.setattr(xmltv_parser, "MAX_UNPACKED", 1000)
    with pytest.raises(ValueError, match="unpacks to more"):
        parse_file(path, None, lambda *a: None)


def test_the_secret_stays_out_of_settings(client):
    with db.session_scope() as s:
        settings_store.session_secret(s)
    assert "session_secret" not in client.get("/api/settings").json()


@pytest.mark.parametrize("kind, ok", [("PNG", True), ("JPEG", True), ("WEBP", True), ("GIF", True), ("TIFF", False), ("BMP", False)])
def test_pictures_that_are_opened(kind, ok):
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(out, kind)
    assert logos.measure(out.getvalue())["ok"] is ok
