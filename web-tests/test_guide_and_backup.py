"""The Guide page and fixing a listing, and moving a setup by its file."""

import re

from playwright.sync_api import expect


def test_find_a_listing_and_fix_it(app, page):
    page.goto("/guide")
    page.get_by_placeholder("Search channels and listings").fill("oppenheimer")
    page.locator(".guide-result").first.click()
    window = page.get_by_role("dialog")
    expect(window.get_by_role("heading", name="Oppenheimer")).to_be_visible()
    expect(window).to_contain_text("How this listing was made")
    expect(window).to_contain_text("Series")
    window.get_by_role("button", name="Fix this listing").click()
    window.get_by_label("Content type").select_option(label="Movies")
    window.get_by_role("button", name="Try it").click()
    expect(window.get_by_role("button", name="Try again")).to_be_visible()
    assert not app.call("GET", "/rules").get("fixes")  # trying it saves nothing
    window.get_by_role("button", name="Save", exact=True).click()
    window.get_by_role("button", name="Done").click()
    expect(window).to_have_count(0)

    page.goto("/rules#fixes")
    expect(page.locator("#fixes")).to_contain_text("Oppenheimer")
    app.build()
    page.goto("/guide")
    page.get_by_placeholder("Search channels and listings").fill("oppenheimer")
    page.locator(".guide-result").first.click()
    expect(window).to_contain_text("Movies")


def test_moving_through_the_guide(app, page):
    page.goto("/guide")
    first = page.locator(".guide-prog").first
    expect(first).to_be_visible()
    was = page.locator(".guide-prog").all_inner_texts()
    page.get_by_role("combobox", name="How far Earlier and Later move").select_option("3 hours")
    page.get_by_role("button", name="Later").click()
    expect(page.locator(".guide-prog").first).to_be_visible()
    app.until("later listings", lambda: page.locator(".guide-prog").all_inner_texts() != was)
    page.get_by_role("button", name="Now", exact=True).click()
    app.until("the listings from before", lambda: page.locator(".guide-prog").all_inner_texts() == was)


def test_export_change_and_restore(app, page, tmp_path):
    page.goto("/settings#backup")
    with page.expect_download() as got:
        page.get_by_role("link", name="Export setup").click()
    file = tmp_path / got.value.suggested_filename
    got.value.save_as(file)
    assert "test-key" not in file.read_text(encoding="utf-8")  # keys only when asked for

    app.call("PUT", "/settings", {"guide_days": 2})
    source = app.call("GET", "/sources")[0]
    app.call("DELETE", f"/sources/{source['id']}")
    page.locator("#backup input[type=file]").set_input_files(file)
    expect(page.locator("#backup")).to_contain_text("1 added (Source A)")
    page.get_by_role("button", name="Replace the setup").click()
    expect(page.locator("#backup .note-ok")).to_contain_text("Imported.")
    assert app.call("GET", "/settings")["guide_days"] == 7
    assert [s["name"] for s in app.call("GET", "/sources")] == ["Source A", "Source B", "Source C"]
    expect(page.locator("#backup")).to_contain_text("Before an import")
    assert re.search(r"\d+ KB", page.locator("#backup table").first.inner_text())
