"""The first-run wizard, and logging in."""

from playwright.sync_api import expect
from stack import KEY, MOCK_URL

PASSWORD = "made-up-for-tests"


def button(page, name, exact=True):
    return page.get_by_role("button", name=name, exact=exact)


def test_setup_from_the_welcome_page_to_a_guide(new_app, page):
    page.goto("/")
    expect(page.get_by_role("heading", name="Welcome")).to_be_visible()
    button(page, "Continue").click()

    page.get_by_label("Dispatcharr URL").fill(MOCK_URL)
    page.get_by_label("API key").last.fill("not-the-key")
    button(page, "Save and continue").click()
    expect(page.locator(".note-error")).to_be_visible()
    expect(button(page, "Save anyway")).to_be_visible()
    page.get_by_label("API key").last.fill(KEY)
    button(page, "Test connection").click()
    expect(page.get_by_text("Connected. Dispatcharr has 5 channels.")).to_be_visible()
    button(page, "Save and continue").click()

    page.get_by_label("Days ahead").fill("3")
    button(page, "Save and continue").click()

    expect(page.get_by_role("heading", name="Add EPG sources")).to_be_visible()
    for name, file in (("Best", "a"), ("Second", "b"), ("Broken", "down")):
        page.get_by_label("Name").fill(name)
        page.get_by_label("URL").last.fill(f"{MOCK_URL}/xmltv/{file}.xml")
        button(page, "Add source").click()
        expect(page.locator(".setup-sources li", has_text=name)).to_be_visible()
    broken = page.locator(".setup-sources li", has_text="Broken")
    expect(broken).to_contain_text("HTTP 503")
    broken.get_by_role("button", name="Edit").click()
    page.get_by_role("dialog").get_by_label("URL").last.fill(f"{MOCK_URL}/xmltv/c.xml")
    page.get_by_role("dialog").get_by_role("button", name="Save", exact=False).last.click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator(".setup-sources li", has_text="4 channels")).to_have_count(3)
    page.reload()  # setup carries on where it was
    expect(page.get_by_role("heading", name="Add EPG sources")).to_be_visible()
    button(page, "Continue").click()

    page.get_by_role("row", name="ESPN in the guide").locator(".toggle").click()
    page.get_by_role("row", name="HBO East in the guide").locator(".toggle").click()
    expect(page.get_by_role("row", name="ESPN in the guide")).to_contain_text("Best")
    button(page, "Continue").click()

    expect(page.get_by_role("heading", name="Merging and Dispatcharr")).to_be_visible()
    button(page, "Save and continue").click()
    button(page, "Finish setup").click()
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
    new_app.until("the first guide", lambda: new_app.guide().count("<channel ") == 2 and "<programme " in new_app.guide())
    assert new_app.call("GET", "/settings")["guide_days"] == 3


def test_login(app, page):
    page.goto("/settings#login")
    login = page.locator("#login")
    login.get_by_text("Require a login for the web UI").click()
    login.get_by_label("Username").fill("tester")
    login.get_by_label("Password", exact=False).first.fill(PASSWORD)
    login.get_by_label("Confirm password").fill("something else")
    button(page, "Save login").click()
    expect(login).to_contain_text("The passwords do not match")
    login.get_by_label("Confirm password").fill(PASSWORD)
    button(page, "Save login").click()
    expect(button(page, "Log out")).to_be_visible()

    button(page, "Log out").click()
    expect(button(page, "Log in")).to_be_visible()
    page.goto("/channels")  # nothing shows without logging in
    expect(button(page, "Log in")).to_be_visible()
    page.get_by_label("Username").fill("tester")
    page.get_by_label("Password").fill("wrong password")
    button(page, "Log in").click()
    expect(page.locator(".note-error")).to_be_visible()
    page.get_by_label("Password").fill(PASSWORD)
    button(page, "Log in").click()
    expect(page.get_by_role("heading", name="Channels")).to_be_visible()
    assert "<programme " in app.guide()  # Dispatcharr reads it without one
