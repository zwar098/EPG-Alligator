"""Changing things on the pages: they save, stay after a reload, and can be discarded."""

import re

from playwright.sync_api import expect

SAVE = re.compile("^Save")


def bar(page):
    return page.locator(".save-bar")


def save(page):
    bar(page).get_by_role("button", name=SAVE).click()
    expect(bar(page)).not_to_contain_text("Unsaved changes")
    expect(bar(page).locator(".note-error")).to_have_count(0)


def test_a_channels_sources(app, page):
    page.goto("/channels")
    page.get_by_placeholder("Search channels").fill("hbo")
    expect(page.locator("tbody tr")).to_have_count(1)
    page.get_by_role("button", name="HBO East", exact=True).click()
    sources = page.locator(".mapping-list li")
    expect(sources).to_have_count(3)
    sources.filter(has_text="Source B").get_by_role("button", name="Remove").click()
    expect(sources).to_have_count(2)
    bar(page).get_by_role("button", name="Discard").click()
    expect(sources).to_have_count(3)

    sources.filter(has_text="Source A").get_by_role("button", name="Remove").click()
    save(page)
    page.reload()
    row = page.get_by_role("row", name="HBO East in the guide")
    expect(row).to_contain_text("Source B › Source C")
    expect(row).not_to_contain_text("Source A")
    page.get_by_role("button", name="HBO East", exact=True).click()
    expect(page.get_by_text("You set these sources by hand").first).to_be_visible()
    row.locator(".toggle").click()
    app.until("HBO to leave", lambda: not [c for c in app.call("GET", "/channels") if c["name"] == "HBO East"][0]["selected"])


def test_turning_many_channels_on_and_off(app, page):
    before = {c["id"]: c["selected"] for c in app.call("GET", "/channels")}
    total, hbo = len(before), len(app.call("GET", "/channels?q=HBO"))

    def count():
        return sum(c["selected"] for c in app.call("GET", "/channels"))

    page.goto("/channels")
    button = lambda name: page.get_by_role("button", name=name, exact=True)  # noqa: E731
    if count() < total:
        button("Turn all on").click()
    expect(page.get_by_text(f"{total} of {total} channels are in the guide")).to_be_visible()
    expect(button("Turn all on")).to_be_disabled()
    app.until("all on", lambda: count() == total)

    page.get_by_placeholder("Search channels").fill("HBO")  # only what the filters leave
    off = button("Turn off this channel" if hbo == 1 else f"Turn off these {hbo}")
    off.click()
    page.get_by_role("button", name="Cancel").click()
    assert count() == total
    off.click()
    button("Turn off").click()
    app.until("HBO off", lambda: count() == total - hbo)
    page.get_by_placeholder("Search channels").fill("")
    expect(page.get_by_text(f"{total - hbo} of {total} channels are in the guide")).to_be_visible()
    for on in (True, False):
        ids = [i for i, was in before.items() if was is on]
        if ids:
            app.call("POST", "/channels/select", {"ids": ids, "selected": on})


def test_a_channels_logo(app, page):
    page.goto("/channels")
    page.get_by_role("button", name="Change ESPN's logo").click()
    window = page.get_by_role("dialog")
    window.get_by_placeholder("https://").fill("http://logos.test/mine.png")
    window.get_by_role("button", name="Use").last.click()
    window.get_by_role("button", name=SAVE).last.click()
    expect(window).to_have_count(0)
    app.build()
    assert 'src="http://logos.test/mine.png"' in app.guide()


def test_settings(app, page):
    page.goto("/settings#guide")
    days = page.get_by_label("Days ahead")
    days.fill("4")
    expect(bar(page)).to_contain_text("Unsaved changes in Guide")
    bar(page).get_by_role("button", name="Discard").click()
    expect(days).to_have_value("7")
    expect(bar(page)).to_have_count(0)

    schedule = page.get_by_label("Or a schedule of your own (cron)")
    was = schedule.input_value()
    schedule.fill("every now and then")
    expect(bar(page).locator(".warn-text")).to_be_visible()  # says what's wrong, and doesn't save it
    expect(bar(page).get_by_role("button", name=SAVE)).to_be_disabled()
    schedule.fill(was)
    days.fill("4")
    save(page)
    page.reload()
    expect(days).to_have_value("4")


