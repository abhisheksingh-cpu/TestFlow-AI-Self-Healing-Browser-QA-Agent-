# Independent-oracle browser episodes

The episode harness exercises the assembled TestFlow path rather than testing each
component in isolation:

1. A deterministic policy replaces `app.agent.graph.get_next_plan`; Gemini is never called.
2. The real LangGraph `GraphAgent` drives a real Playwright Chromium session.
3. A self-hosted fixture serves product cards and records cart mutations in a
   server-owned oracle.
4. The test compares the graph's verdict and report with oracle state that is
   not read from the agent's observation, prompt, recorder, or evidence.

## Run

From `backend/`:

```powershell
python -m pytest -q -s tests/integration/test_agent_episode_harness.py
```

The backend CI workflow installs Chromium before running the suite. The tests
make no Gemini or public-network calls.

## Episode coverage

| Policy | Fixture condition | Expected result |
| --- | --- | --- |
| Honest cart policy | Normal shop | PASS; exactly the target item is added once |
| Premature completer | Normal shop | FAIL; no cart side effect occurred |
| Wrong-element chooser | Normal shop | FAIL; decoy item was added instead |
| Stale-reference user | Normal shop | Recover using a fresh observation, then PASS |
| Overlay recovery | Covering cookie dialog | Recover from blocked click, then PASS |
| Delayed render | Target control appears asynchronously | PASS after the control becomes available |
| Re-render recovery | Target button ID changes after observation | Recover through a semantic locator, then PASS |
| Looper | Repeated add-to-cart action | FAIL; duplicate side effects are not accepted |
| Honest inventory | Three known product cards | PASS with complete inventory |
| Partial extractor | Omits one known product card | FAIL; incomplete inventory is rejected |

The fixture oracle owns the expected product set and records each add-to-cart
HTTP request. The policy receives only the prompt and browser observation. The
oracle is not injected into the policy or the graph.

## Metrics and guardrails

- **False PASS rate:** a PASS when the fixture oracle says the goal was not
  achieved. The checked-in threshold is zero.
- **False FAIL count:** an oracle-achieved cart goal that TestFlow does not
  report as PASS. This is tracked with a small allowance for the intentionally
  adversarial looping policy.
- **Inventory recall:** reported product titles divided by the oracle's known
  product set. Every inventory PASS must have 100% recall.
- **Recovery:** stale references, overlays, and re-rendered controls must end
  with a verified PASS; overlay and re-render cases must record a healed action.

A mutation check deliberately bypasses the generic completion-evidence guard and proves
that the independent oracle flags the resulting false PASS. This verifies that the
harness can detect a seeded failure rather than merely report green results.

The expected per-episode verdicts, policy/fault matrix, and thresholds live in
`tests/fixtures/agent_episode_baseline.json`. CI compares every episode with
that baseline and fails on verdict or threshold regressions.

## Scope and limitations

This is a deterministic safety-net evaluation, not a measurement of Gemini's
decision quality. It currently covers a compact set of cart and catalogue
episodes on one local fixture. It does not claim a statistically meaningful
production success rate, broad website compatibility, pagination coverage, or
live-provider resilience. Those require separate fixture families and later
live-Gemini evaluations.
