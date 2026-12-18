"""Does the demo shop's cookie banner block clicks in your browsers?

Save this file in D:\testflow\backend and run:   python check_overlay.py
It tries the bundled Chromium and Microsoft Edge, hidden and visible. A browser window may flash.
"""
import asyncio
from importlib.metadata import version
from pathlib import Path

from playwright.async_api import Error, async_playwright

URL = (Path(__file__).resolve().parent.parent / "demo-site" / "index.html").as_uri() + "?v=2"


async def trial(pw, channel, headless: bool) -> None:
    label = f"{channel or 'bundled chromium':<16} headless={headless!s:<5}"
    try:
        browser = await pw.chromium.launch(channel=channel, headless=headless)
    except Exception as exc:
        print(f"SKIP  {label} cannot start: {str(exc).splitlines()[0][:70]}")
        return
    try:
        page = await browser.new_page(viewport={"width": 1280, "height": 720})
        await page.goto(URL, wait_until="domcontentloaded")
        banner = await page.locator("#cookie-banner").count()
        try:
            await page.locator('[id="register-btn"]').first.click(timeout=3000)
            outcome = "click WENT THROUGH"
        except Error as exc:
            text = str(exc)
            outcome = "click blocked by the banner" if "intercepts pointer events" in text else f"click failed: {text.splitlines()[0][:60]}"
        products = await page.locator("text=Products").count()
        print(f"      {label} banner on page={banner} | {outcome} | products page shown={products > 0}")
    finally:
        await browser.close()


async def main() -> None:
    print("playwright", version("playwright"), "| page:", URL)
    async with async_playwright() as pw:
        for headless in (True, False):
            for channel in (None, "msedge"):
                await trial(pw, channel, headless)


asyncio.run(main())