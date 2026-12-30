"""Every page opens, on a computer and on a phone, in both themes' sizes, without errors or parts running off the side."""

import pytest
from conftest import RESULTS, open_page
from playwright.sync_api import expect

PAGES = {"/": "Dashboard", "/guide": "Guide", "/channels": "Channels", "/formats": "Formats", "/rules": "Rules", "/sources": "Sources",
         "/espn": "ESPN", "/tmdb": "TMDB", "/settings": "Settings"}
SCREENS = {"computer": {"viewport": {"width": 1280, "height": 900}},
           "phone": {"viewport": {"width": 375, "height": 812}, "has_touch": True, "is_mobile": True}}


@pytest.mark.parametrize("screen", SCREENS)
def test_every_page(app, browser, screen):
    page, problems = open_page(browser, app.url, **SCREENS[screen])
    for path, title in PAGES.items():
        page.goto(path)
        try:
            expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()
            page.wait_for_load_state("networkidle")
            over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if over > 0:
                problems.append(f"{path} is {over} pixels too wide")
            if "undefined" in (text := page.locator("main").inner_text()) or "NaN" in text:
                problems.append(f"{path} says undefined or NaN")
        except AssertionError as exc:
            problems.append(f"{path}: {exc}")
        if problems:
            RESULTS.mkdir(exist_ok=True)
            page.screenshot(path=RESULTS / f"{screen}-{title}.png", full_page=True)
            break
    page.context.close()
    assert not problems
