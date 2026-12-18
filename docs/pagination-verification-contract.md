# Pagination verification contract (design slice)

## Status

This document and `app.agent.pagination` define the first isolated verification
slice. They do not enable pagination in production, change the LangGraph flow,
or relax the existing first-page catalogue verifier. The traversal writer and
browser integration are intentionally deferred until this contract is reviewed
and tested.

## Safety model

Multi-page inventory is an explicit opt-in task scope. A task that does not
declare a pagination scope continues to use the existing first-page contract.
The LLM cannot infer or enable multi-page mode during verification.

The future traversal component will be the only writer of an append-only
ledger. The planner may request a supported inventory operation, but it will
not choose page URLs, control the traversal loop, or certify completion.

The verifier is pure: it receives a declared scope, the trusted ledger, and a
fresh first-page bookend observation. It does not access the browser, planner,
LLM, or fixture oracle.

## Initial scope schema

The first implementation supports only sequential, single-tab next-link
pagination with a declared entry URL and hard page/item budgets.

Required scope fields:

- `entry_url`: absolute starting URL.
- `max_pages`: positive integer traversal budget.
- `max_items`: positive integer extraction budget.

Optional fields:

- `expected_total`: site-declared item total, when available.
- `require_bookend`: defaults to true; requires the first page's item
  fingerprint to match a fresh observation after traversal.

Each ledger page records:

- `ordinal`: one-based page sequence number.
- `requested_url` and `final_url`: requested and loaded page locations.
- `next_url`: next target observed on this page, or null at the terminal page.
- `item_keys`: ordered stable item identities.
- `fingerprint`: SHA-256 fingerprint of the ordered identity list.
- `settled`: trusted confirmation that the page reached its settled state.
- `terminal_witness`: independent terminal witness on the final page.

Recognized terminal witness kinds are:

- `disabled_next`: the next control was independently observed disabled.
- `page_count`: the site-reported page count equals the number of visited pages.
- `declared_total`: the observed terminal total agrees with the declared item
  total.

A witness is evidence supplied by the site, not proof that the site is honest.
If no independent witness is available, the verifier returns INCONCLUSIVE.

## Verdict semantics

- **PASS**: all ledger, identity, linkage, budget, terminal, and configured
  bookend obligations are supported by evidence.
- **FAIL**: positive contradictory evidence exists, such as a URL-chain gap,
  repeated page URL, duplicate item identity, mismatched fingerprint, budget
  breach, total mismatch, or first-page drift.
- **INCONCLUSIVE**: the evidence needed to establish completeness is absent or
  incomplete, such as a missing terminal witness, unstable page, missing item
  identity, or missing required bookend observation.

Only PASS satisfies a complete-inventory task. INCONCLUSIVE must never be
rendered as a successful completion.

## Important limitations

A page fingerprint changing does not prove that the correct next page loaded.
Correct page linkage is established by comparing the observed next target on
page N with the requested URL for page N+1. Fingerprints support stale-state and
integrity checks; they are not a substitute for linkage or terminal evidence.

The first-page bookend detects some inventory drift, but it cannot guarantee a
snapshot-consistent crawl. A site can mutate and later return to the same first
page. Stronger snapshot guarantees require site-provided versioning or another
independent consistency witness.

The ledger verifier checks collection completeness and stable identity. A
separate schema-driven verifier must continue to validate required per-item
fields such as title, price, and availability.

## Delivery sequence

1. **Contract and pure verifier** (this PR): document the scope and verdict
   model; add table-driven tests for clean traversal, skipped linkage,
   duplicates, loops, terminal evidence, stale observations, bookend drift,
   totals, and budgets.
2. **Fixture oracle**: add server-owned page inventory, served-page request log,
   and ground-truth comparison. The oracle must not read the agent ledger.
3. **Traversal component**: implement bounded next-link traversal behind an
   explicit opt-in scope, reusing safe browser execution primitives.
4. **Graph integration and report derivation**: gate completion on the verifier
   and derive the reported inventory from verified ledger records, never from
   free-form LLM text.
5. **Fault-injected episodes**: add clean, skipped-page, wraparound, and
   premature-stop episodes first; then expand to stale renders, dishonest
   totals, disabled-looking controls, empty pages, and mid-crawl mutation.

The CI safety gate is zero false PASSes against fixture-owned ground truth.
False FAILs and INCONCLUSIVE outcomes are measured separately; they must not
be hidden by collapsing the three verdicts into a boolean.
