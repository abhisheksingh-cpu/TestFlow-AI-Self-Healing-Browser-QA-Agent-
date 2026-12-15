# Pagination adversarial validation

This slice adds negative-case coverage for the pure pagination ledger verifier.
It does not integrate pagination into the production graph or change live task
behavior.

## Required safety behavior

| Fault | Expected result |
|---|---|
| Skipped middle page / broken next-link chain | FAIL |
| Repeated page URL or next-link loop | FAIL |
| Premature stop despite a terminal-control claim | FAIL when the declared inventory is incomplete |
| Stale page content producing duplicate identities | FAIL |
| Empty middle page against a declared inventory total | FAIL |
| Page budget exhausted before a terminal witness | Never PASS |
| Missing terminal witness | INCONCLUSIVE |
| First-page bookend drift | FAIL |
| Unsettled or unidentified items | INCONCLUSIVE |
| Tampered fingerprint or duplicate identities within a page | FAIL |

## Independence and limits

The verifier tests use synthetic browser-evidence ledgers and do not treat
fixture ground truth as agent evidence. The independent HTTP fixture oracle
continues to own the server-side inventory and request log in the integration
suite. These tests establish verifier behavior for hostile evidence; they do
not yet establish that the Playwright traversal discovers every real-world
pagination control or that a site-provided terminal witness is truthful.

Production graph integration remains deferred until browser-level fault
injection demonstrates that incomplete traversals cannot be reported as PASS.
