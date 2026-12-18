# Production pagination scope contract (v1)

This document defines the first production-facing pagination boundary and its deterministic run-manager execution path.

## Authority order

1. The user supplies the complete pagination scope.
2. Deterministic preflight accepts or rejects that exact scope; it never edits or discovers selectors.
3. The accepted scope and preflight evidence are frozen and hashed.
4. A deterministic traversal consumes only the frozen scope in the same isolated Playwright session.
5. The pure pagination verifier decides PASS, FAIL, or INCONCLUSIVE.
6. Report prose may explain the structured result but cannot override it.

The LLM does not author selectors, identity rules, budgets, URLs, traversal actions, or verdicts.

## Request scope

A direct run may include an optional `pagination_scope` with:

- `entry_url`: must match the run URL.
- `item_selector`: CSS selector for item containers.
- `item_key_attribute`: stable, non-empty identity attribute on every item.
- `next_selector`: CSS selector for the next-page anchor (default `a[rel='next']`).
- `terminal_selector`: CSS selector for the disabled terminal control.
- `expected_total`: user-declared completeness anchor; required in v1.
- `max_pages`, `max_items`, `time_budget_seconds`: hard traversal budgets.

Only plain CSS selectors are accepted. XPath, Playwright selector extensions, JavaScript, load-more controls, and inferred selectors are unsupported.

## Preflight contract

Preflight runs in a fresh isolated Playwright session after the entry URL passes the normal server-side URL/SSRF guard. A navigation route guard also blocks cross-origin redirects and revalidates every document navigation. It rejects:

- non-HTTP(S), credential-bearing, or cross-origin URLs/redirects;
- selectors that do not match the declared first-page shape;
- missing, empty, or duplicate first-page identities;
- more than one next-link match;
- a next control that is not an anchor with an href;
- cross-origin next targets;
- a first-page inventory larger than the declared total;
- a terminal first page whose inventory does not equal the declared total.

Browser/navigation failures are inconclusive harness failures, not evidence that the site is defective.

The frozen record contains the normalized scope, scope hash/source, first-page URL/status/time, first-page identity list and count, next-link resolution, browser user agent/locale/viewport, and contract/verifier versions. The declared wall-clock budget covers preflight, traversal, and the first-page bookend.

## Completeness semantics

A PASS means complete **against the user-declared scope and expected_total anchor**, not universal completeness. A count anchor cannot prove that the user selected the correct item selector. A matching first-page bookend detects observed drift but is not a transactional snapshot guarantee. If the first-page fingerprint changes, the verifier returns INCONCLUSIVE with `DATASET_MUTATED`; it does not misclassify concurrent data changes as a site failure.

The first production slice supports only same-origin HTTP(S) next-link pagination. It does not support infinite scroll, load-more buttons, numbered-only navigation, cursor/API pagination, authentication, iframes, shadow DOM, cross-origin pagination, bot-protected sites, or mutable/personalized feeds.

## Execution and reporting

Requests carrying a scope use a deterministic, LLM-free path. The run outcome preserves the pagination verdict separately from the generic run status: only PASS maps to `passed`; FAIL maps to `failed`; INCONCLUSIVE and REJECTED_SCOPE map to `error`. The run detail and Markdown report include the scope hash, page evidence, and verifier reasons. The evidence bundle contains `pagination-inventory.json`, keyed by the frozen scope hash. The v1 inventory artifact records stable item identities and page provenance; arbitrary per-item field extraction (for example title, price, or availability) is not part of this slice.

Every discovered next target is checked for same-origin HTTP(S) navigation and revalidated with the server URL/SSRF policy before navigation. Cross-origin redirects are intercepted and rejected. The ordinary agent path and first-page catalogue verifier remain unchanged.

## Rollout

The `pagination_enabled` server flag defaults to false. Enable `PAGINATION_ENABLED=true` only after this PR is merged and deployed. Ordinary runs without a scope retain their existing route.
