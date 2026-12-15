"""Server-owned ground truth for deterministic multi-page pagination tests.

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

# This mapping is the oracle's source of truth. It is deliberately separate
# from the HTML rendered to the browser and from any agent-produced evidence.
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

                    cards = []
                    for item in GROUND_TRUTH[page_number]:
                        cards.append(
                            '<article data-item-id="{id}">'
                            '<h2>{title}</h2><p>{price}</p><p>{availability}</p>'
                            '</article>'.format(**item)
                        )
                    previous = (
                        '<a rel="prev" href="/paginated-shop?{query}">Previous</a>'.format(
                            query=urlencode({"session": session, "page": page_number - 1})
                        )
                        if page_number > 1 else ""
                    )
                    next_link = (
                        '<a rel="next" href="/paginated-shop?{query}">Next</a>'.format(
                            query=urlencode({"session": session, "page": page_number + 1})
                        )
                        if page_number < len(GROUND_TRUTH) else
                        '<span id="next-disabled" aria-disabled="true">No next page</span>'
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
    """Real Chromium collects its own ledger; fixture-owned truth scores it."""
    from app.agent.pagination import PASS, verify_pagination_ledger
    from app.agent.pagination_traversal import traverse_next_link_pages
    from app.browser.playwright_browser import PlaywrightRuntime
    from app.config import Settings

    session = "playwright-complete-crawl"
    entry_url = (
        f"{pagination_oracle_server.url}/paginated-shop?"
        + urlencode({"session": session, "page": 1})
    )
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

    verification = verify_pagination_ledger(
        {
            "entry_url": entry_url,
            "max_pages": 5,
            "max_items": 10,
            "expected_total": 6,
        },
        ledger,
        final_observation=bookend,
    )
    truth = _oracle(pagination_oracle_server, session)

    assert verification.verdict == PASS, verification.reasons
    assert verification.item_keys == tuple(truth["inventory_ids"])
    assert [page["ordinal"] for page in ledger] == [1, 2, 3]
    # The final page-one request is the independent first-page bookend.
    assert truth["served_pages"] == [1, 2, 3, 1]
