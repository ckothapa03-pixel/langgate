"""The official logo: same geometry as the brand files, right version per background, icons served."""
import re
from pathlib import Path

from playwright.sync_api import expect

from test_console import URL, browser, signed_in  # noqa: F401

BRAND = Path(__file__).resolve().parents[1] / "docs" / "brand" / "LangGate-symbol.svg"
PATHS = re.findall(r' d="([^"]+)"', BRAND.read_text(encoding="utf-8"))


def check(logo, surface):
    expect(logo).to_be_visible()
    expect(logo).to_have_attribute("data-surface", surface)
    expect(logo.locator("rect")).to_have_count(1 if surface == "dark" else 0)
    drawn = logo.locator("path").evaluate_all("paths => paths.map(p => p.getAttribute('d'))")
    assert drawn == PATHS
    box = logo.locator("svg").bounding_box()
    assert abs(box["width"] - box["height"]) < 0.5, box


def test_the_logo_is_right_on_every_screen_size(browser):  # noqa: F811
    for width, height in ((1440, 900), (820, 1180), (390, 844)):
        page = browser.new_context(viewport={"width": width, "height": height}).new_page()
        page.goto(URL + "/")
        check(page.locator("header app-logo"), "dark")
        check(page.locator("footer app-logo"), "dark")
        page.goto(URL + "/signin")
        check(page.locator("header app-logo"), "light")
        check(page.locator(".card app-logo"), "light")
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    page = signed_in(browser, "admin")
    for width, height in ((1440, 900), (820, 1180), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        check(page.locator(".rail app-logo"), "dark")


def test_browser_and_app_icons_are_served(browser):  # noqa: F811
    page = browser.new_context().new_page()
    page.goto(URL + "/")
    links = page.locator("link[rel=icon], link[rel=apple-touch-icon], link[rel=manifest]")
    hrefs = links.evaluate_all("links => links.map(l => l.getAttribute('href'))")
    icons = page.request.get(URL + "/manifest.json").json()["icons"]
    assert len(hrefs) == 6 and len(icons) == 2
    for href in hrefs + [icon["src"] for icon in icons]:
        response = page.request.get(f"{URL}/{href}")
        assert response.ok and "text/html" not in response.headers["content-type"], href
