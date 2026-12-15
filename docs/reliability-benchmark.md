# TestFlow reliability evaluation

## Layer 1: deterministic verifier benchmark

Run from the `backend` directory:

```powershell
python -m pytest -q -s tests/test_verifier_benchmark.py
```

This offline benchmark uses synthetic, known-ground-truth observations and
invokes the deterministic verification functions used by the agent. It covers
catalogue completeness and fields, read-only form inventories, product reports,
and generic completion evidence. It reports TP/TN/FP/FN; CI requires zero
false PASS and false FAIL across the known-case set.

## Layer 2: local Playwright fixture integration

Run from `backend` after installing Chromium:

```powershell
python -m playwright install chromium
python -m pytest -q -m integration tests/integration
```

The integration suite uses only bundled local HTML. It exercises the real
Playwright runtime, semantic DOM extraction, browser actions, locator fallback,
overlay detection, catalogue-card extraction, and the deterministic catalogue
verifier against the same live browser observation. It includes both a valid
catalogue and a deliberately incomplete DOM state. It does not call Gemini or
depend on public websites.

The backend CI workflow installs Chromium before running the full test suite,
so these integration tests execute in CI instead of being silently skipped
because the browser binary is absent. Local runs still skip the integration
fixture if Chromium is unavailable.

## What these layers do not claim

These tests do not measure Gemini planning quality, full agent-loop success,
recovery decisions made by the LLM, timing under production load, or reliability
on unfamiliar websites. They establish deterministic evidence about the
browser adapter and verifier boundary.

## Next evaluation layer

After this browser/verifier layer is stable, add an agent-loop evaluation
harness with a scripted planner and known goals. It should test whether the
agent observes, chooses actions, handles failures, and stops only when
independent verification supports completion. Keep a small, manually triggered
set of public-site smoke scenarios separate from deterministic CI because
network changes, redesigns, rate limits, and model availability make them
flaky.
