"""Each test gets its own copy of the app (stack.py) and a new browser window. Anything the browser
reports as an error fails the test; a failed test leaves a screenshot and the app's log in results/."""

import os
import re
import sys
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
from stack import App  # noqa: E402

RESULTS = Path(__file__).parent / "results"
ACTION_SECONDS = 10
expect.set_options(timeout=15_000)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.when == "call":
        item.failed = report.failed
    return report


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        # The computer's own Chrome (Edge on Windows without it), so there's nothing to download.
        for channel in filter(None, [os.environ.get("BROWSER_CHANNEL"), "chrome", "msedge"]):
            try:
                b = p.chromium.launch(channel=channel)
                break
            except Exception as exc:  # noqa: BLE001
                missing = exc
        else:
            raise missing
        yield b
        b.close()


@pytest.fixture
def new_app(request):
    """The app as it is right after installing."""
    app = App()
    try:
        yield app.start()
        if getattr(request.node, "failed", False):
            RESULTS.mkdir(exist_ok=True)
            (RESULTS / f"{_name(request)}.log").write_text(app.logs(), encoding="utf-8")
    finally:
        app.stop()


@pytest.fixture
def app(new_app):
    """The app set up, with a guide."""
    return new_app.set_up()


def _name(request) -> str:
    return re.sub(r"[^\w.-]+", "-", request.node.name)


def open_page(browser: Browser, url: str, **options) -> tuple[Page, list[str]]:
    context = browser.new_context(base_url=url, **{"viewport": {"width": 1280, "height": 900}, "timezone_id": "America/New_York",
                                                  "locale": "en-US", **options})
    context.route(lambda u: not u.startswith(url), lambda route: route.abort())  # pictures on other sites
    page = context.new_page()
    page.set_default_timeout(ACTION_SECONDS * 1000)
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"error: {e}"))
    page.on("console", lambda m: problems.append(f"console: {m.text}")
            if m.type == "error" and "Failed to load resource" not in m.text else None)
    # Shown with a failed test. ERR_ABORTED is only a page left before everything had loaded.
    page.on("requestfailed", lambda r: print(f"request failed: {r.failure}: {r.method} {r.url}"))
    # A refused save is part of some tests (400, 401); the app breaking never is.
    page.on("response", lambda r: problems.append(f"{r.status} from {r.url}") if r.status >= 500 or r.status == 404 else None)
    return page, problems


@pytest.fixture
def page(request, browser, new_app):
    page, problems = open_page(browser, new_app.url)
    yield page
    if getattr(request.node, "failed", False):
        RESULTS.mkdir(exist_ok=True)
        page.screenshot(path=RESULTS / f"{_name(request)}.png", full_page=True)
    page.context.close()
    assert not problems
