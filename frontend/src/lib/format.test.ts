import test from "node:test";
import assert from "node:assert/strict";
import { describeStep, formatCount, formatSeconds, isActive, parseServerDate, slug, statusLabel, timeAgo } from "./format.ts";

test("describeStep reads like a sentence and keeps secrets as placeholders", () => {
  assert.equal(describeStep({ action: "click", element_label: "Sign up", value_display: null }), 'Click "Sign up"');
  assert.equal(
    describeStep({ action: "type", element_label: "Password", value_display: "{{password}}" }),
    'Type {{password}} into "Password"',
  );
  assert.equal(describeStep({ action: "done", element_label: "", value_display: null }), "Finish");
});

test("statusLabel separates a site bug from an agent that gave up", () => {
  assert.equal(statusLabel("failed", true), "Bug found");
  assert.equal(statusLabel("failed", false), "Not completed");
  assert.equal(statusLabel("failed"), "Failed");
  assert.equal(statusLabel("needs_approval"), "Needs approval");
});

test("isActive is true only while a run can still change", () => {
  assert.equal(isActive("running"), true);
  assert.equal(isActive("needs_approval"), true);
  assert.equal(isActive("passed"), false);
  assert.equal(isActive(null), false);
});

test("server times without a zone are read as UTC", () => {
  assert.equal(parseServerDate("2026-11-18T06:39:32.788157").toISOString(), "2026-11-18T06:39:32.788Z");
  assert.equal(parseServerDate("2026-11-18T06:39:32+00:00").toISOString(), "2026-11-18T06:39:32.000Z");
});

test("timeAgo", () => {
  const now = Date.parse("2026-11-18T06:40:00Z");
  assert.equal(timeAgo("2026-11-18T06:39:55", now), "just now");
  assert.equal(timeAgo("2026-11-18T06:39:00", now), "1 min ago");
  assert.equal(timeAgo("2026-11-18T04:40:00", now), "2 h ago");
});

test("slug, formatSeconds, formatCount", () => {
  assert.equal(slug("Sign up & check out!"), "sign_up_check_out");
  assert.equal(slug("!!!"), "goal");
  assert.equal(formatSeconds(48.236), "48.2 s");
  assert.equal(formatSeconds(null), "-");
  assert.equal(formatCount(5214), "5.2k");
});


describe("describeStep browser interaction actions", () => {
  it("describes hover and scroll actions", () => {
    expect(describeStep({ action: "hover", element_label: "Products", value_display: null })).toBe('Hover over "Products"');
    expect(describeStep({ action: "scroll", element_label: "", value_display: "down:800" })).toBe("Scroll down:800");
    expect(describeStep({ action: "scroll", element_label: "Footer", value_display: "into_view" })).toBe('Scroll "Footer" into view');
  });
});
