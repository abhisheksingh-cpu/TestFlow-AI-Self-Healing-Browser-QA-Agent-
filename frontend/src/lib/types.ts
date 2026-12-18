/** Shapes of the data the TestFlow API sends. They mirror the backend's Pydantic models. */

export type RunStatus = "queued" | "running" | "needs_approval" | "needs_credentials" | "passed" | "failed" | "inconclusive" | "error" | "cancelled" | (string & {});
export interface StepRecord {
  index: number; action: string; element_ref: number | null; element_label: string;
  locator_used: string | null; value_display: string | null; reasoning: string;
  healed: boolean; status: "ok" | "failed" | "inconclusive"; error: string | null; url: string;
  screenshot_url: string; element_role?: string; issues?: string[]; llm_ms?: number;
  evidence?: string | null;
  command?: string;
  target_details?: { tag?: string | null; role?: string | null; accessible_name?: string | null; id_or_locator?: string | null; bounding_box?: { x: number; y: number; width: number; height: number } | null; options?: string[]; state?: Record<string, boolean | string | null>; context?: string };
  execution_ms?: number;
}
export interface BugInfo { title: string; expected: string; actual: string; }
export interface RequirementResult { requirement_id: string; requirement: string; verdict: "supported" | "contradicted" | "undetermined"; reason_code?: string | null; evidence_refs?: string[]; explanation?: string; }
export interface Outcome {
  status: RunStatus; summary: string; bug: BugInfo | null; steps: number; heals: number;
  duration_seconds: number; llm_calls?: number; input_tokens?: number; output_tokens?: number;
  llm_seconds?: number; est_cost_usd?: number | null;
  reason_code?: string | null; verdict_version?: number | null; requirement_results?: RequirementResult[];
}
export interface RunSummary {
  id: string; url: string; goal: string; status: RunStatus; created_at: string;
  finished_at: string | null; summary?: string | null; duration_seconds?: number | null;
  reason_code?: string | null; verdict_version?: number | null; requirement_results?: RequirementResult[];
}
export interface PendingApproval { index: number; action: string; element_label: string; reasoning: string; }
export interface AccessRequest { title: string; url: string; fields: Array<{ name: string; label: string; type: string }>; }
export interface CreateRunBody { url: string; goal: string; credentials?: Record<string, string>; max_steps?: number; }
export interface ScenarioInfo { id: string; title: string; description: string; goal: string; }
export interface AppConfig { demo_mode: boolean; replay: boolean; scenarios: ScenarioInfo[]; }
export const EVENT_NAMES = ["run_started", "observation", "action", "step_result", "approval_required", "approval_result", "access_required", "access_resolved", "run_finished"] as const;
export interface SavedTest { id: string; name: string; url: string; goal: string; folder?: string; tags?: string[]; description?: string | null; created_at: string; }
export interface ExplorationProposal { title: string; objective: string; steps: string[]; acceptance_criteria: string[]; risks: string[]; saved_test_id?: string; }
export interface ExplorationSummary { id: string; run_id: string; url: string; status: RunStatus; proposal_count: number; created_at: string; }
export interface ExplorationDetail { id: string; run_id: string; url: string; status: RunStatus; summary: string | null; goal: string; steps: StepRecord[]; proposals: ExplorationProposal[]; created_at: string; }
export interface TestSuite { id: string; name: string; test_ids: string[]; created_at: string; }
export interface TestSchedule {
  id: string; suite_id: string; suite_name: string; name: string;
  frequency: "daily" | "weekly"; time_utc: string; weekday: number | null;
  enabled: boolean; next_run_at: string; last_run_at: string | null;
  last_execution_id: string | null; created_at: string;
}
export type SuiteExecutionStatus = "queued" | "running" | "passed" | "failed" | "inconclusive" | "error" | "cancelled" | (string & {});
export interface SuiteExecutionResult { test_id: string; test_name: string; run_id: string | null; status: RunStatus; summary: string | null; }
export interface SuiteExecution {
  id: string; suite_id: string; suite_name: string; status: SuiteExecutionStatus;
  results: SuiteExecutionResult[]; summary: string | null; created_at: string; finished_at: string | null;
}

export interface AssistantChatRequest {
  message: string;
  url?: string;
  goal?: string;
  run_id?: string;
  history?: Array<{ role: "user" | "assistant"; content: string }>;
}
export interface AssistantChatResponse { reply: string; context: string; }
export interface AssistantTestPlan {
  title: string;
  objective: string;
  steps: string[];
  acceptance_criteria: string[];
  risks: string[];
}

export interface WorkflowEvent {
  kind: "navigate" | "click" | "submit";
  url: string;
  label: string;
  role: string;
  timestamp?: string | null;
}
export interface LearnedWorkflow {
  id: string;
  name: string;
  origin: string;
  events: WorkflowEvent[];
  created_at: string;
}

export interface QualityTestSignal {
  key: string;
  url: string;
  goal: string;
  total_runs: number;
  completed_runs: number;
  passed: number;
  failed: number;
  errors: number;
  inconclusive: number;
  error_rate: number | null;
  inconclusive_rate: number | null;
  pass_rate: number | null;
  flaky: boolean;
  latest_status: RunStatus;
  latest_at: string;
  statuses: RunStatus[];
  reproduction_source_run_id?: string | null;
}
export interface ReproductionHistoryItem { id: string; source_run_id: string; reproduction_run_id: string; status: RunStatus; verdict: "pending" | "reproduced" | "not_reproduced" | "inconclusive"; reason_code: string | null; summary: string | null; created_at: string; finished_at: string | null; }
export interface QualityInsights {
  analyzed_runs: number;
  completed_runs: number;
  flaky_tests: number;
  repeated_tests: number;
  recent_failures: Array<{ id: string; url: string; goal: string; status: RunStatus; summary: string | null; created_at: string }>;
  tests: QualityTestSignal[];
  note: string;
}

export interface VisualCompareResult { match: boolean; reason: string; changed_percent: number; threshold_percent?: number; width?: number; height?: number; }

export interface VerificationRequirement {
  requirement_id: string;
  source_text: string;
  display_text: string;
  kind: string;
  origin: string;
  support: "supported" | "unsupported";
  unsupported_reason?: string | null;
  check?: {
    verifier_id: string;
    verifier_version: string;
    parameters_json: string;
    expected_json?: string | null;
  } | null;
}
export interface VerificationContract {
  contract_id: string;
  version: number;
  schema_version: number;
  verbatim_goal: string;
  scope: {
    target_origin?: string | null;
    start_url?: string | null;
    environment?: string | null;
    account_role?: string | null;
  };
  requirements: VerificationRequirement[];
  verifier_registry_version: string;
  confirmed_by?: string | null;
  confirmed_at?: string | null;
  contract_sha256?: string | null;
}
export interface ContractDraftResponse {
  status: "draft" | "confirmed" | "superseded" | "unavailable";
  draft_id: string | null;
  supersedes_draft_id?: string | null;
  superseded_by_draft_id?: string | null;
  draft: VerificationContract | null;
  error_code?: string | null;
}
