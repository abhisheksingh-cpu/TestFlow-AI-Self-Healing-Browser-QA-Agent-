# Pagination fixture oracle

The pagination oracle is a test-only HTTP fixture. It owns a fixed three-page
inventory and records every page served for each test session.

## Separation of truth and agent evidence

The ground-truth page map and item IDs are defined in
`tests/integration/test_pagination_oracle.py`, independently of the rendered
HTML fixture. The fixture server records requested page numbers when it serves
`/paginated-shop`. The test-only `/oracle/pagination` endpoint exposes the
ground-truth item IDs, page map, page count, and server-owned request log.

The oracle endpoint does not accept or read a traversal ledger, browser
observation, planner output, or LLM report. A future traversal test must compare
its own collected evidence against this endpoint, never use the endpoint to
populate the ledger.

## Fixture

`demo-site/fixtures/paginated-oracle-shop.html` is a small HTML template with
numbered page indicators, stable item IDs, and explicit previous/next links.
The server fills each page from the independent Python ground-truth mapping.
The fixture contains six items across three pages.

## Tests

From `backend/`:

```powershell
python -m pytest -q tests/integration/test_pagination_oracle.py
```

The tests establish that:
- a complete visit records pages 1, 2, and 3;
- skipping page 2 is visible in the server-owned request log;
- one session cannot see another session's request log.

This is the oracle foundation only. It does not implement browser traversal,
change the agent graph, or alter the production first-page verifier.
