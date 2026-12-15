# TestFlow reliability evaluation

## Current layer: deterministic verifier benchmark

Run from the `backend` directory:

```powershell
python -m pytest -q -s tests/test_verifier_benchmark.py
```

The benchmark uses synthetic, known-ground-truth observations and invokes the
same deterministic verification functions used by the agent. It currently
covers:

- Catalogue inventories: completeness, exact titles, clipped visible titles
  with full DOM metadata, prices, availability, and missing card evidence.
- Read-only form inventories: omitted controls and incorrect input types.
- Product reports: required fields and page-grounded title, price, availability,
  and URL.
- Generic completion evidence: invented evidence and evidence already present
  before a state-changing task.

The output reports a confusion matrix:

- **TP**: a valid report was accepted.
- **TN**: an invalid report was rejected.
- **FP**: an invalid report was accepted (false PASS).
- **FN**: a valid report was rejected (false FAIL).

The CI test requires zero false PASS and zero false FAIL across the current
known-case set. Add a positive and a negative case whenever a verifier changes.
A new negative case should represent a plausible incorrect report, not merely
an empty or malformed string.

## What this benchmark does not claim

This is the first evaluation layer, not an end-to-end browser-agent score. It
does not measure Gemini planning quality, Playwright interaction success,
recovery behavior, timing, or reliability on unfamiliar websites. Its cases
are deterministic and do not consume LLM quota.

## Next evaluation layer

The next step is a local Playwright fixture suite with controlled HTML pages and
known outcomes. It should exercise the real DOM extraction and browser action
pipeline without depending on public websites or Gemini. Seeded conditions
should include DOM replacement (stale references), delayed content, overlays,
missing catalogue records, and incorrect cart/form states.

Only after that layer is stable should we add a small, manually triggered set
of public-site smoke scenarios. Public-site results should be tracked separately
from deterministic CI because network changes, site redesigns, rate limits, and
LLM availability can make them flaky.
