/** Every call to the TestFlow API lives here, so components never build URLs or parse errors. */
import type { AppConfig, CreateRunBody, RunSummary } from "./types";

/** Where the API lives. "same-origin" (or empty) means the same site that serves this dashboard.
 *
 * "same-origin" exists because on Windows setting an environment variable to an empty string
 * DELETES it, so an empty value cannot be used to ask for a same-origin build there.
 */
export function resolveApiUrl(raw: string | undefined): string {
  if (raw === undefined) return "http://localhost:8000"; // local development default
  if (raw === "" || raw === "same-origin") return "";
  return raw.replace(/\/$/, "");
}

export const API_URL = resolveApiUrl(process.env.NEXT_PUBLIC_API_URL);

export class ApiError extends Error {
  status: number; // 0 = the server could not be reached at all

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg ?? "invalid"}`)
        .join("; ");
    }
  } catch {
    /* the body was not JSON, fall through */
  }
  return `Request failed (${res.status})`;
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, init);
  } catch {
    // The browser gives the same error for "server is down" and "request blocked by CORS", so name both.
    const page = typeof window !== "undefined" ? window.location.origin : "this page";
    const where = API_URL || "this site";
    throw new ApiError(
      `Cannot reach the TestFlow API at ${where}. Check that the server is running (open ${API_URL}/health) ` +
        `and that the backend's CORS_ORIGINS includes ${page}.`,
      0,
    );
  }
  if (!res.ok) throw new ApiError(await readError(res), res.status);
  return res;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await send(path, init)).json()) as T;
}

const jsonPost = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const createRun = (body: CreateRunBody) =>
  requestJson<{ run_id: string; status: string }>("/api/runs", jsonPost(body));

export const fetchConfig = () => requestJson<AppConfig>("/api/config");

/** Demo mode: the visitor picks a built-in scenario; the server decides the URL, goal and limits. */
export const createScenarioRun = (scenario: string) =>
  requestJson<{ run_id: string; status: string }>("/api/runs", jsonPost({ scenario }));

export const listRuns = () => requestJson<RunSummary[]>("/api/runs");

export const cancelRun = (runId: string) =>
  requestJson<{ cancelled: boolean }>(`/api/runs/${runId}/cancel`, { method: "POST" });

export const decideApproval = (runId: string, approved: boolean) =>
  requestJson<{ approved: boolean }>(`/api/runs/${runId}/approval`, jsonPost({ approved }));

/** The next two exist only on a Week 2 backend; a 404 means "not available yet". */
export const fetchScript = async (runId: string) => (await send(`/api/runs/${runId}/script`)).text();
export const fetchReport = async (runId: string) => (await send(`/api/runs/${runId}/report`)).text();

/** Screenshot URLs from the API are relative ("/api/runs/..."); make them absolute. */
export const screenshotSrc = (url: string) => (url.startsWith("http") ? url : `${API_URL}${url}`);

export const eventsUrl = (runId: string) => `${API_URL}/api/runs/${runId}/events`;