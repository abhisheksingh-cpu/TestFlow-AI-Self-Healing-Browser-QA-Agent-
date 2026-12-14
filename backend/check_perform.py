"""Repeat the failing test step by step and print what really happens.

Save this file in D:\testflow\backend and run:   python check_perform.py
It uses your .env settings, exactly like the test does. It does not print your keys.
"""
import asyncio
from pathlib import Path

from app.browser.playwright_browser import PlaywrightRuntime
from app.config import Settings
from app.models.agent import AgentAction

DEMO = (Path(__file__).resolve().parent.parent / "demo-site" / "index.html").as_uri()


async def main() -> None:
    settings = Settings()
    print("settings: headless =", settings.headless, "| channel =", repr(settings.browser_channel),
          "| action timeout =", settings.action_timeout_ms)
    runtime = PlaywrightRuntime(settings)
    await runtime.start()
    try:
        async with runtime.new_session() as browser:
            await browser.open(DEMO + "?v=2")
            obs = await browser.observe(60)
            for e in obs.elements:
                print(f"  [{e.ref}] {e.role:7} {e.text!r:22} first locator: {e.locators[0]}")
            signup = next(e for e in obs.elements if e.role == "button" and "create account" in e.text.lower())
            print("clicking element", signup.ref)
            try:
                result = await browser.perform(
                    AgentAction(action="click", element_ref=signup.ref, reasoning="x"), signup, None)
                print("perform RETURNED normally -> locator used:", result.locator_used,
                      "| fallback used:", result.fallback_used)
            except Exception as exc:  # show whatever happens
                print("perform RAISED", type(exc).__name__, ":", str(exc)[:200])
            after = await browser.observe(60)
            print("page after the click:", repr(after.title), "| elements:", [e.text for e in after.elements][:6])
    finally:
        await runtime.close()


asyncio.run(main())