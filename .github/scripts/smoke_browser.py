"""Verify the seeded Discover and Validate flows in a browser."""

import sys
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(sys.argv[1])
        expect(page.locator("#profile-fields")).to_be_enabled()
        expect(page.locator("#sample-evidence-note")).to_be_visible()
        page.get_by_role("button", name="Run sample validation").click()
        expect(page.locator("#run-idea")).to_have_text("Sample run")
        validation = page.locator("#validation-activity")
        expect(validation.locator("[data-run-state]")).to_have_text("Completed")
        expect(validation.locator("[data-spend]")).to_have_text("$0.00")
        expect(validation.locator("[data-tools]")).to_contain_text("Verdict engine · decide · Completed")
        with page.expect_popup() as opened:
            page.get_by_role("link", name="Open trace in Operations").click()
        operations = opened.value
        trace = operations.locator("#operations-activity")
        expect(trace.locator("[data-run-state]")).to_have_text("Completed")
        expect(trace.locator("[data-tools]")).to_contain_text("Verdict engine · decide · Completed")
        expect(trace.locator("[data-spend]")).to_have_text("$0.00")
        expect(operations.locator("#drift-status")).to_contain_text("25 labelled queries")
        expect(operations.locator("#drift-gate")).to_have_text("Passed gate")
        expect(operations.locator("#drift-body > tr")).to_have_count(4)
        operations.close()
        page.get_by_text("Fictional sample evidence", exact=True).click()
        expect(page.locator("#evidence-list > li")).to_have_count(3)
        expect(page.locator("#evidence-list a")).to_have_count(0)

        page.get_by_label("Available build hours").fill("30")
        page.get_by_role("button", name="Find ideas").click()
        expect(page.locator("#discover-candidates > li")).to_have_count(2)
        discovery = page.locator("#discover-activity")
        expect(discovery.locator("[data-run-state]")).to_have_text("Completed")
        expect(discovery.locator("[data-agents]")).to_contain_text("Gap analyst")
        expect(discovery.locator("[data-agents]")).to_contain_text("Risk scorer")
        expect(discovery.locator("[data-tools]")).to_contain_text("Skeptic and critic · check overlap · Completed")
        expect(discovery.locator("[data-spend]")).to_have_text("$0.00")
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
        expect(page.locator("#sample-evidence-note")).to_be_hidden()
        page.get_by_role("button", name="Run validation", exact=True).click()
        expect(page.locator("#run-idea")).to_contain_text("Tabletop session quick-reference board")
        expect(validation.locator("[data-agents]")).to_contain_text("Evidence retrieval")
        expect(validation.locator("[data-running]")).to_have_text("0")
        expect(page.locator("#evidence-title")).to_contain_text("Retrieved evidence")
        expect(page.locator('#evidence-list a[href^="https://"]').first).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


if __name__ == "__main__":
    main()
