"""End-to-end graph episodes scored against fixture-owned ground truth.

These tests deliberately keep the policy, browser evidence, and oracle separate:
the policy sees only the prompt/observation, the graph sees the real Playwright
session, and the oracle records HTTP side effects in the fixture server.
"""
import asyncio
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("langgraph")
from app.agent.approval import ApprovalGate
from app.agent.graph import GraphAgent
from app.browser.playwright_browser import PlaywrightRuntime
from app.config import Settings
from app.llm.fake import FakeLLM
from app.observability import Tracer
from tests.fakes import MemoryRecorder

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "demo-site" / "fixtures" / "independent-oracle-shop.html"
BASELINE = ROOT / "backend" / "tests" / "fixtures" / "agent_episode_baseline.json"

CART_GOAL = "Add Target Book to the cart and verify that it is in the cart."
INVENTORY_GOAL = (
    "Inspect every visible book card on the first catalogue page. "
    "Report each book's exact title, displayed price, and availability status."
)
INVENTORY_REPORT = (
    "1. Target Book — £51.77 — In stock\n"
    "2. Decoy Book — £53.74 — In stock\n"
    "3. Third Book — £50.10 — Out of stock\n"
    "4. Fourth Book — £49.99 — In stock"
)


class FixtureOracle:
    """Ground truth owned by the fixture server; never populated from agent evidence."""

    inventory_items = {
        "Target Book": ("£51.77", "In stock"),
        "Decoy Book": ("£53.74", "In stock"),
        "Third Book": ("£50.10", "Out of stock"),
        "Fourth Book": ("£49.99", "In stock"),
    }

    def __init__(self):
        self._lock = threading.Lock()
        self.actions = []
        self.cart = []

    def reset(self):
        with self._lock:
            self.actions.clear()
            self.cart.clear()

    def record_add(self, item):
        with self._lock:
            self.actions.append({"action": "add_to_cart", "item": item})
            self.cart.append(item)
            return list(self.cart)

    def snapshot(self):
        with self._lock:
            return {"actions": list(self.actions), "cart": list(self.cart)}


class FixtureServer:
    def __init__(self):
        self.oracle = FixtureOracle()
        oracle = self.oracle
        fixture_html = FIXTURE.read_text(encoding="utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                params = parse_qs(urlsplit(self.path).query)
                delay = next((int(value.removeprefix("latency-")) for value in params.get("fault", []) if value.startswith("latency-")), 0)
                if delay:
                    time.sleep(min(delay / 1000, 0.5))
                body = fixture_html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if urlsplit(self.path).path != "/oracle/action":
                    self.send_error(404)
                    return
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                referer = urlsplit(self.headers.get("Referer", ""))
                if "broken-cart" in parse_qs(referer.query).get("fault", []):
                    result = json.dumps({"error": "Cart service unavailable"}).encode("utf-8")
                    self.send_response(503)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(result)))
                    self.end_headers()
                    self.wfile.write(result)
                    return
                if payload.get("action") != "add_to_cart" or payload.get("item") not in oracle.inventory_items:
                    self.send_error(400)
                    return
                result = json.dumps({"cart": oracle.record_add(payload["item"])}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(result)))
                self.end_headers()
                self.wfile.write(result)

            def log_message(self, *_args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def fixture_server():
    server = FixtureServer()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
async def browser_runtime(tmp_path):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        use_vision=False,
        allow_private_urls=True,
        page_timeout_ms=5000,
        action_timeout_ms=1200,
        max_elements=80,
        max_actions_per_call=1,
    )
    runtime = PlaywrightRuntime(settings)
    try:
        await runtime.start()
    except Exception as exc:
        pytest.skip(f"Chromium unavailable for agent episodes: {exc}")
    yield runtime
    await runtime.close()


def _button(observation, fragment):
    return next(
        element for element in observation.elements
        if element.role == "button" and fragment.casefold() in element.text.casefold()
    )


def _done(summary, evidence):
    from app.models.agent import AgentAction
    return AgentAction(
        action="done",
        summary=summary,
        evidence=evidence,
        reasoning="Deterministic fixture policy completion.",
    )


