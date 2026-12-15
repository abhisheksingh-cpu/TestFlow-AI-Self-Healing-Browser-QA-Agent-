# Production pagination scope contract (v1)

This document defines the first production-facing pagination boundary. It does not enable traversal by itself; graph execution and report integration are a follow-up change.

## Authority order

1. The user supplies the complete pagination scope.
2. Deterministic preflight accepts or rejects that exact scope; it never edits or discovers selectors.
3. The accepted scope and preflight evidence are frozen and hashed.
4. A deterministic traversal consumes only the frozen scope.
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

Preflight runs on a fresh isolated browser page after the caller has applied the normal server-side URL/SSRF guard. It rejects:

- non-HTTP(S), credential-bearing, or cross-origin URLs/redirects;
- selectors that do not match the declared first-page shape;
- missing, empty, or duplicate first-page identities;
- more than one next-link match;
- a next control that is not an anchor with an href;
- cross-origin next targets;
- a first-page inventory larger than the declared total;
- a terminal first page whose inventory does not equal the declared total.

Browser/navigation failures are inconclusive harness failures, not evidence that the site is defective.

The frozen record contains the normalized scope, scope hash/source, first-page URL/status/time, first-page identity list and count, next-link resolution, browser user agent/locale/viewport, and contract/verifier versions.

## Completeness semantics

A PASS means complete **against the user-declared scope and expected_total anchor**, not universal completeness. A count anchor cannot prove that the user selected the correct item selector. A matching first-page bookend detects observed drift but is not a transactional snapshot guarantee.

The first production slice supports only same-origin HTTP(S) next-link pagination. It does not support infinite scroll, load-more buttons, numbered-only navigation, cursor/API pagination, authentication, iframes, shadow DOM, cross-origin pagination, bot-protected sites, or mutable/personalized feeds.

## Rollout

The `pagination_enabled` server flag defaults to false. Until the deterministic graph branch is shipped, requests carrying a pagination scope fail closed even if the flag is manually enabled. Ordinary runs without a scope retain their existing route.
