"""Browser tests. Start the API (port 8000) and the web app (port 4200) first.

    pip install pytest playwright && playwright install chromium
    pytest e2e
"""
import base64
import hashlib
import hmac
import os
import re
import struct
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
    page.goto(URL + "/signin")
    page.fill("input[autocomplete=username]", username)
    page.fill("input[autocomplete=current-password]", PASSWORD)
    page.click("button:text-is('Sign in')")
    expect(page.locator(".who")).to_be_visible()
    return page


def go(page, name):
    page.click(f".rail nav button:has(span:text-is('{name}'))")


def choose(page, screen, option):
    """Open a menu screen from the side bar, then one of its choices."""
    go(page, screen)
    page.click(f".menu button:has(b:text-is('{option}'))")


def decided_tab(page):
    page.click(".qlist button:has-text('Recently decided')")


def create_refund(page, order):
    go(page, "Approvals")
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

    go(reviewer, "Approvals")
    # Arrives on the reviewer's screen by itself, without a reload.
    waiting = reviewer.locator("button.item", has_text="Issue INR 400.00").first
    expect(waiting).to_be_visible(timeout=5000)
    waiting.click()
    reviewer.click("app-review button:has-text('Edit')")
    reviewer.locator("app-review form label", has_text="Refund Amount").locator("input").fill("250")
    reviewer.locator("app-review textarea[placeholder^=Required]").fill("Partial warranty")
    reviewer.click("button:text-is('Save changes and approve')")
    expect(reviewer.locator("p.message")).to_contain_text("Refunded INR 250.00")

    admin = signed_in(browser, "admin")
    go(admin, "Audit log")
    expect(admin.locator("tr", has_text="EDITED").first).to_contain_text("Partial warranty")
    admin.click("button:text-is('Verify hash chain')")
    expect(admin.locator("p.message")).to_contain_text("Chain is intact")


def test_an_operator_cannot_approve(browser):
    page = signed_in(browser, "operator")
    create_refund(page, "E2E-1002")
    page.locator("button.item.MEDIUM").first.click()  # a pending one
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
    assert accessibility_problems(page) == [], "home"
    page.goto(URL + "/signin")
    assert accessibility_problems(page) == [], "sign-in"
    page = signed_in(browser, "admin")
    create_refund(page, "E2E-1003")
    page.locator("button.item", has_text="E2E-1003").first.click()
    expect(page.locator("app-review .verdict")).to_be_visible()
    assert accessibility_problems(page) == [], "review"
    page.click("app-review button:has-text('Edit')")
    assert accessibility_problems(page) == [], "editing"
    go(page, "Approvals")
    page.click("button:text-is('New request')")
    assert accessibility_problems(page) == [], "new request"
    for screen in ("Overview", "Audit log", "Team", "Policies", "Agents", "Settings"):
        go(page, screen)
        page.wait_for_timeout(500)
        assert accessibility_problems(page) == [], screen
    for screen, option in (("Team", "Members"), ("Team", "Invitations"), ("Policies", "Financial limits"),
                           ("Policies", "Version history"), ("Agents", "Emergency controls"),
                           ("Settings", "Active sessions")):
        choose(page, screen, option)
        page.wait_for_timeout(500)
        assert accessibility_problems(page) == [], option


def test_an_admin_creates_and_disables_an_agent_key(browser):
    page = signed_in(browser, "admin")
    choose(page, "Agents", "Register agent")
    name = f"bot-{int(time.time())}"
    page.fill("input[name=agent]", name)
    page.click("button:text-is('Create key')")
    expect(page.locator("code.key")).to_contain_text("lg_")
    choose(page, "Agents", "All agents")
    row = page.locator("tr", has_text=name)
    row.locator("button:text-is('Disable')").click()
    page.click("dialog.ask button.primary")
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


