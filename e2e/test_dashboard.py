"""The dashboard screens: queue layout, menus, tables and the overview."""
from playwright.sync_api import expect

from test_console import PASSWORD, URL, accessibility_problems, browser, choose, go, signed_in  # noqa: F401


def seed(browser, count):  # noqa: F811
    api = browser.new_context().request
    token = api.post(URL + "/api/v1/auth/login",
                     data={"username": "approver", "password": PASSWORD}).json()["access_token"]
    for number in range(count):
        r = api.post(URL + "/api/v1/workflows/warranty_refund_v1/runs",
                     headers={"Authorization": f"Bearer {token}"},
                     data={"order_id": "CSO-98421", "proposed_amount": 400 + number % 3})
        assert r.ok, r.text()


def scroll_of(page, selector):
    return page.locator(selector).evaluate("e => e.scrollTop")


def page_overflow(page):
    return page.evaluate("[document.documentElement.scrollWidth - innerWidth,"
                         " document.documentElement.scrollHeight - innerHeight]")


def test_queue_keeps_the_list_beside_the_request(browser):  # noqa: F811
    seed(browser, 55)
    page = signed_in(browser, "approver")
    page.set_viewport_size({"width": 1366, "height": 768})
    go(page, "Approvals")
    rows = page.locator(".scroller button.item")
    expect(rows.nth(54)).to_be_attached()
    rows.nth(49).scroll_into_view_if_needed()
    kept = scroll_of(page, ".scroller")
    rows.nth(49).click()
    expect(page.locator(".pane-bar")).to_contain_text("50 of")
    expect(page.locator("app-review .verdict")).to_be_visible()
    assert scroll_of(page, ".scroller") == kept
    assert page_overflow(page) == [0, 0]
    page.locator(".qdetail").evaluate("e => e.scrollTop = 200")
    assert scroll_of(page, ".scroller") == kept  # scrolling the request left the list still
    rows.nth(48).click()
    expect(page.locator(".pane-bar")).to_contain_text("49 of")
    assert scroll_of(page, ".qdetail") == 0 and scroll_of(page, ".scroller") == kept

    page.click("button:text-is('Next ›')")
    expect(page.locator(".pane-bar")).to_contain_text("50 of")
    page.click("button:text-is('Expand')")
    expect(page.locator(".qlist")).to_be_hidden()
    page.click("button:text-is('Restore')")
    expect(page.locator(".qlist")).to_be_visible()
    rows.first.scroll_into_view_if_needed()
    rows.first.click()
    expect(page.locator("button:text-is('‹ Previous')")).to_be_disabled()

    # A direct link opens the same request after a reload.
    address = page.url
    page.reload()
    expect(page.locator("app-review .verdict")).to_be_visible()
    assert page.url == address
    assert accessibility_problems(page) == []

    # On a phone the request has its own screen, and Back returns to the same place.
    page.set_viewport_size({"width": 390, "height": 844})
    page.click("button:text-is('‹ Back to queue')")
    rows.nth(30).scroll_into_view_if_needed()
    place = page.evaluate("scrollY")
    rows.nth(30).click()
    expect(page.locator(".qlist")).to_be_hidden()
    expect(page.locator("button:text-is('‹ Back to queue')")).to_be_visible()
    assert page_overflow(page)[0] == 0
    page.go_back()
    expect(page.locator(".qlist")).to_be_visible()
    page.wait_for_function(f"Math.abs(scrollY - {place}) < 5")


def test_filters_and_tab_survive_visiting_another_screen(browser):  # noqa: F811
    page = signed_in(browser, "admin")
    go(page, "Approvals")
    with page.expect_response(lambda r: "q=CSO-" in r.url):  # typing is applied after a pause
        page.fill(".qlist input[type=search]", "CSO-")
    page.click(".qlist button:has-text('Recently decided')")
    go(page, "Audit log")
    go(page, "Approvals")
    expect(page.locator(".qlist input[type=search]")).to_have_value("CSO-")
    expect(page.locator(".qlist button:has-text('Recently decided')")).to_have_attribute("aria-pressed", "true")
    page.click("button:text-is('Clear filters')")
    expect(page.locator(".qlist input[type=search]")).to_have_value("")


