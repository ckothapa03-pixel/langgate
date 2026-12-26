"""Browser tests. Start the API (port 8000) and the web app (port 4200) first.

    pip install pytest playwright && playwright install chromium
    pytest e2e
"""
import os
import time

import pytest
from playwright.sync_api import expect, sync_playwright

URL = os.getenv("LANGGATE_URL", "http://localhost:4200")
PASSWORD = os.getenv("STARTER_PASSWORD", "langgate-dev")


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
