"""Find out which browser Playwright can launch on this PC.

Save this file in D:\testflow\backend and run:   python check_browser.py
It tries the bundled Chromium, Microsoft Edge and Google Chrome, hidden and visible.
Visible attempts may flash a browser window for a second; that is expected.
"""
import asyncio

from playwright.async_api import async_playwright

CHANNELS = [None, "msedge", "chrome"]  # None = Playwright's bundled Chromium


async def try_launch(pw, channel, headless: bool) -> None:
    label = f"{channel or 'bundled chromium':<17} headless={headless!s:<5}"
    try:
        browser = await pw.chromium.launch(channel=channel, headless=headless)
        page = await browser.new_page()
        await page.set_content("<title>ok</title><h1>hello</h1>")
        title = await page.title()
        await browser.close()
        print(f"OK    {label} page title = {title}")
    except Exception as exc:  # we want every failure reason, whatever the type
        lines = str(exc).strip().splitlines()
        print(f"FAIL  {label} {lines[0][:150] if lines else type(exc).__name__}")


async def main() -> None:
    async with async_playwright() as pw:
        for headless in (True, False):
            for channel in CHANNELS:
                await try_launch(pw, channel, headless)


asyncio.run(main())