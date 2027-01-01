"""The Guide page and fixing a listing, and moving a setup by its file."""

import re

from playwright.sync_api import expect

from stack import docker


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


def test_the_backup_schedule(app, page):
    page.goto("/settings#backup")
    section, bar = page.locator("#backup"), page.locator(".save-bar")
    on = section.get_by_label("Back up the setup automatically")

    def save():
        expect(bar).to_contain_text("Unsaved changes in Backup")
        bar.get_by_role("button", name="Save").click()
        expect(bar).not_to_contain_text("Unsaved changes")

    section.get_by_label("How often").select_option("Every Sunday")
    time = section.locator("input[type=time]")
    time.fill("")
    expect(bar).to_contain_text("Choose a time")
    time.fill("21:30")
    section.get_by_label("How many to keep").fill("10")
    section.get_by_text("Include passwords and keys in new backups").click()
    expect(section).to_contain_text("No login is on, so a backup you download here leaves them out")
    save()
    page.reload()
    expect(time).to_have_value("21:30")
    expect(section.get_by_label("How often")).to_have_value("sun")
    now = app.call("GET", "/settings")
    assert (now["backup_day"], now["backup_time"], now["backup_keep"]) == ("sun", "21:30", 10)

    section.get_by_text("Back up the setup automatically").click()
    expect(time).to_have_count(0)
    save()
    expect(section).to_contain_text("Automatic backups are off")
    page.reload()
    expect(on).not_to_be_checked()
    section.get_by_text("Back up the setup automatically").click()
    save()
    row = section.get_by_role("row").filter(has_text="Automatic")  # the missed one
    expect(row).to_contain_text("With passwords and keys")
    row.get_by_role("button", name="Restore…").click()
    expect(section).to_contain_text("no setting changes")
    expect(section).to_contain_text("· with passwords and keys")
    section.get_by_role("button", name="Replace the setup").click()
    expect(section).to_contain_text("Imported.")


def test_deleting_a_copy_from_before_an_update(app, page):
    name = "before-9.9.9-2026-12-30.db"
    docker("exec", "-u", "1000", app.id, "python", "-c", "import os, sqlite3; os.makedirs('/config/backups', exist_ok=True); "
           f"sqlite3.connect('/config/epg-alligator.db').execute(\"VACUUM INTO '/config/backups/{name}'\")")
    page.goto("/settings#backup")
    section, bar = page.locator("#backup"), page.locator(".save-bar")
    row = section.get_by_role("row").filter(has_text="9.9.9")
    expect(row).to_contain_text("Kept until")
    expect(row.get_by_text("Download")).to_have_count(0)
    section.get_by_label("Delete them automatically").select_option("Never")
    bar.get_by_role("button", name="Save").click()
    expect(row).not_to_contain_text("Kept until")
    assert app.call("GET", "/settings")["update_copy_days"] == 0
    row.get_by_role("button", name="Delete…").click()
    page.get_by_role("button", name="Cancel").click()
    expect(row).to_be_visible()
    row.get_by_role("button", name="Delete…").click()
    page.get_by_role("button", name="Delete", exact=True).click()
    expect(row).to_have_count(0)
    assert name not in docker("exec", app.id, "ls", "/config/backups")


def test_passwords_cant_be_exported_without_a_login(app, page):
    page.goto("/settings#backup")
    expect(page.get_by_label("Include passwords and keys").first).to_be_disabled()
    expect(page.locator("#backup")).to_contain_text("turn on a login")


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
