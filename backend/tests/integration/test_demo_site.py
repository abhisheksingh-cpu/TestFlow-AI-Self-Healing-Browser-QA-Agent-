"""Real Chromium against the bundled demo shop. Skipped automatically if Chromium is missing."""

import asyncio
from pathlib import Path

import pytest

from app.browser.dom import COVER_JS
from app.browser.playwright_browser import PlaywrightRuntime
from app.config import Settings
from app.models.agent import AgentAction

pytestmark = pytest.mark.integration
DEMO = (Path(__file__).resolve().parents[3] / "demo-site" / "index.html").as_uri()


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
    """Our code's job is to NAME what covers a target. Whether a covered click is then blocked or let
    through is up to Playwright and the browser version (it differed between machines), so it is not tested here."""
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
    """?v=3 changes every id 1.2 s after a render. The first locator then fails and the next one is used."""
    async with runtime.new_session() as browser:
        await browser.open(DEMO + "?v=3")
        obs = await browser.observe(60)
        email = find(obs, "input", "email")
        assert email.locators[0].startswith('[id="email')  # what the agent saw
        await asyncio.sleep(1.8)  # the agent is "thinking"; the page shuffles its ids meanwhile
        result = await browser.perform(
            AgentAction(action="type", element_ref=email.ref, value="a@b.com", reasoning="x"), email, "a@b.com"
        )
        assert result.fallback_used is True and not result.locator_used.startswith('[id="email')
