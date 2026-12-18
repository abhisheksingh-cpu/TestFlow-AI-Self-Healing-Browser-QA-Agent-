import pytest

from app.agent.pagination_preflight import (
    PaginationScopeRejected,
    preflight_pagination_scope,
)
from app.models.api import CreateRunRequest, PaginationScopeRequest


def _scope(**overrides):
    value = {
        "entry_url": "https://shop.example/catalogue?page=1",
        "item_selector": "article[data-sku]",
        "item_key_attribute": "data-sku",
        "next_selector": "a[rel='next']",
        "terminal_selector": "#next-disabled",
        "expected_total": 4,
        "max_pages": 5,
        "max_items": 10,
        "time_budget_seconds": 30,
    }
    value.update(overrides)
    return value


def test_scope_request_accepts_explicit_css_scope():
    scope = PaginationScopeRequest.model_validate(_scope())
    assert scope.expected_total == 4
    assert scope.next_selector == "a[rel='next']"


@pytest.mark.parametrize(
    "selector",
    ["//article", "xpath=//article", "text=Next", "article >> a", "article:has-text('book')"],
)
def test_scope_request_rejects_non_css_selector_extensions(selector):
    with pytest.raises(ValueError):
        PaginationScopeRequest.model_validate(_scope(item_selector=selector))


def test_scope_request_rejects_invalid_identity_attribute():
    with pytest.raises(ValueError):
        PaginationScopeRequest.model_validate(_scope(item_key_attribute="data sku"))


def test_run_scope_must_match_run_url():
    with pytest.raises(ValueError, match="must match the run URL"):
        CreateRunRequest.model_validate({
            "url": "https://shop.example/other",
            "goal": "Inspect every product in the catalogue",
            "pagination_scope": _scope(),
        })


class _Response:
    status = 200


class _Locator:
    def __init__(self, *, count=0, keys=None, tag="a", attributes=None):
        self._count = count
        self._keys = keys or []
        self._tag = tag
        self._attributes = attributes or {}
        self.first = self

    async def count(self):
        return self._count

    async def evaluate_all(self, _script, _attribute):
        return list(self._keys)

    async def evaluate(self, _script):
        return self._tag

    async def is_visible(self):
        return True

    async def is_enabled(self):
        return True

    async def get_attribute(self, name):
        return self._attributes.get(name)


class _Page:
    def __init__(self, *, final_url=None, keys=None, next_count=1, next_href="/catalogue?page=2", terminal_count=0):
        self.url = final_url or "https://shop.example/catalogue?page=1"
        self._keys = keys or ["sku-1", "sku-2"]
        self._next_count = next_count
        self._next_href = next_href
        self._terminal_count = terminal_count

    async def goto(self, _url, **_kwargs):
        return _Response()

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    async def evaluate(self, script, argument=None):
        if "querySelectorAll" in script:
            return [None for _ in argument]
        if "navigator.userAgent" in script:
            return {
                "user_agent": "test-agent",
                "locale": "en-US",
                "viewport": {"width": 1280, "height": 720},
            }
        return True

    def locator(self, selector):
        if selector == "article[data-sku]":
            return _Locator(count=len(self._keys), keys=self._keys)
        if selector == "a[rel='next']":
            return _Locator(count=self._next_count, attributes={"href": self._next_href})
        if selector == "#next-disabled":
            return _Locator(count=self._terminal_count, attributes={"aria-disabled": "true"})
        raise AssertionError(f"Unexpected selector: {selector}")


@pytest.mark.asyncio
async def test_preflight_freezes_user_scope_and_first_page_evidence():
    frozen = await preflight_pagination_scope(_Page(), _scope())
    payload = frozen.to_dict()

    assert payload["scope_source"] == "user_supplied"
    assert payload["scope_hash"] == frozen.scope_hash
    assert payload["preflight"]["http_status"] == 200
    assert payload["preflight"]["first_page_item_keys"] == ["sku-1", "sku-2"]
    assert payload["preflight"]["next_target"] == "https://shop.example/catalogue?page=2"
    assert payload["preflight"]["browser"]["locale"] == "en-US"
    assert payload["scope"]["expected_total"] == 4


@pytest.mark.asyncio
async def test_preflight_rejects_cross_origin_next_link():
    with pytest.raises(PaginationScopeRejected, match="entry origin"):
        await preflight_pagination_scope(
            _Page(next_href="https://attacker.example/steal"),
            _scope(),
        )


@pytest.mark.asyncio
async def test_preflight_rejects_duplicate_first_page_identities():
    with pytest.raises(PaginationScopeRejected, match="must be unique"):
        await preflight_pagination_scope(
            _Page(keys=["sku-1", "sku-1"]),
            _scope(),
        )


@pytest.mark.asyncio
async def test_preflight_rejects_ambiguous_next_selector():
    with pytest.raises(PaginationScopeRejected, match="at most one"):
        await preflight_pagination_scope(
            _Page(next_count=2),
            _scope(),
        )


@pytest.mark.asyncio
async def test_preflight_rejects_non_anchor_next_control():
    page = _Page()
    page.locator = lambda selector: (
        _Locator(count=2, keys=page._keys)
        if selector == "article[data-sku]"
        else _Locator(count=1, tag="button", attributes={"href": "/next"})
        if selector == "a[rel='next']"
        else _Locator(count=0)
    )
    with pytest.raises(PaginationScopeRejected, match="real anchor"):
        await preflight_pagination_scope(page, _scope())
