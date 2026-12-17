/** Small pure helpers for turning API data into readable text. */
import type { RunStatus, StepRecord } from "./types";

export function describeStep(step: Pick<StepRecord, "action" | "element_label" | "value_display">): string {
  const target = step.element_label ? `"${step.element_label}"` : "the page";
  switch (step.action) {
    case "type":
      return `Type ${step.value_display ?? ""} into ${target}`;
    case "click":
      return `Click ${target}`;
    case "hover":
      return `Hover over ${target}`;
    case "scroll":
      return step.value_display === "into_view" ? `Scroll ${target} into view` : `Scroll ${step.value_display ?? "the page"}`;
    case "press_key":
      return `Press ${step.value_display ?? "a key"}`;
    case "navigate":
      return `Go to ${step.value_display ?? "a page"}`;
    case "done":
      return "Finish";
    case "report_bug":
      return "Report a bug";
    default:
      return step.action;
  }
}

/** hasBug: true = a bug was reported, false = none, undefined = not known (list views). */
export function statusLabel(status: RunStatus, hasBug?: boolean): string {
  switch (status) {
    case "passed":
      return "Passed";
    case "failed":
      if (hasBug === true) return "Bug found";
      if (hasBug === false) return "Not completed";
      return "Failed";
    case "inconclusive":
      return "Couldn’t verify";
    case "error":
      return "Error";
    case "cancelled":
      return "Cancelled";
    case "needs_approval":
      return "Needs approval";
    case "needs_credentials":
      return "Access required";
    case "running":
      return "Running";
    default:
      return status === "queued" ? "Queued" : "Unknown status";
  }
}

export function isActive(status: RunStatus | null): boolean {
  return status === "queued" || status === "running" || status === "needs_approval" || status === "needs_credentials";
}

/** The API sends UTC times without a zone marker ("2026-11-18T06:39:32"). Treat them as UTC. */
export function parseServerDate(value: string): Date {
  const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(value);
  return new Date(hasZone ? value : `${value}Z`);
}

export function timeAgo(value: string, now: number = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - parseServerDate(value).getTime()) / 1000));
  if (seconds < 10) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

export function slug(text: string, limit = 40): string {
  const cleaned = text.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return cleaned.slice(0, limit) || "goal";
}

export function formatSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined) return "-";
  return value >= 100 ? `${Math.round(value)} s` : `${value.toFixed(1)} s`;
}

export function formatCount(value: number): string {
  return value >= 1000 ? `${(value / 1000).toFixed(1)}k` : String(value);
}