def test_profile_menu_and_option_screens(browser):  # noqa: F811
    page = signed_in(browser, "admin")
    page.set_viewport_size({"width": 1366, "height": 640})
    account = page.locator(".who .account")
    account.click()
    menu = page.locator(".who .pop")
    box = menu.bounding_box()
    assert box["y"] >= 0 and box["y"] + box["height"] <= 640
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(account).to_be_focused()
    account.click()
    page.click(".crumbs")
    expect(menu).to_have_count(0)
    account.click()
    page.click("button:text-is('Account security')")
    expect(page.get_by_text("Change password").first).to_be_visible()

    # Menus open with no form or table showing.
    for screen in ("Settings", "Team", "Policies", "Agents"):
        go(page, screen)
        expect(page.locator(".menu button").first).to_be_visible()
        expect(page.locator(".page form, .page table")).to_have_count(0)
    choose(page, "Team", "Members")
    page.click("button:text-is('‹ Back to Team')")
    expect(page.locator(".menu")).to_be_visible()

    operator = signed_in(browser, "operator")
    go(operator, "Settings")
    expect(operator.get_by_text("Change password")).to_be_visible()
    expect(operator.get_by_text("Organization details")).to_have_count(0)


def test_policy_draft_and_member_screens(browser):  # noqa: F811
    page = signed_in(browser, "admin")
    choose(page, "Policies", "Simulator")
    page.get_by_label("Value to approve").fill("999999")
    page.click("button:text-is('Test')")
    expect(page.locator("p.alert")).to_contain_text("Blocked")
    choose(page, "Team", "Members")
    page.get_by_label("Search members").fill("operator")
    page.get_by_label("Manage operator").click()
    page.click("button:text-is('Send reset link')")
    page.click("dialog.ask button.primary")
    expect(page.locator("code.key")).to_contain_text("/reset#token=")


def test_audit_table_and_overview(browser):  # noqa: F811
    page = signed_in(browser, "admin")
    page.set_viewport_size({"width": 1366, "height": 768})
    go(page, "Audit log")
    expect(page.locator(".pager")).to_contain_text("page 1 of")
    records = page.locator(".records")
    heading = records.locator("th").first
    top = heading.bounding_box()["y"]
    records.evaluate("e => e.scrollTop = e.scrollHeight")
    assert abs(heading.bounding_box()["y"] - top) < 2
    expect(page.locator(".pager button:text-is('Older')")).to_be_in_viewport()
    page.click(".pager button:text-is('Older')")
    expect(page.locator(".pager")).to_contain_text("page 2 of")
    assert page_overflow(page)[0] == 0

    page.set_viewport_size({"width": 1920, "height": 900})
    go(page, "Overview")
    gate = page.locator(".gates-row button").first
    expect(gate.locator("b")).not_to_have_text("–")
    assert 100 <= gate.bounding_box()["height"] <= 120
    rows = page.locator("app-overview app-rows").first.locator("button.item")
    expect(rows).to_have_count(8)
    assert rows.nth(5).bounding_box()["y"] + rows.nth(5).bounding_box()["height"] <= 900
    assert page_overflow(page)[0] == 0
    # Half the CSS width is what 200% zoom on a 1366 screen gives.
    page.set_viewport_size({"width": 683, "height": 384})
    for screen in ("Overview", "Audit log", "Policies", "Approvals"):
        go(page, screen)
        page.wait_for_timeout(400)
        assert page_overflow(page)[0] <= 0, screen
    page.set_viewport_size({"width": 1366, "height": 768})
    go(page, "Overview")
    page.click(".gates-row button:has-text('Awaiting review')")
    expect(page.locator(".qlist")).to_be_visible()
