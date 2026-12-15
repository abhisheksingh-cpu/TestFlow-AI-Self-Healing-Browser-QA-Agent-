"""Server-owned ground truth and browser-level pagination fault injection.

The oracle records pages served by the fixture HTTP server. It never reads a
TestFlow traversal ledger, browser observation, or LLM report.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pytest


ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "demo-site" / "fixtures" / "paginated-oracle-shop.html"

GROUND_TRUTH = {
    1: (
        {"id": "book-001", "title": "Reliable Systems", "price": "£12.50", "availability": "In stock"},
        {"id": "book-002", "title": "Browser Testing", "price": "£18.00", "availability": "In stock"},
    ),
    2: (
        {"id": "book-003", "title": "Distributed Workflows", "price": "£21.25", "availability": "Out of stock"},
        {"id": "book-004", "title": "Practical Verification", "price": "£16.75", "availability": "In stock"},
    ),
    3: (
        {"id": "book-005", "title": "Web Automation", "price": "£14.00", "availability": "In stock"},
        {"id": "book-006", "title": "Testing at Scale", "price": "£24.50", "availability": "In stock"},
    ),
}


class PaginationOracleServer:
    def __init__(self):
        self._lock = threading.Lock()
        self._served_pages = {}
        template = FIXTURE.read_text(encoding="utf-8")
        oracle = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status, body, content_type):
                encoded = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self):
                parsed = urlsplit(self.path)
                params = parse_qs(parsed.query)
                session = params.get("session", [""])[0]
                fault = params.get("fault", [""])[0]
                if not session or len(session) > 80:
                    self.send_error(400)
                    return

                if parsed.path == "/paginated-shop":
                    try:
                        page_number = int(params.get("page", ["1"])[0])
                    except ValueError:
                        self.send_error(400)
                        return
                    if page_number not in GROUND_TRUTH:
                        self.send_error(404)
                        return
                    with oracle._lock:
                        oracle._served_pages.setdefault(session, []).append(page_number)

                    content_page = page_number
                    if fault == "stale_middle" and page_number == 2:
                        content_page = 1
                    cards = []
                    if not (fault == "empty_middle" and page_number == 2):
                        for item in GROUND_TRUTH[content_page]:
                            cards.append(
                                '<article data-item-id="{id}">'
                                '<h2>{title}</h2><p>{price}</p><p>{availability}</p>'
                                '</article>'.format(**item)
                            )

                    next_page = page_number + 1
                    if fault == "skip_middle" and page_number == 1:
                        next_page = 3
                    elif fault == "repeat_link" and page_number == 2:
                        next_page = 1
                    suppress_next = fault == "premature_stop" and page_number == 1
                    has_next = not suppress_next and next_page in GROUND_TRUTH
                    next_link = (
                        '<a rel="next" href="/paginated-shop?{query}">Next</a>'.format(
                            query=urlencode({"session": session, "page": next_page, "fault": fault})
                        )
                        if has_next else
                        '<span id="next-disabled" aria-disabled="true">No next page</span>'
                    )
                    previous = (
                        '<a rel="prev" href="/paginated-shop?{query}">Previous</a>'.format(
                            query=urlencode({"session": session, "page": page_number - 1, "fault": fault})
                        )
                        if page_number > 1 else ""
                    )
                    body = (
                        template.replace("{{PAGE}}", str(page_number))
                        .replace("{{PAGE_COUNT}}", str(len(GROUND_TRUTH)))
                        .replace("{{ITEMS}}", "\\n".join(cards))
                        .replace("{{PREVIOUS}}", previous)
                        .replace("{{NEXT}}", next_link)
                    )
                    self._send(200, body, "text/html; charset=utf-8")
                    return

                if parsed.path == "/oracle/pagination":
                    with oracle._lock:
                        served = list(oracle._served_pages.get(session, []))
                    truth = {
                        "session": session,
                        "page_count": len(GROUND_TRUTH),
                        "page_map": {
                            str(number): [item["id"] for item in items]
                            for number, items in GROUND_TRUTH.items()
                        },
                        "inventory_ids": [
                            item["id"] for items in GROUND_TRUTH.values() for item in items
                        ],
                        "served_pages": served,
                    }
                    self._send(200, json.dumps(truth), "application/json")
                    return

                self.send_error(404)

            def log_message(self, *_args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def pagination_oracle_server():
    server = PaginationOracleServer()
    try:
        yield server
    finally:
        server.close()


def _get_json(url):
    with urlopen(url, timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))


def _visit(server, session, page):
    query = urlencode({"session": session, "page": page})
    with urlopen(f"{server.url}/paginated-shop?{query}", timeout=3) as response:
        return response.read().decode("utf-8")


def _oracle(server, session):
    query = urlencode({"session": session})
    return _get_json(f"{server.url}/oracle/pagination?{query}")


async def _run_browser_traversal(server, session, fault, tmp_path):
    from app.agent.pagination_traversal import traverse_next_link_pages
    from app.browser.playwright_browser import PlaywrightRuntime
    from app.config import Settings

    query = {"session": session, "page": 1, "fault": fault}
    entry_url = f"{server.url}/paginated-shop?{urlencode(query)}"
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        allow_private_urls=True,
        page_timeout_ms=5000,
        action_timeout_ms=1200,
    )
    runtime = PlaywrightRuntime(settings)
    try:
        await runtime.start()
    except Exception as exc:
        pytest.skip(f"Chromium unavailable for pagination traversal: {exc}")

    try:
        async with runtime.new_session() as browser:
            ledger, bookend = await traverse_next_link_pages(
                browser._page,
                {
                    "entry_url": entry_url,
                    "max_pages": 5,
                    "max_items": 10,
                    "expected_total": 6,
                    "item_selector": "article[data-item-id]",
                    "item_key_attribute": "data-item-id",
                    "next_selector": "a[rel='next']",
                    "terminal_selector": "#next-disabled",
                    "settle_timeout_ms": 5000,
                },
            )
    finally:
        await runtime.close()
    return entry_url, ledger, bookend


def test_oracle_exposes_ground_truth_and_server_owned_page_log(pagination_oracle_server):
    session = "complete-crawl"
    pages = [_visit(pagination_oracle_server, session, number) for number in (1, 2, 3)]
    truth = _oracle(pagination_oracle_server, session)

    assert all("Paginated Oracle Shop" in page for page in pages)
    assert truth["page_count"] == 3
    assert truth["served_pages"] == [1, 2, 3]
    assert truth["page_map"] == {
        "1": ["book-001", "book-002"],
        "2": ["book-003", "book-004"],
        "3": ["book-005", "book-006"],
    }
    assert len(truth["inventory_ids"]) == 6
    assert len(set(truth["inventory_ids"])) == 6


def test_oracle_independently_exposes_a_skipped_page(pagination_oracle_server):
    session = "skipped-middle-page"
    _visit(pagination_oracle_server, session, 1)
    _visit(pagination_oracle_server, session, 3)
    truth = _oracle(pagination_oracle_server, session)

    assert truth["served_pages"] == [1, 3]
    assert truth["served_pages"] != list(range(1, truth["page_count"] + 1))
    assert truth["inventory_ids"] == [
        "book-001", "book-002", "book-003",
        "book-004", "book-005", "book-006",
    ]


def test_oracle_logs_are_isolated_by_session(pagination_oracle_server):
    _visit(pagination_oracle_server, "session-a", 1)
    _visit(pagination_oracle_server, "session-b", 2)

    assert _oracle(pagination_oracle_server, "session-a")["served_pages"] == [1]
    assert _oracle(pagination_oracle_server, "session-b")["served_pages"] == [2]


@pytest.mark.asyncio
async def test_playwright_traversal_is_scored_by_independent_oracle(
    pagination_oracle_server, tmp_path
):
    from app.agent.pagination import PASS, verify_pagination_ledger

    session = "playwright-complete-crawl"
    entry_url, ledger, bookend = await _run_browser_traversal(
        pagination_oracle_server, session, "", tmp_path
    )
    verification = verify_pagination_ledger(
        {"entry_url": entry_url, "max_pages": 5, "max_items": 10, "expected_total": 6},
        ledger,
        final_observation=bookend,
    )
    truth = _oracle(pagination_oracle_server, session)

    assert verification.verdict == PASS, verification.reasons
    assert verification.item_keys == tuple(truth["inventory_ids"])
    assert [page["ordinal"] for page in ledger] == [1, 2, 3]
    assert truth["served_pages"] == [1, 2, 3, 1]


@pytest.mark.parametrize(
    ("fault", "expected_visits"),
    [
        ("skip_middle", [1, 3, 1]),
        ("repeat_link", [1, 2, 1, 2, 1, 1]),
        ("premature_stop", [1, 1]),
        ("stale_middle", [1, 2, 3, 1]),
        ("empty_middle", [1, 2, 3, 1]),
    ],
)
@pytest.mark.asyncio
async def test_browser_faults_never_produce_a_false_pass(
    pagination_oracle_server, tmp_path, fault, expected_visits
):
    from app.agent.pagination import PASS, verify_pagination_ledger

    session = f"browser-fault-{fault}"
    entry_url, ledger, bookend = await _run_browser_traversal(
        pagination_oracle_server, session, fault, tmp_path
    )
    verification = verify_pagination_ledger(
        {"entry_url": entry_url, "max_pages": 5, "max_items": 10, "expected_total": 6},
        ledger,
        final_observation=bookend,
    )
    truth = _oracle(pagination_oracle_server, session)

    assert truth["served_pages"] == expected_visits
    assert verification.verdict != PASS, (
        f"{fault} unexpectedly passed with inventory {verification.item_keys}"
    )


@pytest.mark.asyncio
async def test_production_pagination_executor_passes_only_complete_oracle_inventory(
    pagination_oracle_server, tmp_path
):
    from app.agent.pagination_execution import execute_pagination_scope
    from app.browser.playwright_browser import PlaywrightRuntime
    from app.config import Settings

    session = "production-clean"
    entry_url = (
        f"{pagination_oracle_server.url}/paginated-shop?"
        f"{urlencode({'session': session, 'page': 1, 'fault': ''})}"
    )
    scope = {
        "entry_url": entry_url,
        "item_selector": "article[data-item-id]",
        "item_key_attribute": "data-item-id",
        "next_selector": "a[rel='next']",
        "terminal_selector": "#next-disabled",
        "expected_total": 6,
        "max_pages": 5,
        "max_items": 10,
        "time_budget_seconds": 30,
    }
    runtime = PlaywrightRuntime(Settings(
        _env_file=None, data_dir=tmp_path, allow_private_urls=True,
        page_timeout_ms=5000, action_timeout_ms=1200,
    ))
    try:
        await runtime.start()
    except Exception as exc:
        pytest.skip(f"Chromium unavailable for production pagination: {exc}")
    try:
        async with runtime.new_session() as browser:
            report = await execute_pagination_scope(
                browser.page, scope, allow_private_urls=True
            )
    finally:
        await runtime.close()

    truth = _oracle(pagination_oracle_server, session)
    assert report["verdict"] == "PASS"
    assert report["page_count"] == 3
    assert report["item_count"] == 6
    assert [item["item_key"] for item in report["inventory"]] == truth["inventory_ids"]
    assert truth["served_pages"] == [1, 1, 2, 3, 1]
    assert report["scope_hash"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    ["skip_middle", "repeat_link", "premature_stop", "stale_middle", "empty_middle"],
)
async def test_production_pagination_executor_never_passes_browser_faults(
    pagination_oracle_server, tmp_path, fault
):
    from app.agent.pagination_execution import execute_pagination_scope
    from app.browser.playwright_browser import PlaywrightRuntime
    from app.config import Settings

    session = f"production-fault-{fault}"
    entry_url = (
        f"{pagination_oracle_server.url}/paginated-shop?"
        f"{urlencode({'session': session, 'page': 1, 'fault': fault})}"
    )
    scope = {
        "entry_url": entry_url,
        "item_selector": "article[data-item-id]",
        "item_key_attribute": "data-item-id",
        "next_selector": "a[rel='next']",
        "terminal_selector": "#next-disabled",
        "expected_total": 6,
        "max_pages": 5,
        "max_items": 10,
        "time_budget_seconds": 30,
    }
    runtime = PlaywrightRuntime(Settings(
        _env_file=None, data_dir=tmp_path, allow_private_urls=True,
        page_timeout_ms=5000, action_timeout_ms=1200,
    ))
    try:
        await runtime.start()
    except Exception as exc:
        pytest.skip(f"Chromium unavailable for production pagination: {exc}")
    try:
        async with runtime.new_session() as browser:
            report = await execute_pagination_scope(
                browser.page, scope, allow_private_urls=True
            )
    finally:
        await runtime.close()

    assert report["verdict"] in {"FAIL", "INCONCLUSIVE", "REJECTED_SCOPE"}
    assert report["verdict"] != "PASS"
    truth = _oracle(pagination_oracle_server, session)
    expected_visits = {
        "skip_middle": [1, 1, 3, 1],
        "repeat_link": [1, 1, 2, 1, 2, 1, 1],
        "premature_stop": [1],
        "stale_middle": [1, 1, 2, 3, 1],
        "empty_middle": [1, 1, 2, 3, 1],
    }
    assert truth["served_pages"] == expected_visits[fault]


@pytest.mark.asyncio
async def test_production_executor_stops_before_exceeding_item_budget(
    pagination_oracle_server, tmp_path
):
    from app.agent.pagination_execution import execute_pagination_scope
    from app.browser.playwright_browser import PlaywrightRuntime
    from app.config import Settings

    session = "production-item-budget"
    entry_url = (
        f"{pagination_oracle_server.url}/paginated-shop?"
        f"{urlencode({'session': session, 'page': 1, 'fault': ''})}"
    )
    scope = {
        "entry_url": entry_url,
        "item_selector": "article[data-item-id]",
        "item_key_attribute": "data-item-id",
        "next_selector": "a[rel='next']",
        "terminal_selector": "#next-disabled",
        "expected_total": 3,
        "max_pages": 5,
        "max_items": 3,
        "time_budget_seconds": 30,
    }
    runtime = PlaywrightRuntime(Settings(
        _env_file=None, data_dir=tmp_path, allow_private_urls=True,
        page_timeout_ms=5000, action_timeout_ms=1200,
    ))
    try:
        await runtime.start()
    except Exception as exc:
        pytest.skip(f"Chromium unavailable for pagination budget test: {exc}")
    try:
        async with runtime.new_session() as browser:
            report = await execute_pagination_scope(
                browser.page, scope, allow_private_urls=True
            )
    finally:
        await runtime.close()

    truth = _oracle(pagination_oracle_server, session)
    assert report["verdict"] == "INCONCLUSIVE"
    assert report["item_count"] == 2
    assert truth["served_pages"] == [1, 1, 2, 1]
    assert any("item budget" in reason.lower() for reason in report["reasons"])
