"""M0.5 in the browser: totals that match their lists, old records, and the keyboard alone."""
import time

from playwright.sync_api import expect

from test_console import PASSWORD, URL, browser, go, signed_in  # noqa: F401


def token(api, username):
    r = api.post(URL + "/api/v1/auth/login", data={"username": username, "password": PASSWORD})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def decided_history(browser, count):  # noqa: F811
    """An agent's requests, all rejected. Returns the summary of the oldest one."""
    api = browser.new_context().request
    admin, approver = token(api, "admin"), token(api, "approver")
    mark = int(time.time())
    r = api.post(URL + "/api/v1/agents", headers=admin, data={"name": f"history-{mark}"})
    assert r.ok, r.text()
    mine = {"Authorization": f"Bearer {r.json()['key']}"}
    for number in range(count):
        made = api.post(URL + "/api/v1/agent/actions", headers=mine, data={
            "external_id": f"h-{number}", "tool_name": "send_coupon",
            "summary": f"History {mark} entry {number:03}", "args": {"amount": 1}})
        assert made.ok, made.text()
        done = api.post(f"{URL}/api/v1/requests/{made.json()['request_id']}/decide",
                        headers={**approver, "Idempotency-Key": f"h-{mark}-{number}"},
                        data={"action": "REJECT", "version": 1, "reason": "history"})
        assert done.ok, done.text()
    return f"History {mark} entry 000"


def tab(page, name):
    return page.locator(f".qlist .tabs button:has-text('{name}')")


def test_record_251_and_totals_that_match(browser):  # noqa: F811
    oldest = decided_history(browser, 251)
    page = signed_in(browser, "admin")

    # The number on the Overview gate opens exactly that many requests, whatever their state.
    go(page, "Overview")
    gate = page.locator(".gates-row button").first  # Proposed
    expect(gate.locator("b")).not_to_have_text("–")
    proposed = gate.locator("b").inner_text()
    gate.click()
    expect(tab(page, "All")).to_have_attribute("aria-pressed", "true")
    expect(tab(page, "All").locator("em")).to_have_text(proposed)
    page.click("button:text-is('Clear filters')")

    tab(page, "Needs checking").click()
    expect(page.locator(".scroller")).to_contain_text("Nothing needs checking.")

    # Every decided request can be paged to, beyond what used to be a ceiling of 200.
    tab(page, "Recently decided").click()
    rows = page.locator(".scroller button.item")
    expect(rows).to_have_count(50)
    while rows.count() < 251:
        shown = rows.count()
        page.click(".scroller button:text-is('Show more')")
        page.wait_for_function(f"document.querySelectorAll('.scroller button.item').length > {shown}")
    expect(page.locator(".scroller")).to_contain_text(oldest)

    # And found by name straight away, by the server rather than in what is loaded.
    page.reload()
    page.fill("input[aria-label='Find a page or request']", oldest)
    expect(page.get_by_text(oldest).first).to_be_visible()


def test_the_queue_works_with_the_keyboard_alone(browser):  # noqa: F811
    page = signed_in(browser, "approver")
    go(page, "Approvals")
    tab(page, "Recently decided").focus()
    page.keyboard.press("Enter")
    expect(tab(page, "Recently decided")).to_have_attribute("aria-pressed", "true")

    page.locator(".qlist summary").focus()
    page.keyboard.press("Enter")
    search = page.locator(".qlist input[aria-label='Search']")
    search.focus()
    page.keyboard.type("History")
    rows = page.locator(".scroller button.item")
    expect(rows.first).to_contain_text("History")
    rows.first.focus()
    page.keyboard.press("Enter")
    expect(page.locator(".subject h1")).to_contain_text("History")
    # Tab order goes on from the list into the open request without a mouse.
    nxt = page.locator("button:text-is('Next ›')")
    nxt.focus()
    page.keyboard.press("Enter")
    expect(page.locator(".pane-bar")).to_contain_text("2 of")
