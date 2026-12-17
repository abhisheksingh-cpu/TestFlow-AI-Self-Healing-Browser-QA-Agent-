import pytest

from app.runner import _install_queued_v1_browser_safety


class CompleteBrowserRuntime:
    def __init__(self):
        self.guard = None
        self.journal = None

    def set_action_guard(self, callback):
        self.guard = callback

    def set_action_journal(self, begin_intent, finish_intent):
        self.journal = (begin_intent, finish_intent)


class MissingJournalRuntime:
    def set_action_guard(self, callback):
        self.guard = callback


class MissingGuardRuntime:
    def set_action_journal(self, begin_intent, finish_intent):
        self.journal = (begin_intent, finish_intent)


def test_queued_v1_runtime_installs_both_safety_capabilities():
    browser = CompleteBrowserRuntime()
    repo = object()
    grant = {"run_id": "run-1"}

    _install_queued_v1_browser_safety(browser, repo, grant)

    assert callable(browser.guard)
    assert browser.journal is not None
    assert len(browser.journal) == 2


@pytest.mark.parametrize(
    ("browser", "missing"),
    [
        (MissingJournalRuntime(), "durable action journal"),
        (MissingGuardRuntime(), "action authority guard"),
        (object(), "action authority guard, durable action journal"),
    ],
)
def test_queued_v1_runtime_fails_closed_when_safety_capability_is_missing(browser, missing):
    with pytest.raises(RuntimeError, match=missing):
        _install_queued_v1_browser_safety(browser, object(), {"run_id": "run-1"})

from types import SimpleNamespace

from app.runner import _queued_v1_public_policy_error


def test_queued_v1_policy_allows_only_public_unauthenticated_specs():
    settings = SimpleNamespace(allow_private_urls=False)
    spec = {"egress_policy": {"allow_private_urls": False}}
    assert _queued_v1_public_policy_error(spec, settings) is None

    for key in ("credentials", "credential_refs", "auth", "auth_binding"):
        rejected = {**spec, key: {"password": "must-not-be-used"}}
        decision = _queued_v1_public_policy_error(rejected, settings)
        assert decision is not None
        assert decision[0] == "queued_auth_not_supported"

    private_enabled = SimpleNamespace(allow_private_urls=True)
    decision = _queued_v1_public_policy_error(spec, private_enabled)
    assert decision is not None
    assert decision[0] == "queued_private_target_policy"

    private_spec = {"egress_policy": {"allow_private_urls": True}}
    decision = _queued_v1_public_policy_error(private_spec, settings)
    assert decision is not None
    assert decision[0] == "queued_private_target_policy"
