/** Shapes of the data the TestFlow API sends. They mirror the backend's Pydantic models. */

export type RunStatus =
  | "queued"
  | "running"
  | "needs_approval"
  | "passed"
  | "failed"
  | "error"
  | "cancelled";

export interface StepRecord {
  index: number;
  action: string;
  element_ref: number | null;
  element_label: string;
  locator_used: string | null;
  value_display: string | null; // the placeholder ("{{password}}"), never the secret
  reasoning: string;
  healed: boolean;
  status: "ok" | "failed";
  error: string | null;
  url: string;
  screenshot_url: string;
  // added in Week 2, so optional against a Week 1 backend
  element_role?: string;
  issues?: string[];
  llm_ms?: number;
  evidence?: string | null; // done step: page text that proves the goal, verified by the backend
}

export interface BugInfo {
  title: string;
  expected: string;
  actual: string;
}

/** The final result of a run (the data of the run_finished event). */
export interface Outcome {
  status: RunStatus;
  summary: string;
  bug: BugInfo | null;
  steps: number;
  heals: number;
  duration_seconds: number;
  // Week 2 metrics, optional against a Week 1 backend
  llm_calls?: number;
  input_tokens?: number;
  output_tokens?: number;
  llm_seconds?: number;
  est_cost_usd?: number | null;
}

export interface RunSummary {
  id: string;
  url: string;
  goal: string;
  status: RunStatus;
  created_at: string;
  finished_at: string | null;
}

export interface PendingApproval {
  index: number;
  action: string;
  element_label: string;
  reasoning: string;
}

export interface CreateRunBody {
  url: string;
  goal: string;
  credentials?: Record<string, string>;
  max_steps?: number;
}

export interface ScenarioInfo {
  id: string;
  title: string;
  description: string;
  goal: string;
}

/** What the server says about itself: a normal install or the public demo. */
export interface AppConfig {
  demo_mode: boolean;
  replay: boolean; // true when the AI's answers are recordings, not live calls
  scenarios: ScenarioInfo[];
}

export const EVENT_NAMES = [
  "run_started",
  "observation",
  "action",
  "step_result",
  "approval_required",
  "approval_result",
  "run_finished",
] as const;


export interface SavedTest {
  id: string;
  name: string;
  url: string;
  goal: string;
  created_at: string;
}


export interface TestSuite {
  id: string;
  name: string;
  test_ids: string[];
  created_at: string;
}