def test_a_rule(app, page):
    page.goto("/rules")
    rule = page.get_by_role("switch", name="Teams filled in by ESPN", exact=True)
    expect(rule).to_be_checked()
    rule.locator("xpath=..").click()
    bar(page).get_by_role("button", name="Discard").click()
    expect(rule).to_be_checked()
    rule.locator("xpath=..").click()
    save(page)
    page.reload()
    expect(rule).not_to_be_checked()
    page.get_by_placeholder("Search rules, shows and leagues").fill("sponsor")
    expect(page.locator("main")).not_to_contain_text("Teams filled in by ESPN")


def test_a_format(app, page):
    page.goto("/formats")
    page.get_by_role("button", name="News", exact=False).filter(has_text=re.compile(r"^News")).first.click()
    title = page.locator("label", has_text="Falls back to the original title").locator("input.mono")
    title.fill("News: {titel}")
    expect(bar(page)).to_contain_text("Unsaved changes")
    expect(page.locator("main")).to_contain_text("titel")
    title.fill("News: {title}")
    save(page)
    page.reload()
    page.get_by_role("button", name="News", exact=False).filter(has_text=re.compile(r"^News")).first.click()
    expect(title).to_have_value("News: {title}")
    app.until("the new titles", lambda: "News: CNN Newsroom" in app.guide())


def test_leaving_with_unsaved_changes_asks_first(app, page):
    page.goto("/settings")
    page.get_by_label("Days ahead").fill("5")
    asked = []
    page.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.get_by_role("link", name="Channels", exact=True).click()
    expect(page.get_by_label("Days ahead")).to_have_value("5")
    assert len(asked) == 1


def test_turning_a_source_off(app, page):
    page.goto("/sources")
    row = page.get_by_role("row", name="Reorder Source A")
    switch = row.get_by_role("switch")
    expect(switch).to_be_checked()
    used = row.get_by_role("link")
    expect(used).to_contain_text("channel")
    row.locator(".toggle").click()
    page.get_by_role("button", name=SAVE).click()
    expect(row).to_contain_text("Disabled")
    assert [s["name"] for s in app.call("GET", "/sources") if not s["enabled"]] == ["Source A"]
    count = sum(next(s for s in app.call("GET", "/sources") if s["name"] == "Source A")["used_by"].values())
    used.click()
    expect(page.locator(".split tbody .row-name")).to_have_count(count)


def test_how_often_a_source_is_checked(app, page):
    page.goto("/sources")
    row = page.get_by_role("row", name="Reorder Source B")
    every = row.get_by_label("Check Source B every")
    expect(every).to_have_value("12")
    every.select_option("Day")
    expect(row).to_contain_text("not saved yet")
    page.get_by_role("button", name=SAVE).click()
    expect(row).to_contain_text("next in 24 h")
    assert {s["name"]: s["refresh_hours"] for s in app.call("GET", "/sources")} == {"Source A": 12, "Source B": 24, "Source C": 12}
    page.reload()
    expect(every).to_have_value("24")
    every.select_option("Other…")
    typed = row.get_by_label("Check Source B every, in hours")
    typed.fill("5")
    typed.press("Enter")
    expect(every).to_have_value("5")
    page.get_by_role("button", name=SAVE).click()
    expect(row).to_contain_text("next in 5 h")
    row.get_by_role("button", name="Source B", exact=True).click()  # set on the page only
    window = page.get_by_role("dialog")
    expect(window.get_by_label("User agent")).to_be_visible()
    expect(window.get_by_text("Check every")).to_have_count(0)


def test_a_source_that_goes_down(app, page):
    page.goto("/sources")
    row = page.get_by_role("row", name="Reorder Source B")
    row.get_by_role("button", name="Source B", exact=True).click()
    window = page.get_by_role("dialog")
    window.get_by_label("URL").last.fill("http://mock-dispatcharr:9191/xmltv/down.xml")
    window.get_by_role("button", name=SAVE).last.click()
    expect(window).to_have_count(0)
    expect(row).to_contain_text("Down")
    expect(page.locator(".source-problem")).to_contain_text("HTTP 503")
    page.reload()  # the count is looked at every half minute
    expect(page.locator(".nav-count")).to_have_text("1")
    row.get_by_role("button", name="More for Source B").click()
    page.get_by_role("menuitem", name="Delete").click()
    page.get_by_role("dialog").get_by_role("button", name="Delete", exact=False).last.click()
    expect(row).to_have_count(0)
    assert [s["name"] for s in app.call("GET", "/sources")] == ["Source A", "Source C"]
