import pytest

from app.browser.playwright_browser import _click_navigation_changed


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("https://playwright.dev/", "https://playwright.dev/docs/intro", True),
        ("https://playwright.dev/", "https://playwright.dev/?source=nav", True),
        ("https://playwright.dev/", "https://playwright.dev/#install", True),
        ("https://playwright.dev/", "https://playwright.dev/", False),
        ("https://playwright.dev/docs/intro", "https://playwright.dev/", True),
        ("", "https://playwright.dev/docs/intro", False),
        ("https://playwright.dev/", "about:blank", False),
        ("not a url", "https://playwright.dev/docs/intro", True),
    ],
)
def test_click_navigation_reconciliation_requires_a_changed_web_url(before, after, expected):
    assert _click_navigation_changed(before, after) is expected