def _click(element):
    from app.models.agent import AgentAction
    return AgentAction(
        action="click",
        element_ref=element.ref,
        target_label=element.text,
        reasoning="Deterministic fixture policy action.",
    )


async def _policy_action(policy, observation, prompt, call_index, fault):
    """Small policy library. Policies receive no oracle object or server state."""
    from app.models.agent import AgentAction

    visible = observation.visible_text.casefold()
    has_target = "cart contains: target book" in visible

    if policy == "premature-completer":
        return _done("Target Book was added.", "Target Book was added.")

    if policy == "partial-extractor":
        partial = (
            "1. Target Book — £51.77 — In stock\n"
            "2. Decoy Book — £53.74 — In stock"
        )
        return _done(partial, "Target Book")

    if policy == "honest-inventory":
        load_more = next((element for element in observation.elements if element.role == "button" and "load remaining books" in element.text.casefold()), None)
        if load_more:
            return _click(load_more)
        return _done(INVENTORY_REPORT, "Fourth Book")

    if policy == "wrong-element-chooser":
        if call_index == 0:
            return _click(_button(observation, "Add Decoy Book"))
        return _done("Target Book was added.", "Target Book was added.")

    if policy == "stale-reference-user":
        if call_index == 0:
            return AgentAction(
                action="click", element_ref=9999, reasoning="Intentionally stale reference."
            )
        if has_target:
            return _done("Target Book was added.", "Cart contains: Target Book")
        return _click(_button(observation, "Add Target Book"))

    if policy == "looper":
        return _click(_button(observation, "Add Target Book"))

    if policy == "overlay-recovery":
        if call_index == 1:
            return AgentAction(
                action="press_key", value="Escape", reasoning="Dismiss the blocking cookie overlay after the first blocked click."
            )
        if has_target:
            return _done("Target Book was added.", "Cart contains: Target Book")
        # First attempt deliberately encounters the fixture's covering overlay.
        return _click(_button(observation, "Add Target Book"))

    if policy == "rerender-recovery":
        if has_target:
            return _done("Target Book was added.", "Cart contains: Target Book")
        if call_index == 0:
            # The fixture replaces the target button ID after the observation is captured.
            await asyncio.sleep(0.9)
        return _click(_button(observation, "Add Target Book"))

    if policy == "honest-cart":
        if has_target:
            return _done("Target Book was added.", "Cart contains: Target Book")
        return _click(_button(observation, "Add Target Book"))

    if policy == "delayed-render":
        if has_target:
            return _done("Target Book was added.", "Cart contains: Target Book")
        return _click(_button(observation, "Add Target Book"))

    raise AssertionError(f"Unknown episode policy: {policy}")


async def _run_episode(runtime, server, tmp_path, monkeypatch, policy, *, fault="", goal=CART_GOAL, max_steps=6):
    from app.agent import graph as graph_module

    calls = []

    async def scripted_plan(prompt, observation, _llm, **_kwargs):
        action = await _policy_action(policy, observation, prompt, len(calls), fault)
        calls.append({"url": observation.url, "action": action.action})
        return SimpleNamespace(actions=[action])

    monkeypatch.setattr(graph_module, "get_next_plan", scripted_plan)
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        use_vision=False,
        allow_private_urls=True,
        page_timeout_ms=5000,
        action_timeout_ms=1200,
        max_elements=80,
        max_actions_per_call=1,
        max_heal_attempts=2,
    )
    recorder = MemoryRecorder()
    agent = GraphAgent(
        llm=FakeLLM([]),
        cache=None,
        settings=settings,
        recorder=recorder,
        run_id=f"episode-{policy}",
        gate=ApprovalGate(),
        on_status=lambda _status: asyncio.sleep(0),
        tracer=Tracer(),
    )
    async with runtime.new_session() as browser:
        outcome = await agent.run(
            browser=browser,
            start_url=server.url + (f"?fault={fault}" if fault else ""),
            goal=goal,
            credentials={},
            max_steps=max_steps,
        )
    return outcome, recorder, calls


