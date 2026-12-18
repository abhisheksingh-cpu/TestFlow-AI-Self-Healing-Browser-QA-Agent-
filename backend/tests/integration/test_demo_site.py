"""Real Chromium against bundled local fixtures. Skipped if Chromium is unavailable."""

import asyncio
from pathlib import Path

import pytest

from app.agent.evidence import verify_catalogue_inventory_report, verify_table_inventory_report
from app.browser.dom import COVER_JS
from app.browser.playwright_browser import PlaywrightRuntime
from app.config import Settings
from app.models.agent import AgentAction

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[3]
DEMO = (ROOT / "demo-site" / "index.html").as_uri()
CATALOGUE = (ROOT / "demo-site" / "fixtures" / "catalogue.html").as_uri()
TABLE_FIXTURE = (ROOT / "demo-site" / "fixtures" / "table-inventory.html").as_uri()


@pytest.fixture
async def runtime():
    rt = PlaywrightRuntime(Settings())  # reads backend/.env, so BROWSER_CHANNEL applies
    try:
        await rt.start()
    except Exception as exc:
        pytest.skip(f"Chromium not available: {exc}")
    yield rt
    await rt.close()


def find(obs, role, text):
    return next(e for e in obs.elements if e.role == role and text.lower() in e.text.lower())


async def test_observe_lists_signup_form(runtime):
    async with runtime.new_session() as browser:
        await browser.open(DEMO)
        obs = await browser.observe(60)
        assert find(obs, "input", "email") and find(obs, "button", "sign up")
        assert all(e.locators for e in obs.elements)


async def test_sign_up_moves_to_products(runtime):
    async with runtime.new_session() as browser:
        await browser.open(DEMO)
        obs = await browser.observe(60)
        email, signup = find(obs, "input", "email"), find(obs, "button", "sign up")
        await browser.perform(
            AgentAction(action="type", element_ref=email.ref, value="a@b.com", reasoning="x"), email, "a@b.com"
        )
        await browser.perform(AgentAction(action="click", element_ref=signup.ref, reasoning="x"), signup, None)
        after = await browser.observe(60)
        assert any("add" in e.text.lower() for e in after.elements)


async def test_cookie_banner_is_detected_as_covering_the_button(runtime):
    """The extractor must identify the actual overlay, not merely a failed click."""
    async with runtime.new_session() as browser:
        await browser.open(DEMO + "?v=2")
        cover = await browser._page.locator('[id="register-btn"]').first.evaluate(COVER_JS)
        assert cover == "div#cookie-banner"


async def test_accepting_the_banner_unblocks_the_page(runtime):
    async with runtime.new_session() as browser:
        await browser.open(DEMO + "?v=2")
        obs = await browser.observe(60)
        accept = find(obs, "button", "accept cookies")
        await browser.perform(AgentAction(action="click", element_ref=accept.ref, reasoning="x"), accept, None)
        after = await browser.observe(60)
        email = find(after, "input", "email")
        signup = find(after, "button", "create account")
        await browser.perform(
            AgentAction(action="type", element_ref=email.ref, value="a@b.com", reasoning="x"), email, "a@b.com"
        )
        await browser.perform(AgentAction(action="click", element_ref=signup.ref, reasoning="x"), signup, None)
        assert any("add" in e.text.lower() for e in (await browser.observe(60)).elements)


async def test_locators_heal_when_the_page_regenerates_its_ids(runtime):
    """A stale id must fall through to a semantic locator from the same observation."""
    async with runtime.new_session() as browser:
        await browser.open(DEMO + "?v=3")
        obs = await browser.observe(60)
        email = find(obs, "input", "email")
        assert email.locators[0] == "#email"

        # The demo's MutationObserver intentionally watches child-list changes.
        # Trigger one after capturing the old observation so its timer regenerates ids.
        await browser._page.locator("#app").evaluate(
            "(el) => el.appendChild(document.createElement('span'))"
        )
        await asyncio.sleep(1.5)

        result = await browser.perform(
            AgentAction(action="type", element_ref=email.ref, value="a@b.com", reasoning="x"), email, "a@b.com"
        )
        assert result.fallback_used is True
        assert result.locator_used != "#email"
        assert await browser._page.locator('input[name="email"]').input_value() == "a@b.com"

async def test_live_catalogue_dom_is_complete_and_verifies(runtime):
    """Exercise DOM extraction and the real catalogue verifier on the same observation."""
    report = (
        "1. A Light in the Attic — £51.77 — In stock\n"
        "2. Tipping the Velvet — £53.74 — In stock\n"
        "3. Soumission — £50.10 — Out of stock"
    )
    async with runtime.new_session() as browser:
        await browser.open(CATALOGUE)
        observation = await browser.observe(60)
        cards = [item for item in observation.structures if item.get("kind") == "card"]
        assert len(cards) == 3
        assert cards[0]["links"][0]["text"] == "A Light in the ..."
        assert cards[0]["links"][0]["title"] == "A Light in the Attic"
        assert verify_catalogue_inventory_report(report, observation) is None


async def test_live_catalogue_verifier_rejects_missing_availability(runtime):
    """A report must not pass when the browser snapshot lacks a card's availability."""
    report = (
        "1. A Light in the Attic — £51.77 — In stock\n"
        "2. Tipping the Velvet — £53.74 — In stock\n"
        "3. Soumission — £50.10 — Out of stock"
    )
    async with runtime.new_session() as browser:
        await browser.open(CATALOGUE)
        await browser._page.locator("#book-3 .availability").evaluate("(el) => el.remove()")
        observation = await browser.observe(60)
        verdict = verify_catalogue_inventory_report(report, observation)
        assert verdict is not None
        assert "missing a readable title, price, or availability" in verdict



async def test_live_table_structure_and_inventory_verifier(runtime):
    """Capture real table rows through Playwright and reject omissions/value drift."""
    valid_report = (
        "| Region | Orders | Revenue |\n"
        "| --- | ---: | ---: |\n"
        "| North | 12 | $1,200 |\n"
        "| South | 9 | $875 |\n"
        "| West | 15 | $1,640 |"
    )
    async with runtime.new_session() as browser:
        await browser.open(TABLE_FIXTURE)
        observation = await browser.observe(60)
        tables = [item for item in observation.structures if item.get("kind") == "table"]
        assert len(tables) == 1
        assert tables[0]["has_header"] is True
        assert tables[0]["row_count"] == 4
        assert tables[0]["truncated"] is False
        assert tables[0]["rows"] == [
            ["Region", "Orders", "Revenue"],
            ["North", "12", "$1,200"],
            ["South", "9", "$875"],
            ["West", "15", "$1,640"],
        ]
        assert verify_table_inventory_report(valid_report, observation) is None
        assert verify_table_inventory_report(
            valid_report.replace("| West | 15 | $1,640 |", ""), observation
        ) is not None
        assert verify_table_inventory_report(
            valid_report.replace("| South | 9 | $875 |", "| South | 99 | $875 |"), observation
        ) is not None
