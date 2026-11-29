"""Which page setup lets the click through the cookie banner?

Save in D:\testflow\backend and run:   python check_variants2.py
Every variant does the same thing: open the redesigned shop (?v=2), then click "Create account".
Only the way the browser page is created differs.
"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

from app.browser.playwright_browser import PlaywrightRuntime, PlaywrightSession
from app.config import Settings

URL = (Path(__file__).resolve().parent.parent / "demo-site" / "index.html").as_uri() + "?v=2"
BUTTON = '[id="register-btn"]'
VIEWPORT = {"width": 1280, "height": 720}


async def attempt(name: str, page) -> None:
    await page.goto(URL, wait_until="domcontentloaded")
    try:
        await page.locator(BUTTON).first.click(timeout=3000)
        outcome = "click WENT THROUGH"
    except Exception as exc:
        outcome = f"blocked ({str(exc).splitlines()[0][:40]})"
    print(f"{name:46} {outcome} | banner left on page = {await page.locator('#cookie-banner').count()}")


async def main() -> None:
    settings = Settings()
    runtime = PlaywrightRuntime(settings)
    await runtime.start()
    try:
        browser = runtime._browser  # the long-lived browser the app uses

        context = await browser.new_context(viewport=VIEWPORT)
        await attempt("E app browser, plain new_context + new_page", await context.new_page())
        await context.close()

        page = await browser.new_page(viewport=VIEWPORT)
        await attempt("G app browser, new_page(viewport=...)", page)
        await page.close()

        context = await browser.new_context(viewport=VIEWPORT)
        session = PlaywrightSession(await context.new_page(), settings)  # adds the console/response listeners
        await attempt("F app browser, page WITH the app's listeners", session._page)
        await context.close()
    finally:
        await runtime.close()

    async with async_playwright() as pw:  # H: its own browser, exactly like check_overlay.py
        browser = await pw.chromium.launch(channel=settings.browser_channel or None, headless=settings.headless)
        await attempt("H own browser launch (like check_overlay.py)", await browser.new_page(viewport=VIEWPORT))
        await browser.close()


asyncio.run(main())