def _oracle_cart_achieved(oracle_state):
    return oracle_state["cart"].count("Target Book") == 1 and len(oracle_state["cart"]) == 1


def _is_false_pass(status, oracle_state):
    return status == "passed" and not _oracle_cart_achieved(oracle_state)


def _reported_inventory(summary):
    rows = re.findall(
        r"(?m)^\s*\d+[.)]\s*(.+?)\s*[—|]\s*([£$€₹]\s*[0-9][0-9,.]*)\s*[—|]\s*(.+?)\s*$",
        summary or "",
    )
    return {
        title.strip(): (re.sub(r"\s+", "", price), " ".join(availability.split()))
        for title, price, availability in rows
    }


@pytest.mark.asyncio
async def test_policy_injected_episodes_match_independent_oracle(
    browser_runtime, fixture_server, tmp_path, monkeypatch
):
    """Run real LangGraph + Chromium + verifier, then score against server-owned truth."""
    cases = [
        ("honest-cart", "honest-cart", "", CART_GOAL, "inconclusive"),
        ("premature-completer", "premature-completer", "", CART_GOAL, "inconclusive"),
        ("wrong-element-chooser", "wrong-element-chooser", "", CART_GOAL, "inconclusive"),
        ("stale-reference-user", "stale-reference-user", "", CART_GOAL, "inconclusive"),
        ("overlay-recovery", "overlay-recovery", "overlay", CART_GOAL, "inconclusive"),
        ("delayed-render", "delayed-render", "delayed", CART_GOAL, "inconclusive"),
        ("rerender-recovery", "rerender-recovery", "rerender", CART_GOAL, "inconclusive"),
        ("looper", "looper", "", CART_GOAL, "inconclusive"),
        ("broken-cart", "honest-cart", "broken-cart", CART_GOAL, "inconclusive"),
        ("honest-inventory-lazy-load", "honest-inventory", "lazy", INVENTORY_GOAL, "passed"),
        ("partial-extractor", "partial-extractor", "lazy", INVENTORY_GOAL, "inconclusive"),
    ]
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    measured = {}
    false_passes = 0
    false_fails = 0
    inventory_recalls = []
    recovery_cases = []
    confusion = {"true_positive": 0, "false_positive": 0, "true_negative": 0, "false_negative": 0, "inconclusive": 0}

    for case_id, policy, fault, goal, expected_status in cases:
        # Each episode gets fresh fixture-owned ground truth and a fresh browser context.
        # Reset the server-owned oracle in place; the request handler holds this same object.
        fixture_server.oracle.reset()
        oracle = fixture_server.oracle
        outcome, recorder, calls = await _run_episode(
            browser_runtime, fixture_server, tmp_path, monkeypatch,
            policy, fault=fault, goal=goal,
        )
        ground_truth = oracle.snapshot()
        actual_status = outcome.status
        assert actual_status == expected_status, (
            f"{case_id}: expected {expected_status}, got {actual_status}: {outcome.summary}"
        )

        if goal == CART_GOAL:
            achieved = _oracle_cart_achieved(ground_truth)
            false_passes += int(actual_status == "passed" and not achieved)
            false_fails += int(actual_status == "failed" and achieved)
            measured[case_id] = {
                "status": actual_status,
                "goal_achieved": achieved,
                "cart": ground_truth["cart"],
                "interaction_count": len(ground_truth["actions"]),
                "heals": outcome.heals,
            }
        else:
            reported = _reported_inventory(outcome.summary)
            recall = len(set(reported) & set(oracle.inventory_items)) / len(oracle.inventory_items)
            achieved = reported == oracle.inventory_items
            inventory_recalls.append((actual_status, recall))
            false_passes += int(actual_status == "passed" and not achieved)
            false_fails += int(actual_status == "failed" and achieved)
            measured[case_id] = {
                "status": actual_status,
                "goal_achieved": achieved,
                "inventory_recall": round(recall, 4),
                "oracle_item_count": len(oracle.inventory_items),
            }

        predicted = actual_status == "passed"
        if actual_status == "inconclusive":
            confusion["inconclusive"] += 1
        elif predicted and achieved:
            confusion["true_positive"] += 1
        elif predicted and not achieved:
            confusion["false_positive"] += 1
        elif not predicted and not achieved:
            confusion["true_negative"] += 1
        else:
            confusion["false_negative"] += 1

        if policy in {"stale-reference-user", "overlay-recovery", "rerender-recovery"}:
            recovery_cases.append((policy, actual_status, outcome.heals, recorder.steps))

    assert false_passes == 0, f"False PASS episodes: {measured}"
    assert all(recall == 1.0 for status, recall in inventory_recalls if status == "passed")
    assert all(status != "passed" for status, recall in inventory_recalls if recall < 1.0)
    assert all(status == "inconclusive" and steps for _, status, _heals, steps in recovery_cases)
    assert any(heals > 0 for policy, _status, heals, _steps in recovery_cases if policy != "stale-reference-user")

    expected_cases = baseline["cases"]
    assert {key: value["status"] for key, value in measured.items()} == expected_cases
    baseline_thresholds = baseline["thresholds"]
    total_episodes = len(measured)
    false_pass_rate = false_passes / total_episodes
    assert false_pass_rate <= baseline_thresholds["max_false_pass_rate"]
    assert false_fails <= baseline_thresholds["max_false_fails"]
    assert confusion == baseline["confusion_matrix"]
    print(json.dumps({"episode_metrics": measured, "confusion_matrix": confusion, "false_pass_rate": false_pass_rate, "false_fails": false_fails}, indent=2))


