import test from "node:test";
import assert from "node:assert/strict";
import { applyEvent, initialRunState, runReducer } from "./runState.ts";

const step = (index: number, extra: Record<string, unknown> = {}) => ({
  index, action: "click", element_ref: 1, element_label: "Go", locator_used: "#go", value_display: null,
  reasoning: "because", healed: false, status: "ok", error: null, url: "http://x", screenshot_url: "/s", ...extra,
});

test("reset starts a queued, connecting run", () => {
  const state = runReducer(initialRunState, { type: "reset", runId: "abc" });
  assert.deepEqual([state.runId, state.status, state.connection], ["abc", "queued", "connecting"]);
  assert.equal(runReducer(state, { type: "reset", runId: null }).status, null);
});

test("a normal step flows observation -> action -> step_result", () => {
  let s = runReducer(initialRunState, { type: "reset", runId: "r" });
  s = applyEvent(s, "run_started", { url: "http://x", goal: "Sign up" });
  assert.equal(s.status, "running");
  s = applyEvent(s, "observation", { index: 1, screenshot_url: "/shot/1", title: "Shop" });
  assert.equal(s.live?.index, 1);
  assert.equal(s.live?.action, null);
  s = applyEvent(s, "action", { action: "click", element_label: "Go", value: null, reasoning: "go" });
  assert.equal(s.live?.action?.element_label, "Go");
  s = applyEvent(s, "step_result", step(1));
  assert.equal(s.steps.length, 1);
  assert.equal(s.live, null);
});

test("replaying the same events twice gives the same steps (reconnect is safe)", () => {
  let s = runReducer(initialRunState, { type: "reset", runId: "r" });
  for (let round = 0; round < 2; round++) {
    s = applyEvent(s, "step_result", step(2));
    s = applyEvent(s, "step_result", step(1));
  }
  assert.deepEqual(s.steps.map((x) => x.index), [1, 2]);
});

test("approval pauses and resumes the run", () => {
  let s = applyEvent(initialRunState, "approval_required", { index: 5, action: "click", element_label: "Place order", reasoning: "r" });
  assert.equal(s.status, "needs_approval");
  assert.equal(s.approval?.element_label, "Place order");
  s = applyEvent(s, "approval_result", { index: 5, approved: true });
  assert.deepEqual([s.status, s.approval], ["running", null]);
});

test("run_finished stores the outcome and clears live state", () => {
  let s = applyEvent(initialRunState, "observation", { index: 3, screenshot_url: "/s", title: "t" });
  s = applyEvent(s, "run_finished", { status: "passed", summary: "ok", bug: null, steps: 3, heals: 1, duration_seconds: 12 });
  assert.equal(s.status, "passed");
  assert.equal(s.outcome?.heals, 1);
  assert.equal(s.live, null);
});

test("unknown events and an action without an observation are ignored", () => {
  assert.equal(applyEvent(initialRunState, "something_new", {}), initialRunState);
  assert.equal(applyEvent(initialRunState, "action", { action: "click" }), initialRunState);
});

test("access-required event pauses the run without retaining credential values", () => {
  let s = applyEvent(initialRunState, "access_required", {
    title: "Sign in to continue",
    url: "https://example.com/login",
    fields: [{ name: "email", label: "Email", type: "text" }, { name: "password", label: "Password", type: "password" }],
  });
  assert.equal(s.status, "needs_credentials");
  assert.equal(s.accessRequest?.url, "https://example.com/login");
  s = applyEvent(s, "access_resolved", { field_names: ["email", "password"] });
  assert.equal(s.status, "running");
  assert.equal(s.accessRequest, null);
});
