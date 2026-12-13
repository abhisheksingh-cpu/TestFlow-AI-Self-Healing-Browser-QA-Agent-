/** Turns the stream of server events into one state object. Pure functions: easy to test.
 *
 * Events are replayed from the start whenever the page reconnects, so every update here must be
 * safe to apply twice (steps are stored by index, not appended).
 */
import type { Outcome, PendingApproval, RunStatus, StepRecord } from "./types";

export type Connection = "idle" | "connecting" | "live" | "reconnecting" | "closed";

export interface LiveCursorPosition {
  x: number;
  y: number;
  viewport_width: number;
  viewport_height: number;
  kind: string;
}

export interface LiveStep {
  index: number;
  screenshotUrl: string;
  title: string;
  cursor: LiveCursorPosition | null;
  action: { action: string; element_label: string; value: string | null; reasoning: string } | null;
}

export interface RunState {
  runId: string | null;
  status: RunStatus | null;
  url: string;
  goal: string;
  steps: StepRecord[];
  live: LiveStep | null; // the step being worked on right now
  approval: PendingApproval | null;
  outcome: Outcome | null;
  connection: Connection;
}

export const initialRunState: RunState = {
  runId: null,
  status: null,
  url: "",
  goal: "",
  steps: [],
  live: null,
  approval: null,
  outcome: null,
  connection: "idle",
};

export type RunAction =
  | { type: "reset"; runId: string | null }
  | { type: "connection"; value: Connection }
  | { type: "event"; name: string; data: Record<string, unknown> };

export function applyEvent(state: RunState, name: string, data: Record<string, unknown>): RunState {
  switch (name) {
    case "run_started":
      return {
        ...state,
        status: "running",
        url: String(data.url ?? state.url),
        goal: String(data.goal ?? state.goal),
      };
    case "observation":
      return {
        ...state,
        live: {
          index: Number(data.index),
          screenshotUrl: String(data.screenshot_url ?? ""),
          title: String(data.title ?? ""),
          cursor: null,
          action: null,
        },
      };
    case "action":
      if (!state.live) return state;
      return {
        ...state,
        live: {
          ...state.live,
          cursor: data.cursor_position && typeof data.cursor_position === "object" ? data.cursor_position as LiveCursorPosition : null,
          action: {
            action: String(data.action ?? ""),
            element_label: String(data.element_label ?? ""),
            value: data.value === null || data.value === undefined ? null : String(data.value),
            reasoning: String(data.reasoning ?? ""),
          },
        },
      };
    case "step_result": {
      const step = data as unknown as StepRecord;
      const steps = [...state.steps.filter((s) => s.index !== step.index), step].sort(
        (a, b) => a.index - b.index,
      );
      return { ...state, steps, live: null };
    }
    case "approval_required":
      return { ...state, status: "needs_approval", approval: data as unknown as PendingApproval };
    case "approval_result":
      return { ...state, status: "running", approval: null };
    case "run_finished": {
      const outcome = data as unknown as Outcome;
      return { ...state, status: outcome.status, outcome, live: null, approval: null };
    }
    default:
      return state;
  }
}

export function runReducer(state: RunState, action: RunAction): RunState {
  switch (action.type) {
    case "reset":
      return {
        ...initialRunState,
        runId: action.runId,
        status: action.runId ? "queued" : null,
        connection: action.runId ? "connecting" : "idle",
      };
    case "connection":
      return { ...state, connection: action.value };
    case "event":
      return applyEvent(state, action.name, action.data);
  }
}
