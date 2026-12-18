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

The integration suite uses bundled local HTML. It exercises the real Playwright
runtime, semantic DOM extraction, browser actions, locator fallback, overlay
detection, catalogue extraction and deterministic verification against live
browser observations. It does not call Gemini or depend on public websites.

The backend CI workflow installs Chromium before running the full test suite,
so these integration tests execute in CI instead of being silently skipped
because the browser binary is absent.

## Layer 3: public-site agent benchmark (manual)

This is the first benchmark that measures the actual Gemini-driven agent on
unfamiliar, independently maintained websites. It is intentionally not part of
CI: navigation, site redesigns, bot protection, network availability and model
responses can change outside the repository.

Run from `backend` with the Gemini API key configured:

```powershell
python -m eval.run --suite public --engine graph --delay 3
```

Run a smaller diagnostic subset:

```powershell
python -m eval.run --suite public --only python_control_flow,fastapi_first_steps
```

Baseline settings:
- Use the graph engine unless explicitly comparing loop and graph.
- Keep vision, response cache and the optional LLM judge off for the first pass.
- Public cases are HTTPS-only, read-only navigation/search tasks and contain no credentials.
- The public suite disables private-network URL access.
- Wait between cases to reduce pressure on Gemini free-tier quotas.
- A failed or blocked public site is recorded as a result; it must not abort the remaining cases.

Each case has a fixed natural-language task and independent final-state checks:
URL, title and visible page content. The agent's own `passed` status is recorded
separately from whether the expected browser state was reached.

### Metrics

- **Task completion rate:** cases where independent URL/title/content checks all pass.
- **Agent-reported completion rate:** cases where TestFlow reports `passed`.
- **False-success rate:** agent reports `passed`, but independent final-state checks fail.
- **False-failure rate:** independent final-state checks pass, but the agent reports incomplete.
- **Action success rate:** successful recorded browser action steps divided by attempted action steps; terminal `done` and `report_bug` decisions are excluded.
- **Latency:** average, p50 and p95 wall-clock duration.
- **Model usage:** Gemini calls, wait time and token totals when available.
- **Memory:** peak cgroup working-set percentage observed at step boundaries and run start/end. It is unavailable outside a finite cgroup and is not a substitute for Render production telemetry.

The runner writes timestamped JSON and a Markdown summary under
`backend/eval/results/`. Do not commit raw public-site benchmark output by
default; it can contain changing page excerpts and is intended for local review.

## Interpretation

A passing unit or fixture test is not evidence of public-site task completion.
Do not claim a Momentic-level reliability target from one run. Repeat the same
suite when comparing code changes, record the commit SHA and environment, and
investigate false successes before optimizing action success or latency.

The existing scripted LangGraph episode harness remains valuable for controlled
failure injection and fixture-owned ground truth. The public suite complements
it; it does not replace it.

## What these layers do not claim

The public suite is a small baseline, not comprehensive coverage of all web
applications. It does not prove authentication, payments, destructive actions,
closed shadow roots, arbitrary canvas controls, or every iframe configuration.
Those capabilities should be prioritized only when benchmark failures or
dedicated safety tests demonstrate the need.
