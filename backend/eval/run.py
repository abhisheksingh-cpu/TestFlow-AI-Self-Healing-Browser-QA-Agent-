"""Benchmark TestFlow on deterministic demo cases or read-only public websites.

Run from the backend folder:
    python -m eval.run --suite demo --base-url http://localhost:8080
    python -m eval.run --suite public --only python_control_flow,fastapi_first_steps

Public cases use real websites and independent URL/title/content checks. They are
manual smoke benchmarks, not CI tests: websites and model responses can change.
Keep vision, response cache and LLM judge disabled for comparable baseline runs.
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
from app.runner import _container_memory_usage_percent
from eval.judge import judge_case
from eval.metrics import evaluate, flags, summarize, to_markdown

HERE = Path(__file__).parent


class EvalRecorder:
    """Capture step outcomes and bounded cgroup samples; never retain screenshots."""

    def __init__(self) -> None:
        self.steps = []
        self.peak_memory_percent = _container_memory_usage_percent()

    def _sample_memory(self) -> None:
        value = _container_memory_usage_percent()
        if value is not None:
            self.peak_memory_percent = max(self.peak_memory_percent or 0.0, value)

    async def event(self, type_: str, data: dict) -> None:
        pass

    async def step(self, step) -> None:
        self.steps.append(step)
        self._sample_memory()

    async def screenshot(self, index: int, png: bytes) -> str:
        # The benchmark measures task behavior, not evidence retention.
        return ""


async def run_case(case: dict, engine: str, args, settings: Settings, llm: LLMClient,
                   runtime: PlaywrightRuntime, tracer) -> dict:
    start_metrics()
    recorder = EvalRecorder()
    agent = build_agent(
        engine=engine, llm=llm, cache=MemoryCache() if args.cache else None, settings=settings,
        recorder=recorder, run_id=f"eval-{case['id']}", gate=ApprovalGate(), tracer=tracer,
    )
    url = case.get("start_url") or (args.base_url.rstrip("/") + case["path"])
    began = time.monotonic()
    page_text = ""
    final_url = ""
    page_title = ""
    memory_start = _container_memory_usage_percent()
    async with runtime.new_session() as browser:
        try:
            outcome = await asyncio.wait_for(
                agent.run(browser=browser, start_url=url, goal=case["goal"],
                          credentials=case.get("credentials", {}), max_steps=case.get("max_steps", 15)),
                timeout=settings.run_timeout_seconds,
            )
        except Exception as exc:
            outcome = Outcome(status="error", summary=f"{type(exc).__name__}: {exc}"[:300],
                              **metrics_fields(settings))
        try:
            page_text = await browser.page_text(limit=6500)
            page_title = await browser.page_title()
            final_url = browser._page.url
        except Exception:
            pass
    memory_end = _container_memory_usage_percent()
    seconds = round(time.monotonic() - began, 2)

    out = outcome.model_dump()
    checks = evaluate(case["expect"], out, page_text, final_url=final_url, page_title=page_title)
    objective_checks = {
        key: value for key, value in checks.items()
        if key not in {"status", "min_heals", "bug_reported"}
    }
    task_completed = bool(objective_checks) and all(objective_checks.values())
    action_steps = [
        step for step in recorder.steps
        if getattr(step, "action", "") not in {"done", "report_bug"}
    ]
    action_attempts = len(action_steps)
    action_successes = sum(1 for step in action_steps if getattr(step, "status", "") == "ok")
    action_success_rate = round(action_successes / action_attempts, 4) if action_attempts else None
    peak_memory = recorder.peak_memory_percent
    for value in (memory_start, memory_end):
        if value is not None:
            peak_memory = max(peak_memory or 0.0, value)
    verdict = await judge_case(llm, case["goal"], out, page_text) if args.judge else None
    return {
        "id": case["id"], "engine": engine, "goal": case["goal"], "outcome": out,
        "checks": checks, "objective_checks": objective_checks,
        "task_completed": task_completed, "agent_reported_complete": outcome.status == "passed",
        "flags": flags(case["expect"], out, checks),
        "passed": all(checks.values()), "seconds": seconds, "judge": verdict,
        "final_url": final_url, "page_title": page_title, "page_excerpt": page_text[:240],
        "action_attempts": action_attempts, "action_successes": action_successes,
        "action_success_rate": action_success_rate,
        "memory_start_percent": memory_start, "memory_end_percent": memory_end,
        "memory_peak_percent": peak_memory,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suite", choices=["demo", "public"], default="demo")
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--only", default="", help="comma separated case ids")
    parser.add_argument("--engine", default="", help="loop, graph or loop,graph (default: from .env)")
    parser.add_argument("--judge", action="store_true", help="adds extra Gemini calls; not recommended for baseline")
    parser.add_argument("--vision", action="store_true", help="send screenshots; off by default")
    parser.add_argument("--cache", action="store_true", help="use reply cache; skews latency numbers")
    parser.add_argument("--cassette", default="")
    parser.add_argument("--cassette-mode", default="auto", choices=["auto", "record", "replay"])
    parser.add_argument("--delay", type=float, default=None)
    args = parser.parse_args()
    if args.delay is None:
        args.delay = 2.0 if args.suite == "public" else 0.0

    settings = Settings(
        use_vision=args.vision,
        allow_private_urls=args.suite == "demo",
        require_approval=False,
    )
    engines = [e.strip() for e in (args.engine or settings.agent_engine).split(",") if e.strip()]
    cases_file = HERE / ("cases_public.json" if args.suite == "public" else "cases.json")
    cases = json.loads(cases_file.read_text(encoding="utf-8"))
    if args.suite == "public":
        for case in cases:
            if not case.get("start_url", "").startswith("https://") or case.get("credentials"):
                raise ValueError(f"Public benchmark case {case.get('id')} must use HTTPS and no credentials")
    if args.only:
        wanted = {item.strip() for item in args.only.split(",") if item.strip()}
        cases = [case for case in cases if case["id"] in wanted]
        missing = wanted - {case["id"] for case in cases}
        if missing:
            raise SystemExit(f"Unknown case id(s): {', '.join(sorted(missing))}")
    if not cases:
        raise SystemExit("No benchmark cases selected.")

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
                print(
                    f"    {'PASS' if result['passed'] else 'FAIL'} "
                    f"task_completed={result['task_completed']} "
                    f"actions={result['action_successes']}/{result['action_attempts']} "
                    f"status={result['outcome']['status']} steps={result['outcome']['steps']} "
                    f"{result['seconds']}s flags={result['flags'] or '-'}",
                    flush=True,
                )
                if args.delay and number < len(cases):
                    await asyncio.sleep(args.delay)
    finally:
        await runtime.close()
        tracer.close()

    reports = []
    for engine in engines:
        mine = [item for item in results if item["engine"] == engine]
        if mine:
            reports.append(to_markdown(engine, summarize(mine), mine))
    markdown = "\n".join(reports)
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (out_dir / f"{stamp}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    (out_dir / "latest.md").write_text(markdown, encoding="utf-8")
    print("\n" + markdown)
    print(f"Saved eval/results/{stamp}.json and eval/results/latest.md.")


if __name__ == "__main__":
    asyncio.run(main())
