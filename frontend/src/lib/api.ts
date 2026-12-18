/** Every call to the TestFlow API lives here, so components never build URLs or parse errors. */
import type {
  AppConfig,
  CreateRunBody,
  RunSummary,
  SavedTest,
  SuiteExecution,
  TestSuite,
  TestSchedule,
  AssistantChatRequest,
  AssistantChatResponse,
  AssistantTestPlan,
  LearnedWorkflow,
  QualityInsights,
  ContractDraftResponse,
  ReproductionHistoryItem,
  ExplorationSummary,
  ExplorationDetail,
} from "./types";

export function resolveApiUrl(raw: string | undefined): string {
  if (raw === undefined) return "http://localhost:8000";
  if (raw === "" || raw === "same-origin") return "";
  return raw.replace(/\/$/, "");
}
export const API_URL = resolveApiUrl(process.env.NEXT_PUBLIC_API_URL);
export function getApiKey(): string {
  if (typeof window === "undefined") return "";
  return sessionStorage.getItem("testflow_api_key") ?? "";
}
export function setApiKey(key: string): void {
  if (typeof window !== "undefined") sessionStorage.setItem("testflow_api_key", key);
}
export function clearApiKey(): void {
  if (typeof window !== "undefined") sessionStorage.removeItem("testflow_api_key");
}
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) { super(message); this.status = status; }
}
async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d: { msg?: string; loc?: unknown[] }) =>
      `${(d.loc ?? []).slice(1).join(".")}: ${d.msg ?? "invalid"}`).join("; ");
  } catch { /* the body was not JSON */ }
  return `Request failed (${res.status})`;
}
async function send(path: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers);
  const key = getApiKey();
  if (key && path !== "/api/config") headers.set("X-API-Key", key);
  let res: Response;
  try { res = await fetch(`${API_URL}${path}`, { ...init, headers, credentials: "include" }); }
  catch {
    const page = typeof window !== "undefined" ? window.location.origin : "this page";
    const where = API_URL || "this site";
    throw new ApiError(`Cannot reach the TestFlow API at ${where}. Check that the server is running (open ${API_URL}/health) and that the backend's CORS_ORIGINS includes ${page}.`, 0);
  }
  if (!res.ok) throw new ApiError(await readError(res), res.status);
  return res;
}
async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await send(path, init)).json()) as T;
}
const jsonPost = (body: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
export const createRun = (body: CreateRunBody) => requestJson<{ run_id: string; status: string }>("/api/runs", jsonPost(body));
export const createContractDraft = (body: { url: string; goal: string }) => requestJson<ContractDraftResponse>("/api/verification/contract-draft", jsonPost(body));
export const confirmContractDraft = (draftId: string) => requestJson<ContractDraftResponse>(`/api/verification/contract-drafts/${encodeURIComponent(draftId)}/confirm`, { method: "POST" });
export const createQueuedRun = (body: { draft_id: string; contract_sha256: string; max_steps: number }, idempotencyKey: string) => requestJson<{ run_id: string; status: string }>("/api/runs/queued", { ...jsonPost(body), headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey } });
export const fetchConfig = () => requestJson<AppConfig>("/api/config");
export const fetchAccountPreferences = () => requestJson<{ profile: { firstName?: string; lastName?: string }; preferences: { toggles?: Record<string, boolean>; selects?: Record<string, string> } }>("/api/auth/preferences");
export const saveAccountPreferences = (body: { profile: { firstName: string; lastName: string }; preferences: { toggles: Record<string, boolean>; selects: Record<string, string> } }) => requestJson<{ saved: boolean }>("/api/auth/preferences", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const createScenarioRun = (scenario: string) => requestJson<{ run_id: string; status: string }>("/api/runs", jsonPost({ scenario }));
export const listRuns = () => requestJson<RunSummary[]>("/api/runs");
export const clearFailedRuns = () => requestJson<{ deleted: number }>("/api/runs/failed", { method: "DELETE" });
export const cancelRun = (runId: string) => requestJson<{ cancelled: boolean }>(`/api/runs/${runId}/cancel`, { method: "POST" });
export const decideApproval = (runId: string, approved: boolean) => requestJson<{ approved: boolean }>(`/api/runs/${runId}/approval`, jsonPost({ approved }));
export const submitRunCredentials = (runId: string, credentials: Record<string, string>) => requestJson<{ accepted: boolean; field_names: string[] }>(`/api/runs/${runId}/credentials`, jsonPost({ credentials }));
export const fetchScript = async (runId: string) => (await send(`/api/runs/${runId}/script`)).text();
export const fetchReport = async (runId: string) => (await send(`/api/runs/${runId}/report`)).text();
export const fetchEvidenceBundle = async (runId: string): Promise<Blob> => (await send(`/api/runs/${runId}/evidence`)).blob();
export const fetchScreenshot = async (url: string): Promise<Blob> => (await send(url)).blob();
export const fetchRunRecording = async (runId: string): Promise<Blob> => (await send(`/api/runs/${runId}/recording`)).blob();
export const deleteRunRecording = async (runId: string): Promise<void> => { await send(`/api/runs/${runId}/recording`, { method: "DELETE" }); };
export const eventsUrl = (runId: string) => `${API_URL}/api/runs/${runId}/events`;
export const listSavedTests = () => requestJson<SavedTest[]>("/api/saved-tests");
export const createSavedTest = (body: Pick<SavedTest, "name" | "url" | "goal"> & Partial<Pick<SavedTest, "folder" | "tags" | "description">>) => requestJson<SavedTest>("/api/saved-tests", jsonPost(body));
export const updateSavedTest = (testId: string, body: Omit<SavedTest, "id" | "created_at">) => requestJson<SavedTest>(`/api/saved-tests/${encodeURIComponent(testId)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const deleteSavedTest = async (testId: string) => send(`/api/saved-tests/${testId}`, { method: "DELETE" });
export const createExploration = (body: { url: string; focus?: string; max_steps?: number }) => requestJson<{ id: string; run_id: string; url: string; status: string; created_at: string }>("/api/explorations", jsonPost(body));
export const listExplorations = () => requestJson<ExplorationSummary[]>("/api/explorations");
export const fetchExploration = (id: string) => requestJson<ExplorationDetail>(`/api/explorations/${encodeURIComponent(id)}`);
export const generateExplorationProposals = (id: string) => requestJson<{ proposals: ExplorationDetail["proposals"]; reused: boolean }>(`/api/explorations/${encodeURIComponent(id)}/proposals`, { method: "POST" });
export const saveExplorationProposal = (id: string, index: number) => requestJson<SavedTest>(`/api/explorations/${encodeURIComponent(id)}/proposals/${index}/save`, { method: "POST" });
export const listSchedules = () => requestJson<TestSchedule[]>("/api/schedules");
export const createSchedule = (body: { name: string; suite_id: string; frequency: "daily" | "weekly"; time_utc: string; weekday?: number }) => requestJson<TestSchedule>("/api/schedules", jsonPost(body));
export const updateSchedule = (id: string, enabled: boolean) => requestJson<TestSchedule>(`/api/schedules/${id}`, { ...jsonPost({ enabled }), method: "PATCH" });
export const deleteSchedule = (id: string) => send(`/api/schedules/${id}`, { method: "DELETE" });
export const listSuites = () => requestJson<TestSuite[]>("/api/suites");
export const createSuite = (body: { name: string; test_ids: string[] }) => requestJson<TestSuite>("/api/suites", jsonPost(body));
export const deleteSuite = (suiteId: string) => send(`/api/suites/${suiteId}`, { method: "DELETE" });
export const startSuiteExecution = (suiteId: string) => requestJson<SuiteExecution>(`/api/suites/${suiteId}/executions`, { method: "POST" });
export const fetchSuiteExecution = (executionId: string) => requestJson<SuiteExecution>(`/api/suite-executions/${executionId}`);
export const listSuiteExecutions = (suiteId: string) => requestJson<SuiteExecution[]>(`/api/suites/${suiteId}/executions`);
export const fetchRun = (runId: string) => requestJson<{ id: string; status: string; summary: string | null }>(`/api/runs/${runId}`);
export const chatWithAssistant = (body: AssistantChatRequest) => requestJson<AssistantChatResponse>("/api/assistant/chat", jsonPost(body));
export const createAssistantPlan = (body: { url: string; goal: string }) => requestJson<AssistantTestPlan>("/api/assistant/plan", jsonPost(body));

export const listWorkflows = () => requestJson<LearnedWorkflow[]>("/api/workflows");
export const deleteWorkflow = (workflowId: string) => send(`/api/workflows/${workflowId}`, { method: "DELETE" });

export const fetchQualityInsights = () => requestJson<QualityInsights>("/api/quality/insights");
export const createRunReproduction = (sourceRunId: string) => requestJson<{ id: string; source_run_id: string; reproduction_run_id: string; status: string }>(`/api/runs/${encodeURIComponent(sourceRunId)}/reproductions`, jsonPost({}));
export const fetchRunReproductions = (sourceRunId: string) => requestJson<{ source_run_id: string; reproductions: ReproductionHistoryItem[] }>(`/api/runs/${encodeURIComponent(sourceRunId)}/reproductions`);

export interface VisualCompareResult { match: boolean; reason: string; changed_percent: number; threshold_percent?: number; width?: number; height?: number; }
export const listVisualBaselines = () => requestJson<{ baselines: string[] }>("/api/visual/baselines");
export const saveVisualBaseline = async (key: string, png: Blob) => requestJson<{ saved: boolean; baseline: string; bytes: number }>(`/api/visual/baselines/${encodeURIComponent(key)}`, { method: "PUT", headers: { "Content-Type": "image/png" }, body: png });
export const compareVisualStep = (runId: string, stepIndex: number, key: string) => requestJson<VisualCompareResult>(`/api/visual/compare/${runId}/${stepIndex}?baseline=${encodeURIComponent(key)}`, { method: "POST" });

export interface AccountSession { user: { email: string }; workspace: { id: string; name: string; role: string }; }
export const getAccountSession = () => requestJson<AccountSession>("/api/auth/me");
export const loginAccount = (email: string, password: string) => requestJson<AccountSession>("/api/auth/login", jsonPost({ email, password }));
export const registerAccount = (email: string, password: string, workspace_name: string) => requestJson<AccountSession>("/api/auth/register", jsonPost({ email, password, workspace_name }));
export const logoutAccount = () => requestJson<{ logged_out: boolean }>("/api/auth/logout", { method: "POST" });


export interface WorkspaceMember { user_id: string; email: string; role: string; joined_at: string; }
export interface WorkspaceActivity { id: string; action: string; details: Record<string, unknown>; user_id?: string | null; actor_email?: string | null; created_at: string; }
export interface RunComment { id: string; author: string; body: string; created_at: string; }
export const listWorkspaceMembers = () => requestJson<{ members: WorkspaceMember[]; current_user_id: string }>("/api/auth/members");
export const inviteWorkspaceMember = (email: string, role: "admin" | "member") => requestJson<{ email: string; role: string; delivery: "sent" | "failed" | "not_configured"; invite_url?: string; invite_token?: string; expires_in_days: number; note?: string }>("/api/auth/invitations", jsonPost({ email, role }));
export const acceptWorkspaceInvitation = (token: string) => requestJson<{ accepted: boolean; workspace_id: string; role: string }>("/api/auth/invitations/accept", jsonPost({ token }));
export const changeWorkspaceMemberRole = (id: string, role: "admin" | "member") => requestJson<{ updated: boolean; role: string }>(`/api/auth/members/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role }) });
export const removeWorkspaceMember = (id: string) => send(`/api/auth/members/${id}`, { method: "DELETE" });
export const listWorkspaceActivity = (cursor?: string) => requestJson<{ events: WorkspaceActivity[]; next_cursor: string | null }>(`/api/auth/activity${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`);
export const listRunComments = (id: string) => requestJson<{ comments: RunComment[] }>(`/api/runs/${id}/comments`);
export const createRunComment = (id: string, body: string) => requestJson<RunComment>(`/api/runs/${id}/comments`, jsonPost({ body }));

export interface RuntimeSettings {
  provider: string; model: string; vision_enabled: boolean;
  browser_engine: string; headless: boolean; page_timeout_ms: number;
  action_timeout_ms: number; max_steps_default: number; max_concurrent_runs: number;
  email_invites_enabled: boolean; workspace_role: string;
}
export const fetchAccountSettings = () => requestJson<RuntimeSettings>("/api/auth/settings");
export const renameWorkspace = (name: string) => requestJson<{workspace: AccountSession["workspace"]}>("/api/auth/workspace", { ...jsonPost({ name }), method: "PATCH" });
export const changeAccountPassword = (current_password: string, new_password: string) => requestJson<{updated: boolean}>("/api/auth/password", jsonPost({ current_password, new_password }));
