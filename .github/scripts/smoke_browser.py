"""Verify Discover in a browser against the seeded CI app."""

import sys
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(sys.argv[1])
        expect(page.locator("#profile-fields")).to_be_enabled()
        page.get_by_label("Available build hours").fill("30")
        page.get_by_role("button", name="Find ideas").click()
        expect(page.locator("#discover-candidates > li")).to_have_count(2)
        page.get_by_text("Run progress", exact=True).click()
        expect(page.locator("#discover-steps > li")).to_have_count(4)
        expect(page.get_by_text("Sign in to open and save a draft.")).to_be_visible()

        page.get_by_role("button", name="Sign in", exact=True).click()
        page.get_by_role("button", name="Create an account", exact=True).click()
        page.get_by_label("Email", exact=True).fill(f"ci-{uuid4()}@example.com")
        page.get_by_label("Password", exact=True).fill(f"temporary browser test {uuid4()}")
        page.get_by_role("button", name="Create account", exact=True).click()
        expect(page.get_by_role("button", name="Sign out", exact=True)).to_be_visible()
        expect(page.locator("#profile-fields")).to_be_enabled()

        page.get_by_label("Available build hours").fill("30")
        page.get_by_label("Niche to explore").select_option("tabletop")
        page.get_by_role("button", name="Find ideas").click()
        expect(page.locator("#discover-candidates > li")).to_have_count(1)
        page.get_by_role("button", name="Open draft for Tabletop session quick-reference board").click()
        expect(page.locator("#draft-title")).to_have_value("Tabletop session quick-reference board")
        expect(page.locator("#build-estimate-total")).to_have_text("20 estimated hours")
        expect(page.locator("#draft-risk-status")).to_have_value("")
        page.get_by_role("button", name="Save idea", exact=True).click()
        expect(page.locator("#idea-label")).to_have_text("Your idea · Version 1")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


if __name__ == "__main__":
    main()
