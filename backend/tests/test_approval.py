import asyncio

from app.agent.approval import ApprovalGate, is_risky


def test_risky_words_match_case_insensitively():
    words = ["place order", "delete"]
    assert is_risky("Place Order", words)
    assert is_risky("Delete account", words)
    assert not is_risky("Add to cart", words)


async def test_request_waits_until_resolved():
    gate = ApprovalGate()
    task = asyncio.create_task(gate.request("r1", {"element_label": "Pay now"}, timeout=5))
    await asyncio.sleep(0.05)
    assert gate.pending("r1") == {"element_label": "Pay now"}
    assert gate.resolve("r1", True) is True
    assert await task is True
    assert gate.pending("r1") is None


async def test_no_answer_counts_as_rejection():
    assert await ApprovalGate().request("r1", {}, timeout=0.05) is False


def test_resolve_without_a_waiting_request_returns_false():
    assert ApprovalGate().resolve("nobody", True) is False


async def test_credentials_are_delivered_only_to_the_waiting_run_task():
    gate = ApprovalGate()
    info = {"title": "Sign in", "url": "https://example.test/login", "fields": [{"name": "password", "type": "password"}]}
    task = asyncio.create_task(gate.request_credentials("run-1", info, timeout=5))
    await asyncio.sleep(0.05)
    assert gate.credentials_pending("run-1") == info
    assert gate.resolve_credentials("run-1", {"password": "secret-value"}) is True
    assert await task == {"password": "secret-value"}
    assert gate.credentials_pending("run-1") is None


async def test_credentials_timeout_clears_pending_request():
    gate = ApprovalGate()
    assert await gate.request_credentials("run-1", {"url": "https://example.test/login"}, timeout=0.01) is None
    assert gate.credentials_pending("run-1") is None


def test_credentials_without_a_waiting_run_are_rejected():
    assert ApprovalGate().resolve_credentials("missing", {"password": "secret"}) is False
