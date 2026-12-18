"""Run the real TestFlow agent loop against a local HTML fixture."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FIXTURE = ROOT / "tests" / "fixtures" / "title_page.html"
SCREENSHOT = ROOT / "artifacts" / "smoke_agent.png"

sys.path.insert(0, str(BACKEND))

from app.agent.loop import Agent
from app.browser.playwright_browser import PlaywrightRuntime
from app.config import Settings
from app.llm.factory import build_llm
from app.models.agent import StepRecord


class SmokeRecorder:
    """Print real agent steps and retain the latest harness screenshot."""

    async def event(self, event_type: str, data: dict) -> None:
        if event_type == "action":
            print(f"Planned action: {data.get('action')} target={data.get('element_label')!r}")

    def __init__(self) -> None:
        self.successful_actions: list[str] = []

    async def step(self, step: StepRecord) -> None:
        print(f"Step {step.index}: {step.action} -> {step.status}")
        if step.status == "ok":
            self.successful_actions.append(step.action)
        if step.error:
            print(f"  Error: {step.error}")

    async def screenshot(self, index: int, png: bytes) -> str:
        SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
        SCREENSHOT.write_bytes(png)
        return str(SCREENSHOT)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def main() -> int:
    if not FIXTURE.is_file():
        print(f"ERROR: fixture not found: {FIXTURE}")
        return 1

    # Load backend/.env exactly as the backend does; never print the API key.
    os.chdir(BACKEND)
    settings = Settings(
        llm_provider="gemini",
        allow_private_urls=True,  # local fixture only
        agent_engine="loop",
        use_vision=False,
        max_actions_per_call=1,
        max_steps_default=10,
    )
    if not settings.gemini_api_key:
        print("ERROR: GEMINI_API_KEY is missing from the environment/backend .env")
        return 1

    port = _free_port()
    server = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "http.server", str(port),
        "--bind", "127.0.0.1", "--directory", str(FIXTURE.parent),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    runtime = PlaywrightRuntime(settings)
    runtime_started = False
    try:
        await asyncio.sleep(0.4)
        await runtime.start()
        runtime_started = True
        recorder = SmokeRecorder()
        agent = Agent(
            llm=build_llm(settings),
            cache=None,
            settings=settings,
            recorder=recorder,
            run_id="local-smoke",
        )
        goal = (
            "Click the button labelled 'Reveal title check'. Then verify that "
            "the page title is 'Artificial intelligence' and the page displays "
            "'Title verified'."
        )
        print(f"Opening fixture: http://127.0.0.1:{port}/title_page.html")
        async with runtime.new_session() as browser:
            outcome = await agent.run(
                browser=browser,
                start_url=f"http://127.0.0.1:{port}/title_page.html",
                goal=goal,
                credentials={},
                max_steps=10,
            )
            # The conservative agent verdict may be INCONCLUSIVE for a mixed
            # action-and-verification goal. Assert browser effects independently.
            final_title = await browser.page_title()
            final_text = await browser.page_text()
            click_executed = "click" in recorder.successful_actions
            title_ok = final_title == "Artificial intelligence"
            text_ok = "Title verified" in final_text
            screenshot_ok = SCREENSHOT.is_file() and SCREENSHOT.stat().st_size > 0
            print(f"AGENT VERDICT: {outcome.status.upper()}")
            print(f"Successful click observed: {click_executed}")
            print(f"Title assertion: {title_ok} ({final_title!r})")
            print(f"Page text assertion: {text_ok}")
            print(f"Screenshot assertion: {screenshot_ok} ({SCREENSHOT})")
            smoke_passed = click_executed and title_ok and text_ok and screenshot_ok
            print(f"SMOKE RESULT: {'PASS' if smoke_passed else 'FAIL'}")
            print(f"Summary: {outcome.summary}")
            print(f"Steps: {outcome.steps}")
            return 0 if smoke_passed else 1
    finally:
        if runtime_started:
            await runtime.close()
        server.terminate()
        await server.wait()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
