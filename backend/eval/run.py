"""Benchmark the agent on a fixed goal suite.

Run from the backend folder, with the demo shop served on port 8080:
    python -m eval.run --base-url http://localhost:8080

Useful flags:
    --only signup_only,redesigned_site_heals   run just these cases
    --engine loop,graph                        compare both engines
    --judge                                    add an LLM check that claims match the page
    --cassette eval/cassettes/demo.json        record replies once, replay them for free later
    --delay 5                                  seconds to wait between cases (free-tier rate limits)
"""
import argparse
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path

from app.agent.approval import ApprovalGate
from app.agent.factory import build_agent
from app.browser.playwright_browser import PlaywrightRuntime
from app.cache import MemoryCache
from app.config import Settings
from app.llm.base import LLMClient
from app.llm.cassette import CassetteLLM
from app.llm.factory import build_llm
from app.models.agent import Outcome
from app.observability import build_tracer, metrics_fields, start_metrics
from eval.judge import judge_case
from eval.metrics import evaluate, flags, summarize, to_markdown

HERE = Path(__file__).parent


class NullRecorder:
    """The evaluation only needs the final result, not live events or screenshots."""

    async def event(self, type_: str, data: dict) -> None:
        pass

    async def step(self, step) -> None:
        pass

    async def screenshot(self, index: int, png: bytes) -> str:
        return ""


async def run_case(case: dict, engine: str, args, settings: Settings, llm: LLMClient,
                   runtime: PlaywrightRuntime, tracer) -> dict:
    start_metrics()  # fresh counters for this case
    agent = build_agent(
        engine=engine, llm=llm, cache=MemoryCache() if args.cache else None, settings=settings,
        recorder=NullRecorder(), run_id=f"eval-{case['id']}", gate=ApprovalGate(), tracer=tracer,
    )
    url = args.base_url.rstrip("/") + case["path"]
    began = time.monotonic()
    page_text = ""
    async with runtime.new_session() as browser:
        try:
            outcome = await asyncio.wait_for(
                agent.run(browser=browser, start_url=url, goal=case["goal"],
                          credentials=case.get("credentials", {}), max_steps=case.get("max_steps", 15)),
                timeout=settings.run_timeout_seconds,
            )
        except Exception as exc:  # any failure is a result, not a crash of the whole benchmark
            outcome = Outcome(status="error", summary=f"{type(exc).__name__}: {exc}"[:300], **metrics_fields(settings))
        try:
            page_text = await browser.page_text()
        except Exception:
            pass
    seconds = round(time.monotonic() - began, 2)

    out = outcome.model_dump()
    checks = evaluate(case["expect"], out, page_text)
    verdict = await judge_case(llm, case["goal"], out, page_text) if args.judge else None
    return {
        "id": case["id"], "engine": engine, "goal": case["goal"], "outcome": out, "checks": checks,
        "flags": flags(case["expect"], out, checks), "passed": all(checks.values()),
        "seconds": seconds, "judge": verdict, "page_excerpt": page_text[:200],
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--only", default="", help="comma separated case ids")
    parser.add_argument("--engine", default="", help="loop, graph or loop,graph (default: from .env)")
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--vision", action="store_true", help="send screenshots (off by default: cheaper, repeatable)")
    parser.add_argument("--cache", action="store_true", help="use the reply cache (skews latency numbers)")
    parser.add_argument("--cassette", default="")
    parser.add_argument("--cassette-mode", default="auto", choices=["auto", "record", "replay"])
    parser.add_argument("--delay", type=float, default=0.0)
    args = parser.parse_args()

    settings = Settings(use_vision=args.vision, allow_private_urls=True, require_approval=False)
    engines = [e.strip() for e in (args.engine or settings.agent_engine).split(",") if e.strip()]
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if args.only:
        wanted = {c.strip() for c in args.only.split(",")}
        cases = [c for c in cases if c["id"] in wanted]

    replay_only = bool(args.cassette) and args.cassette_mode == "replay"
    inner = None if replay_only else build_llm(settings)
    llm = CassetteLLM(inner, args.cassette, args.cassette_mode) if args.cassette else inner

    tracer = build_tracer(settings)
    runtime = PlaywrightRuntime(settings)
    await runtime.start()
    results: list[dict] = []
    try:
        for engine in engines:
            for number, case in enumerate(cases, start=1):
                print(f"[{engine}] {number}/{len(cases)} {case['id']} ...", flush=True)
                result = await run_case(case, engine, args, settings, llm, runtime, tracer)
                results.append(result)
                print(f"    {'PASS' if result['passed'] else 'FAIL'}  status={result['outcome']['status']} "
                      f"steps={result['outcome']['steps']} {result['seconds']}s flags={result['flags'] or '-'}", flush=True)
                if args.delay and number < len(cases):
                    await asyncio.sleep(args.delay)
    finally:
        await runtime.close()
        tracer.close()

    report = []
    for engine in engines:
        mine = [r for r in results if r["engine"] == engine]
        if mine:
            report.append(to_markdown(engine, summarize(mine), mine))
    markdown = "\n".join(report)
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (out_dir / f"{stamp}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    (out_dir / "latest.md").write_text(markdown, encoding="utf-8")
    print("\n" + markdown)
    print(f"Saved eval/results/{stamp}.json and eval/results/latest.md. Paste latest.md into your README.")


if __name__ == "__main__":
    asyncio.run(main())
