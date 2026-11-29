"""Find which step makes the click on "Create account" go through.

Save this file in D:\testflow\backend and run:   python check_variants.py
It tries the same click four ways on the redesigned demo shop (?v=2) and prints, for each:
whether the cookie banner is on the page, what covers the button, and whether the click was blocked.
"""
import asyncio
from pathlib import Path

from playwright.async_api import Error

from app.browser.dom import COVER_JS
from app.browser.playwright_browser import PlaywrightRuntime
from app.config import Settings
from app.models.agent import AgentAction

URL = (Path(__file__).resolve().parent.parent / "demo-site" / "index.html").as_uri() + "?v=2"
BUTTON = '[id="register-btn"]'


async def report(name: str, page, click) -> None:
    banner = await page.locator("#cookie-banner").count()
    covering = await page.locator(BUTTON).first.evaluate(COVER_JS)
    try:
        await click()
        outcome = "click WENT THROUGH"
    except Exception as exc:  # show whatever happens
        outcome = f"blocked ({type(exc).__name__}: {str(exc).splitlines()[0][:50]})"
    after = await page.locator("#cookie-banner").count()
    print(f"{name:34} banner before={banner} covered by={covering!s:18} -> {outcome} | banner after={after}")


async def main() -> None:
    runtime = PlaywrightRuntime(Settings())
    await runtime.start()
    try:
        direct = lambda page: (lambda: page.locator(BUTTON).first.click(timeout=3000))

        async with runtime.new_session() as s:  # A: straight after the page loads
            await s._page.goto(URL, wait_until="domcontentloaded")
            await report("A goto, then click", s._page, direct(s._page))

        async with runtime.new_session() as s:  # B: after open() (which also waits for the page to settle)
            await s.open(URL)
            await report("B open() settle, then click", s._page, direct(s._page))

        async with runtime.new_session() as s:  # C: after reading the page (observe)
            await s.open(URL)
            await s.observe(60)
            await report("C open + observe, then click", s._page, direct(s._page))

        async with runtime.new_session() as s:  # D: through the project's own perform()
            await s.open(URL)
            obs = await s.observe(60)
            signup = next(e for e in obs.elements if e.role == "button" and "create account" in e.text.lower())
            action = AgentAction(action="click", element_ref=signup.ref, reasoning="x")
            await report("D open + observe + perform()", s._page, lambda: s.perform(action, signup, None))
    finally:
        await runtime.close()


asyncio.run(main())