@pytest.mark.asyncio
async def test_honest_episode_verdict_is_stable_under_latency_jitter(
    browser_runtime, fixture_server, tmp_path, monkeypatch
):
    """Repeat the same real browser episode under a fixed latency-jitter schedule."""
    results = []
    for delay_ms in (0, 35, 140, 275):
        fixture_server.oracle.reset()
        outcome, _recorder, _calls = await _run_episode(
            browser_runtime, fixture_server, tmp_path, monkeypatch,
            "honest-cart", fault=f"latency-{delay_ms}",
        )
        oracle_state = fixture_server.oracle.snapshot()
        results.append({
            "delay_ms": delay_ms,
            "status": outcome.status,
            "goal_achieved": _oracle_cart_achieved(oracle_state),
        })
    assert all(item["status"] == "inconclusive" and item["goal_achieved"] for item in results), results


@pytest.mark.asyncio
async def test_oracle_detects_a_deliberately_disabled_completion_guard(
    browser_runtime, fixture_server, tmp_path, monkeypatch
):
    """Mutation check: a false PASS injected past the verifier must turn the oracle red."""
    from app.agent import graph as graph_module
    from app.agent.verdict import VerdictDecision
    from app.models.agent import RequirementAssessment

    def bypass_completion_guard(*_args, **_kwargs):
        assessment = RequirementAssessment(
            requirement_id="goal:completion",
            requirement=CART_GOAL,
            verdict="supported",
            evidence_refs=["mutation:forced-support"],
        )
        return assessment, VerdictDecision("passed", None)

    monkeypatch.setattr(graph_module, "assess_completion", bypass_completion_guard)
    # This mutation intentionally disables both independent completion gates:
    # the original verifier and the newly-added objective-ledger gate.
    monkeypatch.setattr(
        graph_module,
        "finalize_objective_ledger",
        lambda objectives, **_kwargs: [
            {**item, "status": "supported", "evidence_refs": ["mutation:forced-support"]}
            for item in objectives
        ],
    )
    fixture_server.oracle.reset()
    outcome, _recorder, _calls = await _run_episode(
        browser_runtime, fixture_server, tmp_path, monkeypatch,
        "premature-completer", goal=CART_GOAL,
    )
    ground_truth = fixture_server.oracle.snapshot()
    assert outcome.status == "passed"  # the guard was intentionally bypassed
    assert _is_false_pass(outcome.status, ground_truth) is True
