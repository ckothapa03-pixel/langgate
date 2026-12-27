"""Browser tests. Start the API (port 8000) and the web app (port 4200) first.

    pip install pytest playwright && playwright install chromium
    pytest e2e
"""
import os
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

URL = os.getenv("LANGGATE_URL", "http://localhost:4200")
PASSWORD = os.getenv("STARTER_PASSWORD", "langgate-dev")
AXE = Path(__file__).parent.parent / "frontend" / "node_modules" / "axe-core" / "axe.min.js"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-proxy-server"])
        yield browser
        browser.close()


def signed_in(browser, username):
    page = browser.new_context().new_page()
    page.goto(URL)
    page.fill("input[autocomplete=username]", username)
    page.fill("input[type=password]", PASSWORD)
    page.click("button:text-is('Sign in')")
    expect(page.locator("button:text-is('Sign out')")).to_be_visible()
    return page


def create_refund(page, order):
    page.click("button:text-is('New request')")
    # Unique per run, because an order can only be refunded once.
    page.fill("input[name=order]", f"{order}-{int(time.time())}")
    page.fill("input[name=amount]", "400")
    page.click("button:text-is('Send for approval')")
    expect(page.locator("p.message")).to_contain_text("Request created")


def test_edit_approve_and_find_it_in_the_audit_log(browser):
    reviewer = signed_in(browser, "approver")
    operator = signed_in(browser, "operator")
    create_refund(operator, "E2E-1001")

    # Arrives on the reviewer's screen by itself, without a reload.
    waiting = reviewer.locator("button.item", has_text="Issue INR 400.00").first
    expect(waiting).to_be_visible(timeout=5000)
    waiting.click()
    reviewer.locator("app-review form label", has_text="Refund Amount").locator("input").fill("250")
    reviewer.locator("app-review input[placeholder^=Required]").fill("Partial warranty")
    reviewer.click("button:text-is('Save changes and approve')")
    expect(reviewer.locator("p.message")).to_contain_text("Refunded INR 250.00")

    admin = signed_in(browser, "admin")
    admin.click("button:text-is('Audit log')")
    expect(admin.locator("tr", has_text="EDITED").first).to_contain_text("Partial warranty")
    admin.click("button:text-is('Verify hash chain')")
    expect(admin.locator("p.message")).to_contain_text("Chain is intact")


def test_an_operator_cannot_approve(browser):
    page = signed_in(browser, "operator")
    create_refund(page, "E2E-1002")
    page.locator("button.item", has_text="MEDIUM").first.click()  # a pending one
    expect(page.get_by_text("Your role can view requests")).to_be_visible()


def accessibility_problems(page):
    """Serious problems found by axe: contrast, missing labels, keyboard traps and the like."""
    page.add_script_tag(path=str(AXE))
    page.wait_for_timeout(300)  # let colours settle
    return page.evaluate("""async () => (await axe.run()).violations
        .filter(v => ['serious', 'critical'].includes(v.impact))
        .map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).slice(0, 3).join(', ')}`)""")


def test_no_serious_accessibility_problems(browser):
    page = browser.new_context().new_page()
    page.goto(URL)
    assert accessibility_problems(page) == [], "sign-in"
    page = signed_in(browser, "admin")
    create_refund(page, "E2E-1003")
    page.locator("button.item", has_text="E2E-1003").first.click()
    expect(page.locator("app-review form")).to_be_visible()
    assert accessibility_problems(page) == [], "review"
    page.click("button:text-is('New request')")
    assert accessibility_problems(page) == [], "new request"
    for screen in ("Audit log", "Users", "Policies", "Agents"):
        page.click(f"button:text-is('{screen}')")
        page.wait_for_timeout(500)
        assert accessibility_problems(page) == [], screen


def test_an_admin_creates_and_disables_an_agent_key(browser):
    page = signed_in(browser, "admin")
    page.on("dialog", lambda dialog: dialog.accept())
    page.click("button:text-is('Agents')")
    name = f"bot-{int(time.time())}"
    page.fill("input[name=agent]", name)
    page.click("button:text-is('Create key')")
    expect(page.locator("code.key")).to_contain_text("lg_")
    row = page.locator("tr", has_text=name)
    row.locator("button:text-is('Disable')").click()
    expect(row).to_contain_text("Disabled")


def test_an_order_that_does_not_exist_is_refused(browser):
    if not os.getenv("ORDER_SERVICE_URL"):
        pytest.skip("the API is running without an order service")
    page = signed_in(browser, "operator")
    page.click("button:text-is('New request')")
    page.fill("input[name=order]", "NO-SUCH-ORDER")
    page.fill("input[name=amount]", "100")
    page.click("button:text-is('Send for approval')")
    expect(page.get_by_text("There is no order NO-SUCH-ORDER")).to_be_visible()