def app_code(secret, offset=0):
    """What the authenticator app would show (RFC 6238)."""
    step = int(time.time() // 30) + offset
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def test_two_step_login_and_reports(browser):
    page = signed_in(browser, "auditor")
    go(page, "Reports")
    expect(page.get_by_text("Typical time to decide")).to_be_visible()
    assert accessibility_problems(page) == [], "reports"

    choose(page, "Settings", "Two-step verification")
    two_step = page.locator("section", has_text="Two-step login")
    two_step.locator("input[type=password]").fill(PASSWORD)
    two_step.locator("button:text-is('Set up')").click()
    secret = two_step.locator("pre").inner_text().strip()
    two_step.locator("input[autocomplete=one-time-code]").fill(app_code(secret, -1))
    two_step.locator("button:text-is('Turn on')").click()
    expect(two_step.get_by_text("Save these recovery codes")).to_be_visible()
    assert accessibility_problems(page) == [], "security"

    fresh = browser.new_context().new_page()
    fresh.goto(URL + "/signin")
    fresh.fill("input[autocomplete=username]", "auditor")
    fresh.fill("input[type=password]", PASSWORD)
    fresh.click("button:text-is('Sign in')")
    expect(fresh.get_by_text("Enter the code from your authenticator app")).to_be_visible()
    fresh.fill("input[autocomplete=one-time-code]", app_code(secret))
    fresh.click("button:text-is('Sign in')")
    expect(fresh.locator(".who")).to_be_visible()

    # Turned off again, so the other tests and a second run can sign in.
    choose(fresh, "Settings", "Two-step verification")
    again = fresh.locator("section", has_text="Two-step login")
    again.locator("input[type=password]").fill(PASSWORD)
    again.locator("input[autocomplete=one-time-code]").fill(app_code(secret, 1))
    again.locator("button:text-is('Turn off')").click()
    expect(again.locator("button:text-is('Set up')")).to_be_visible()


def test_emergency_stop_blocks_approval_and_attempts_are_listed(browser):
    admin = signed_in(browser, "admin")
    create_refund(admin, "E2E-1004")
    choose(admin, "Agents", "Emergency controls")
    admin.fill("input[name=reason]", "Testing the stop")
    admin.click("button:text-is('Stop all actions')")
    admin.click("dialog.ask button.primary")
    try:
        expect(admin.locator("p.halt")).to_contain_text("Testing the stop")
        assert accessibility_problems(admin) == [], "stop on"
        go(admin, "Approvals")
        admin.locator("button.item", has_text="E2E-1004").first.click()
        admin.click("app-review button.approve")
        expect(admin.locator("app-review p.error")).to_contain_text("Emergency stop is on")
    finally:
        choose(admin, "Agents", "Emergency controls")
        admin.fill("input[name=reason]", "Test finished")
        admin.click("button:text-is('Turn off the stop')")
        expect(admin.locator("p.halt")).to_have_count(0)

    go(admin, "Approvals")
    admin.locator("button.item", has_text="E2E-1004").first.click()
    admin.click("app-review button.approve")
    expect(admin.locator("p.message")).to_contain_text("Done:")
    decided_tab(admin)
    admin.locator("button.item.done", has_text="E2E-1004").first.click()
    expect(admin.locator("dd.execution")).to_contain_text("Simulated: nothing was sent")  # the browser run sets no ACTION_URL
    expect(admin.locator("app-review .pill.APPROVED")).to_be_visible()
    expect(admin.locator("app-graph li.gate small")).to_have_text("Approved")
    expect(admin.locator("app-graph li:last-child b")).to_have_text("Action")
    expect(admin.locator("app-review").get_by_text("Edit as JSON")).to_have_count(0)
    expect(admin.locator("app-review")).to_contain_text("Execution attempts")
    assert accessibility_problems(admin) == [], "attempts"


def test_an_admin_can_limit_an_agent_key(browser):
    admin = signed_in(browser, "admin")
    choose(admin, "Agents", "Register agent")
    name = f"e2e-{int(time.time())}"
    admin.fill("input[name=agent]", name)
    admin.click("button:text-is('Create key')")
    expect(admin.locator("code.key")).to_be_visible()
    choose(admin, "Agents", "Tools & permissions")
    row = admin.locator("tr", has_text=name)
    row.get_by_label(f"Allowed tools for {name}").fill("issue_credit, send_coupon")
    row.locator("button:text-is('Save tools')").click()
    expect(admin.locator("p.message")).to_contain_text("Tools saved")
    choose(admin, "Agents", "API keys")
    row.get_by_label(f"Days the key stays valid for {name}").fill("30")
    row.locator("button:text-is('Save expiry')").click()
    expect(row).to_contain_text("Expires")
    choose(admin, "Agents", "Tools & permissions")
    # Saving the expiry kept the tools.
    expect(row.get_by_label(f"Allowed tools for {name}")).to_have_value("issue_credit, send_coupon")
    assert accessibility_problems(admin) == [], "agent limits"


def emailed_link(kind):
    """With no mail server, the API writes the link to its log. API_LOG names that file."""
    log = Path(os.environ["API_LOG"])
    for _ in range(50):
        found = re.findall(rf"http\S+/{kind}#token=[\w-]+", log.read_text(errors="replace"))
        if found:
            return found[-1]
        time.sleep(0.1)
    raise AssertionError(f"No {kind} link in {log}")


@pytest.mark.skipif(not os.getenv("API_LOG"), reason="needs API_LOG and ALLOW_SIGNUP=true")
def test_a_new_organization_signs_up_invites_and_sees_only_its_own_data(browser):
    stamp = int(time.time())
    owner_email, approver_email = f"owner{stamp}@example.com", f"approver{stamp}@example.com"
    password = "correct-horse-battery"

    owner = browser.new_context().new_page()
    owner.goto(URL + "/signup")
    assert accessibility_problems(owner) == []
    owner.get_by_label("Full name").fill("New Owner")
    owner.get_by_label("Work email").fill(owner_email)
    owner.get_by_label("Password", exact=True).fill(password)
    owner.get_by_label("Confirm password", exact=True).fill(password)
    owner.locator("#terms").check()
    assert accessibility_problems(owner) == []
    owner.click("button:text-is('Create account')")
    expect(owner.locator("p.message")).to_contain_text("Check your email")

    owner.goto(emailed_link("verify"))
    expect(owner.get_by_text("Email verified")).to_be_visible()
    owner.get_by_label("Organization name").fill(f"Second Company {stamp}")
    expect(owner.get_by_label("Organization slug")).to_have_value(f"second-company-{stamp}")
    owner.get_by_label("Team size").select_option("11-50")
    assert accessibility_problems(owner) == []
    owner.click("button:text-is('Create organization')")
    expect(owner.locator("p.message")).to_contain_text("is ready")

    def sign_in(page, username):
        page.get_by_label("Username or work email").fill(username)
        page.get_by_label("Password", exact=True).fill(password)
        page.click("button:text-is('Sign in')")
        expect(page.locator(".crumbs")).to_contain_text(f"Second Company {stamp} / Production")

    sign_in(owner, owner_email)
    go(owner, "Approvals")
    # Nothing from the first organization, and none of its built-in workflows.
    expect(owner.locator("button.item")).to_have_count(0)
    expect(owner.locator("button:text-is('New request')")).to_have_count(0)

    choose(owner, "Team", "Invite by email")
    owner.get_by_label("Email address to invite").fill(approver_email)
    owner.get_by_label("Invited person's role").select_option("APPROVER")
    owner.click("button:text-is('Send invitation')")
    expect(owner.locator("p.message")).to_contain_text("Invitation sent")

    guest = browser.new_context().new_page()
    guest.goto(emailed_link("join"))
    expect(guest.locator("h1")).to_have_text(f"Join Second Company {stamp}")
    expect(guest.locator(".invited")).to_contain_text("Approver")
    expect(guest.get_by_label("Work email")).to_have_value(approver_email)
    guest.get_by_label("Full name").fill("Alex Approver")
    guest.get_by_label("Password", exact=True).fill(password)
    guest.get_by_label("Confirm password", exact=True).fill(password)
    assert accessibility_problems(guest) == []
    guest.click("button:text-is('Accept invitation')")
    expect(guest.locator("p.message")).to_contain_text("You joined")
    sign_in(guest, approver_email)

    forgot = browser.new_context().new_page()
    forgot.goto(URL + "/signin")
    forgot.click("a:text-is('Forgot password?')")
    forgot.get_by_label("Work email").fill(approver_email)
    assert accessibility_problems(forgot) == []
    forgot.click("button:text-is('Send the link')")
    expect(forgot.locator("p.message")).to_contain_text("we sent it a link")
    forgot.goto(emailed_link("reset"))
    password = "another-long-password"
    forgot.get_by_label("New password", exact=True).fill(password)
    forgot.get_by_label("Confirm password", exact=True).fill(password)
    assert accessibility_problems(forgot) == []
    forgot.click("button:text-is('Save password')")
    expect(forgot.locator("p.message")).to_contain_text("password was changed")
    sign_in(forgot, approver_email)


def test_the_order_number_typed_beside_a_message_is_sent(browser):
    page = signed_in(browser, "operator")
    sent = []

    def answer(route):  # no model key here, so only what the form sends is checked
        sent.append(route.request.post_data_json)
        route.fulfill(status=422, json={"detail": "stub"})

    page.route("**/from-complaint", answer)
    page.click("button:text-is('New request')")
    page.click("button:has-text('message')")
    page.fill("textarea[name=complaint]", "Orders CSO-1 and CSO-2 failed, refund Rs 100.")
    page.fill("input[name=order]", "CSO-2")
    page.click("button:text-is('Send for approval')")
    expect(page.get_by_text("stub")).to_be_visible()
    assert sent == [{"complaint": "Orders CSO-1 and CSO-2 failed, refund Rs 100.", "order_id": "CSO-2"}]
