"""Connecting to Dispatcharr and finding this app's own address: what setup relies on."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import address, backup, config, db, scheduler, settings_store
from app.dispatcharr import client as dclient
from app.dispatcharr import sources as dsources
from app.dispatcharr.client import DispatcharrClient, DispatcharrError
from app.models import Source


def connect(handler, url="http://dispatcharr:9191", **kw):
    c = DispatcharrClient(url, **({"api_key": "KEY"} | kw))
    c._http = httpx.Client(transport=httpx.MockTransport(handler))
    return c


@pytest.fixture(autouse=True)
def no_logins():
    dclient._tokens.clear()
    yield
    dclient._tokens.clear()


class Server:
    """A Dispatcharr that counts logins, and can forget the ones it gave out."""

    def __init__(self):
        self.logins, self.good = 0, set()

    def __call__(self, r):
        if r.url.path == "/api/accounts/token/":
            self.logins += 1
            if self.logins > 3:
                return httpx.Response(429, json={"detail": "slow down"})
            self.good.add(f"T{self.logins}")
            return httpx.Response(200, json={"access": f"T{self.logins}"})
        if r.headers.get("authorization", "").removeprefix("Bearer ") not in self.good:
            return httpx.Response(401, json={})
        return httpx.Response(200, json=[{"id": 1}])


def test_one_login_serves_many_clients():
    server = Server()
    account = {"auth_mode": "password", "username": "admin", "password": "pw"}
    for _ in range(6):
        assert connect(server, **account).test()["channels"] == 1
    assert server.logins == 1
    server.good.clear()  # it ran out: logged in again, once
    assert connect(server, **account).test()["ok"] and connect(server, **account).test()["ok"]
    assert server.logins == 2
    connect(server, **{**account, "password": "other"}).test()  # never on another password's login
    assert server.logins == 3
    with pytest.raises(DispatcharrError, match="Wait a minute") as e:
        connect(server, **{**account, "password": "third"}).test()
    assert "password" not in str(e.value)


def test_a_wrong_password_says_so():
    c = connect(lambda r: httpx.Response(401, json={}), auth_mode="password", username="a", password="b")
    with pytest.raises(DispatcharrError, match="didn't accept the username and password"):
        c.test()


def test_the_key_is_trimmed_and_never_shown():
    seen = []
    connect(lambda r: seen.append(r.headers["x-api-key"]) or httpx.Response(200, json=[]), api_key=" SECRET\n").test()
    assert seen == ["SECRET"]
    for bad in ("SEC RET", "SECRÉT"):
        with pytest.raises(DispatcharrError, match="Copy it again") as e:
            connect(lambda r: httpx.Response(200, json=[]), api_key=bad).test()
        assert bad not in str(e.value)


@pytest.mark.parametrize("answer", [httpx.Response(200, text="<html>"), httpx.Response(404, json={"detail": "Not Found"})])
def test_something_else_at_the_address(answer):
    with pytest.raises(DispatcharrError, match="isn't Dispatcharr. Check the address and port"):
        connect(lambda r: answer).test()
    with pytest.raises(DispatcharrError, match="Leave out the page: http://dispatcharr:9191$"):
        connect(lambda r: answer, url="http://dispatcharr:9191/login").test()


def test_a_page_address_isnt_a_wrong_password():
    c = connect(lambda r: httpx.Response(403, text="<html>"), url="http://dispatcharr:9191/login",
                auth_mode="password", username="a", password="b")
    with pytest.raises(DispatcharrError, match="Leave out the page: http://dispatcharr:9191$"):
        c.test()


@pytest.mark.parametrize("url, error, said", [
    ("http://localhost:9191", httpx.ConnectError("[Errno 111] Connection refused"), "localhost is this app's own container"),
    ("http://10.0.0.2:9191", httpx.ConnectError("[Errno 111] Connection refused"), "nothing is running at that address and port"),
    ("http://nope:9191", httpx.ConnectError("[Errno -2] Name or service not known"), "no machine named nope was found"),
    ("http://10.0.0.2:9191", httpx.ConnectTimeout("timed out"), "didn't answer in time"),
])
def test_why_nothing_answered(url, error, said):
    def fail(r):
        raise error
    with pytest.raises(DispatcharrError, match=said):
        connect(fail, url=url).test()


@pytest.mark.parametrize("url", ["dispatcharr:9191", "ftp://x", "http://", "http://x:port"])
def test_half_an_address(url):
    with pytest.raises(DispatcharrError, match="full address"):
        DispatcharrClient(url, api_key="k")


def test_a_new_install_knows_its_old_guide_by_name():
    own = lambda name, url, **v: dsources._is_own({"id": 9, "name": name, "url": url}, v)  # noqa: E731
    assert own("EPG Alligator", "http://10.0.0.60:8080/epg.xml")
    assert own("epg aggregator", "http://10.0.0.60:8080/output/epg.xml.gz")
    assert own("My guide", "http://x/epg.xml", dispatcharr_epg_source_name="My Guide")
    assert not own("EPG Alligator", "http://x/other.xml") and not own("Teamarr", "http://x/epg.xml")


# ------------------------------------------------------------------ this app's address


def answers(monkeypatch, **by_host):
    def get(url, **kw):
        found = by_host.get(httpx.URL(url).host.replace("-", "_").replace(".", "_"))
        if found is None:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, **found)
    monkeypatch.setattr(address.httpx, "get", get)


ME = {"json": {"ok": True, "instance": address.INSTANCE}}


def test_whether_an_address_leads_here(monkeypatch):
    answers(monkeypatch, epg_alligator=ME, other={"json": {"instance": "x"}}, page={"text": "<html>"}, odd={"json": []})
    assert address.problem("http://epg-alligator:8080/") is None
    assert "its own container" in address.problem("http://127.0.0.1:8080")
    assert "Couldn't connect" in address.problem("http://gone:8080")
    assert "must start with" in address.problem("epg-alligator:8080")
    for host in ("other", "page", "odd"):
        assert "Something other than this app" in address.problem(f"http://{host}:8080")


def test_an_address_that_works_is_suggested(monkeypatch):
    answers(monkeypatch, epg_alligator=ME)
    assert address.suggest("http://localhost:8081", "http://dispatcharr:9191") == "http://epg-alligator:8080"
    answers(monkeypatch, epg_alligator=ME, h=ME, **{"192_168_1_2": ME})
    assert address.suggest("http://localhost:8081", "http://192.168.1.2:9191") == "http://192.168.1.2:8081"
    assert address.suggest("http://h:8081", "") == "http://h:8081"  # the browser's, when it works
    answers(monkeypatch)
    assert address.suggest("http://localhost:8081", "") is None


# ------------------------------------------------------------------ through the API


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    config.ensure_dirs()
    db.init_engine(f"sqlite:///{tmp_path / 'a.db'}")
    for name in ("reschedule", "run_now", "request_build"):
        monkeypatch.setattr(scheduler, name, lambda *a, **kw: None)
    from app.api import backup as backup_api
    from app.main import app
    synced = []
    monkeypatch.setattr(backup_api, "sync_channels", lambda values: synced.append(values) or {})
    c = TestClient(app)
    c.synced = synced
    return c


def test_the_same_address_twice_asks_first(web):
    body = {"name": "Guide", "location": "http://x/us.xml"}
    assert web.post("/api/sources", json=body).status_code == 200
    again = {"name": "Again", "location": "HTTP://X/us.xml/"}
    r = web.post("/api/sources", json=again)
    assert r.status_code == 409 and r.json()["detail"] == "Guide already uses this address"
    made = web.post("/api/sources", json={**again, "same_address": True})
    assert made.status_code == 200
    # Editing it later without touching the address asks nothing.
    assert web.put(f"/api/sources/{made.json()['id']}", json={**again, "name": "Shifted"}).status_code == 200


def setup_file(secrets=False, **settings):
    return {"app": backup.APP, "format": backup.FORMAT, "secrets_included": secrets, "settings": settings, "sources": [],
            "channels": [{"dispatcharr_id": 1, "name": "ESPN", "selected": True}]}


OLD = {"dispatcharr_url": "http://old:9191", "dispatcharr_auth_mode": "password", "dispatcharr_username": "u"}


@pytest.mark.parametrize("data, first_run, url", [
    (setup_file(**OLD), True, "http://new:9191"),  # just typed in: it stays, whole
    (setup_file(**OLD), False, "http://new:9191"),  # the file couldn't connect with its own
    (setup_file(True, **OLD, dispatcharr_password="p"), True, "http://new:9191"),
    (setup_file(True, **OLD, dispatcharr_password="p"), False, "http://old:9191"),  # the file's is complete
])
def test_a_restore_keeps_a_connection_whole(web, data, first_run, url):
    web.put("/api/settings", json={"dispatcharr_url": "http://new:9191", "dispatcharr_api_key": " KEY "})
    body = {"data": data, "mode": "replace", "finish_setup": first_run}
    p = web.post("/api/backup/preview", json=body).json()
    assert p["dispatcharr"]["reachable"] and p["dispatcharr"]["url"] == url
    assert any("is kept" in w for w in p["warnings"]) == (url == "http://new:9191")
    assert web.post("/api/backup/import", json=body).status_code == 200
    with db.session_scope() as s:
        v = settings_store.get_all(s)
    mode, key = ("api_key", "KEY") if url == "http://new:9191" else ("password", "KEY")
    assert (v["dispatcharr_url"], v["dispatcharr_auth_mode"], v["dispatcharr_api_key"]) == (url, mode, key)
    assert web.synced[-1]["dispatcharr_url"] == url


@pytest.mark.parametrize("mode", ["password", "api_key"])
def test_dispatcharr_still_starting(mode):
    c = DispatcharrClient("http://d:9191", mode, "key", "starting-user", "x")
    c._http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(502, text="<html>Bad Gateway</html>")))
    with pytest.raises(DispatcharrError, match="may still be starting up"):
        c.list_channels()
